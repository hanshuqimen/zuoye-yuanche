from __future__ import annotations

import secrets
import time
from fractions import Fraction
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import urlsplit

from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, Request
from fastapi import Path as RequestPath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StrictBool, StrictInt, model_validator
from sqlalchemy import select

from terralocal.server.api import schemas as s
from terralocal.server.domain import (
    accounts,
    building_construction,
    building_decomposition,
    building_manufacture,
    building_morale,
    building_natural,
    building_power_ledger,
    building_skills,
    building_trading,
    building_training,
    building_workshop_adoption,
    mail,
    mail_collection,
    mail_supplies,
)
from terralocal.server.domain.clock import ServerClock
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import BackupService


class PrepareBuildingMorale(s.Command):
    balances: dict[str, StrictInt] = Field(max_length=2048)
    states: dict[str, str] = Field(max_length=256)
    reason: str = Field(min_length=1, max_length=500)


class AdoptBuildingManufacture(s.Command):
    reason: str = Field(min_length=1, max_length=500)


class ExactMeetingBonus(s.Command):
    numerator: Annotated[StrictInt, Field(ge=-253_402_300_799, le=253_402_300_799)]
    denominator: Annotated[StrictInt, Field(ge=1, le=253_402_300_799)]


class MeetingRateDeclaration(s.Command):
    policy: str = Field(strict=True, min_length=1, max_length=128, pattern=r'\S')
    room_bonus: ExactMeetingBonus
    worker_bonuses: dict[Annotated[str, Field(strict=True, min_length=1, max_length=10)], ExactMeetingBonus] = Field(max_length=128)
    allow_tired: StrictBool


class AdoptMeetingCollection(s.Command):
    reason: str = Field(strict=True, min_length=1, max_length=500, pattern=r'\S')
    rooms: dict[Annotated[str, Field(strict=True, min_length=1, max_length=32)], MeetingRateDeclaration] = Field(
        min_length=1, max_length=128)


class TradingDeclaration(s.Command):
    strategy: Literal['O_GOLD', 'O_DIAMOND']
    enabled: StrictBool


class AdoptBuildingTrading(s.Command):
    stations: dict[Annotated[str, Field(strict=True, min_length=1, max_length=32)], TradingDeclaration] = Field(
        min_length=1, max_length=128)
    reason: str = Field(strict=True, min_length=1, max_length=500, pattern=r'\S')


class InitializeBuildingTrading(TradingDeclaration):
    reason: str = Field(strict=True, min_length=1, max_length=500, pattern=r'\S')


class GM(s.Command):
    accountId: int = Field(ge=1, le=2**63 - 1)
    action: str
    id: str | None = Field(default=None, min_length=1, max_length=96, pattern=r"^\S+$")
    value: int = Field(default=0, ge=0, le=1_000_000_000)
    text: str | None = Field(default=None, max_length=8000)
    title: str | None = Field(default=None, max_length=256)
    rewards: list[s.ItemAmount] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def required_identifier(self):
        if self.action in {"grant-item", "set-item", "grant-operator", "set-acquisition-count", "unlock-stage",
                           "queue-mainline-cache", "send-collection-mail", "prepare-training-room"}:
            if self.id is None:
                raise ValueError("该 GM 操作需要标识")
        return self


def _catalog_text(value, fallback="") -> str:
    if value is None or value == "":
        return fallback
    if not isinstance(value, str):
        raise DomainError("GAMEDATA_INVALID", "目录显示字段不是字符串", 503)
    return value


def create_admin_app(runtime, request_log=None) -> FastAPI:
    settings = runtime.settings
    app = FastAPI(title="TerraLocal 管理", docs_url=None, redoc_url=None)
    static = Path(__file__).parent / "static"
    sessions, session_lock = {}, Lock()
    backups = BackupService(runtime)
    host_names = {"127.0.0.1", "localhost", settings.admin_host}

    @app.middleware("http")
    async def protect_origin(request, call_next):
        host = urlsplit("http://" + request.headers.get("host", "")).hostname
        origin = request.headers.get("origin")
        if host not in host_names or (origin and origin != f"http://{request.headers.get('host')}"):
            return JSONResponse({"error": "拒绝来自其他站点的管理请求"}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"error": "拒绝跨站管理请求"}, status_code=403)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 128 * 1024:
                return JSONResponse({"error": "管理请求过大"}, status_code=413)
        request._body = bytes(body)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({"error": "输入格式不正确", "fields": [list(e["loc"]) for e in exc.errors()]},
                            status_code=422)

    def authorize(request: Request):
        token = request.cookies.get("tl_admin", "")
        with session_lock:
            entry = sessions.get(token)
        if not entry or entry["expires"] < time.time():
            raise DomainError("ADMIN_LOGIN_REQUIRED", "请先登录管理面板", 401)
        if request.method not in {"GET", "HEAD"} and not secrets.compare_digest(
            request.headers.get("x-csrf-token", ""), entry["csrf"]):
            raise DomainError("CSRF_REJECTED", "管理请求校验失败，请刷新页面", 403)

    def issue_session():
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with session_lock:
            for old in [k for k, v in sessions.items() if v["expires"] < time.time()]:
                del sessions[old]
            sessions[token] = {"csrf": csrf, "expires": time.time() + 8 * 3600}
        response = JSONResponse({"authenticated": True, "csrf": csrf})
        response.set_cookie("tl_admin", token, httponly=True, samesite="strict", max_age=8 * 3600)
        return response

    @app.get("/api/session")
    def session():
        return JSONResponse({"authenticated": False}) if settings.admin_password_hash else issue_session()

    @app.post("/api/login")
    def login(payload: s.Login):
        if settings.admin_password_hash:
            try:
                accounts.PASSWORDS.verify(settings.admin_password_hash, payload.password or "")
            except VerificationError as exc:
                raise DomainError("ADMIN_LOGIN_FAILED", "管理密码错误", 401) from exc
        return issue_session()

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    app.mount("/static", StaticFiles(directory=static), name="static")

    def audit(session, action, account_id=None, **detail):
        session.add(m.AuditLog(actor="admin", account_id=account_id, action=action, detail=detail,
                              created_at=ServerClock(session.get(m.ServerClockState, 1)).now()))

    @app.get("/api/dashboard", dependencies=[Depends(authorize)])
    def dashboard():
        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            clock = ServerClock(session.get(m.ServerClockState, 1))
            clock_status = {"mode": clock.state.mode, "now": None, "offset": clock.state.offset}
            try:
                clock_status["now"] = clock.now()
            except DomainError as error:
                if error.code != "INVALID_CLOCK_STATE":
                    raise
                # Keep the control panel usable so legacy invalid settings can
                # be repaired explicitly without silently changing game time.
                clock_status["error"] = error.message
            account_rows = session.scalars(select(m.Account)).all()
            return {"version": "0.1.0", "gameUrl": settings.advertised_url,
                    "clientProfile": settings.client_profile, "clientVerified": False,
                    "gamedata": runtime.data.manifest if runtime.data else None,
                    "database": runtime.database.integrity(), "accounts": len(account_rows),
                    "clock": clock_status,
                    "requests": request_log.snapshot()[:20] if request_log else [],
                    "logging": request_log.status() if request_log else None}

    @app.get("/api/accounts", dependencies=[Depends(authorize)])
    def get_accounts():
        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            return [{"id": a.id, "uid": a.uid, "name": a.name, "preset": a.preset,
                     "createdAt": a.created_at} for a in session.scalars(select(m.Account).order_by(m.Account.id))]

    @app.post("/api/accounts", dependencies=[Depends(authorize)])
    def add_account(payload: s.AccountCreate):
        with runtime.maintenance, runtime.database.transaction() as session:
            account = accounts.create_account(session, runtime.require_data(), **payload.model_dump())
            audit(session, "create-account", account.id, name=account.name, preset=account.preset)
            return {"id": account.id, "uid": account.uid}

    @app.get("/api/accounts/{account_id}", dependencies=[Depends(authorize)])
    def inspect_account(account_id: int):
        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            ctx = Context(session, runtime.require_data(), account_id)
            return {"accountId": account_id, "user": SyncDataAssembler(ctx).assemble(),
                    "mails": mail.inspect_mail(ctx),
                    "mailCollection": mail_collection.inspect(ctx),
                    "mailSupplies": mail_supplies.inspect(ctx),
                    "training": building_training.inspect(ctx),
                    "construction": building_construction.inspect(ctx),
                    "manufacture": building_manufacture.inspect(ctx),
                    "trading": building_trading.inspect(ctx),
                    "battles": [{"id": r.id, "stageId": r.stage_id, "state": r.state,
                                 "startedAt": r.started_at} for r in ctx.rows(m.BattleSession)]}

    @app.get("/api/catalog/{kind}", dependencies=[Depends(authorize)])
    def catalog(kind: str, q: str = "", limit: int = 100):
        data = runtime.require_data()
        if kind == "items":
            entries = data.items
        elif kind == "operators":
            entries = {k: v for k, v in data.characters.items() if k.startswith("char_") and not v["isNotObtainable"]}
        elif kind == "stages":
            entries = data.stages
        else:
            raise DomainError("UNKNOWN_CATALOG", "未知数据目录", 404)
        results = []
        needle = q.lower()
        for identifier, entry in entries.items():
            name, code = _catalog_text(entry.get("name"), identifier), _catalog_text(entry.get("code"))
            if needle in (identifier + name + code).lower():
                results.append({"id": identifier, "name": name, "code": code,
                                "type": entry.get("itemType", entry.get("stageType", entry.get("profession")))})
        return {"total": len(results), "entries": results[:min(max(limit, 1), 500)]}

    @app.get("/api/mail-collections", dependencies=[Depends(authorize)])
    def collection_catalog():
        from terralocal.server.domain.mail_collection import rules

        catalog = rules(runtime.require_data())
        with runtime.database.transaction(write=False) as session:
            now = ServerClock(session.get(m.ServerClockState, 1)).now()
        sources = runtime.require_data().mail_supply_sources
        return {"available": catalog is not None, "opensAt": catalog["opens"] if catalog else None,
            "entries": [{"id": key, "title": r["data"]["title"], "kind": r["data"]["type"],
                         "claimable": r["claimable"], "attachmentExpiresAt": sources[key]["supply_expires_at"] if key in sources else None,
                         "availableNow": r["claimable"] and now >= catalog["opens"]
                         and (key not in sources or sources[key]["scheduled_at"] <= now <= sources[key]["supply_expires_at"])}
                        for key, r in catalog["entries"].items()] if catalog else []}

    @app.post('/api/accounts/{account_id}/construction/morale/prepare', dependencies=[Depends(authorize)])
    def prepare_building_morale(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: PrepareBuildingMorale):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_morale.prepare(ctx, payload.balances, payload.states, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'prepare-building-morale', account_id, balances=payload.balances,
                  states=payload.states, reason=payload.reason, policy=dict(building_morale.POLICY))
            return {'ok': True, 'morale': building_morale.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/manufacture/adopt', dependencies=[Depends(authorize)])
    def adopt_building_manufacture(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_manufacture.adopt(ctx, reason=payload.reason)
            ctx.profile.revision += 1
            from terralocal.server.domain.building_production_state import POLICY

            audit(session, 'adopt-manufacture-joint', account_id, reason=payload.reason, policy=dict(POLICY))
            return {'ok': True, 'manufacture': building_manufacture.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/skills/adopt', dependencies=[Depends(authorize)])
    def adopt_building_skills(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_skills.adopt(ctx, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-skills', account_id, reason=payload.reason)
            return {'ok': True, 'skills': building_skills.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.get('/api/accounts/{account_id}/construction/workshop', dependencies=[Depends(authorize)])
    def inspect_building_workshop(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        with runtime.database.transaction(write=False) as session:
            return building_workshop_adoption.inspect(Context(session, runtime.require_data(), account_id))

    @app.post('/api/accounts/{account_id}/construction/workshop/selection/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_selection(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, selection=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-selection', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/family/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_family(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, family=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-family', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/environment/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_environment(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, environment=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-environment', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/outcome/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_outcome(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, outcome=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-outcome', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/original-cost/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_original_cost(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, original_cost=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-original-cost', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/r6/adopt', dependencies=[Depends(authorize)])
    def adopt_building_r6(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, r6=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-r6', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/workshop/bonus/adopt', dependencies=[Depends(authorize)])
    def adopt_building_workshop_bonus(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_workshop_adoption.adopt(ctx, reason=payload.reason, bonus=True)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-workshop-bonus', account_id, reason=payload.reason)
            return {'ok': True, 'workshop': building_workshop_adoption.inspect(ctx)}

    @app.get('/api/accounts/{account_id}/construction/decomposition', dependencies=[Depends(authorize)])
    def inspect_building_decomposition(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        with runtime.database.transaction(write=False) as session:
            return building_decomposition.inspect(Context(session, runtime.require_data(), account_id))

    @app.get('/api/accounts/{account_id}/construction/skills', dependencies=[Depends(authorize)])
    def inspect_building_skills(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        with runtime.database.transaction(write=False) as session:
            return building_skills.inspect(Context(session, runtime.require_data(), account_id))

    @app.post('/api/accounts/{account_id}/construction/power/adopt', dependencies=[Depends(authorize)])
    def adopt_building_power(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_power_ledger.adopt(ctx, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-power', account_id, reason=payload.reason)
            return {'ok': True, 'power': building_power_ledger.inspect(ctx)}

    @app.get('/api/accounts/{account_id}/construction/power', dependencies=[Depends(authorize)])
    def inspect_building_power(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        with runtime.database.transaction(write=False) as session:
            return building_power_ledger.inspect(Context(session, runtime.require_data(), account_id))

    @app.post('/api/accounts/{account_id}/construction/hire/adopt', dependencies=[Depends(authorize)])
    def adopt_building_hire(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingManufacture):
        from terralocal.server.domain import building_hire

        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_hire.adopt(ctx, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'adopt-building-hire', account_id, reason=payload.reason)
            return {'ok': True, 'hire': building_hire.inspect(ctx)}

    @app.get('/api/accounts/{account_id}/construction/hire', dependencies=[Depends(authorize)])
    def inspect_building_hire(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        from terralocal.server.domain import building_hire

        with runtime.database.transaction(write=False) as session:
            return building_hire.inspect(Context(session, runtime.require_data(), account_id))

    @app.post('/api/accounts/{account_id}/construction/meeting/collection/adopt', dependencies=[Depends(authorize)])
    def adopt_meeting_collection(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptMeetingCollection):
        from terralocal.server.domain import building_meeting_collection

        extras = {slot: {'policy': row.policy, 'room_bonus': Fraction(row.room_bonus.numerator, row.room_bonus.denominator),
            'worker_bonuses': {ident: Fraction(value.numerator, value.denominator) for ident, value in row.worker_bonuses.items()},
            'allow_tired': row.allow_tired} for slot, row in payload.rooms.items()}
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_meeting_collection.adopt(ctx, reason=payload.reason, extras=extras)
            ctx.profile.revision += 1
            snapshot = building_meeting_collection.inspect(ctx)
            audit(session, 'adopt-building-meeting-collection', account_id, reason=payload.reason, context=snapshot['context'])
            return {'ok': True, 'collection': snapshot}

    @app.get('/api/accounts/{account_id}/construction/meeting/collection', dependencies=[Depends(authorize)])
    def inspect_meeting_collection(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)]):
        from terralocal.server.domain import building_meeting_collection

        with runtime.database.transaction(write=False) as session:
            return building_meeting_collection.inspect(Context(session, runtime.require_data(), account_id))

    @app.post('/api/accounts/{account_id}/construction/trading/adopt', dependencies=[Depends(authorize)])
    def adopt_building_trading(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)], payload: AdoptBuildingTrading):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            plans = {slot: value.model_dump() for slot, value in payload.stations.items()}
            building_trading.adopt(ctx, plans, reason=payload.reason)
            ctx.profile.revision += 1
            from terralocal.server.domain.building_trading_state import POLICY

            audit(session, 'adopt-trading-joint', account_id, stations=plans, reason=payload.reason, policy=dict(POLICY))
            return {'ok': True, 'trading': building_trading.inspect(ctx)}

    @app.post('/api/accounts/{account_id}/construction/trading/{slot_id}/initialize', dependencies=[Depends(authorize)])
    def initialize_building_trading(account_id: Annotated[int, RequestPath(ge=1, le=2**63 - 1)],
            slot_id: Annotated[str, RequestPath(min_length=1, max_length=32)], payload: InitializeBuildingTrading):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), account_id)
            building_trading.initialize(ctx, slot_id, payload.strategy, enabled=payload.enabled, reason=payload.reason)
            ctx.profile.revision += 1
            audit(session, 'initialize-trading-station', account_id, slot_id=slot_id,
                  strategy=payload.strategy, enabled=payload.enabled, reason=payload.reason)
            return {'ok': True, 'trading': building_trading.inspect(ctx)}

    @app.post("/api/gm", dependencies=[Depends(authorize)])
    def gm(payload: GM):
        with runtime.maintenance, runtime.database.transaction() as session:
            ctx = Context(session, runtime.require_data(), payload.accountId)
            building_morale.reconcile(ctx)
            outcome = None
            if payload.action in {"grant-item", "set-item"}:
                ctx.change_item(payload.id, payload.value if payload.action == "grant-item" else
                                payload.value - ctx.balance(payload.id))
            elif payload.action == "grant-operator":
                ctx.acquire_operator(payload.id)
            elif payload.action == "complete-roster":
                outcome = accounts.complete_roster(ctx)
            elif payload.action == "prepare-training-room":
                outcome = building_training.prepare_room(ctx, payload.id, payload.value,
                    preparation=payload.title, actor="admin")
            elif payload.action == "set-acquisition-count":
                from terralocal.server.domain.acquisitions import set_verified_count

                outcome = set_verified_count(ctx, payload.id, payload.value, payload.title)
            elif payload.action == "set-sanity":
                state = ctx.sanity()
                state.current, state.last_recovery_at = payload.value, ctx.now
            elif payload.action == "unlock-stage":
                ctx.data.stage(payload.id)
                row = session.get(m.StageProgress, (ctx.account_id, payload.id))
                if row:
                    row.unlocked = True
                else:
                    session.add(m.StageProgress(account_id=ctx.account_id, stage_id=payload.id, unlocked=True))
            elif payload.action == "send-mail":
                rewards = [r.model_dump() for r in payload.rewards]
                for reward in rewards:
                    ctx.data.item(reward["id"])
                if not payload.title:
                    raise DomainError("MAIL_TITLE_REQUIRED", "请填写邮件标题")
                session.add(m.Mail(account_id=ctx.account_id, title=payload.title, body=payload.text or "",
                                   rewards=rewards, created_at=ctx.now))
            elif payload.action == "send-collection-mail":
                from terralocal.server.domain.mail_collection import send_static

                outcome = send_static(ctx, payload.id, payload.value)
            elif payload.action == "queue-mainline-cache":
                from terralocal.server.domain.mainline_cache import queue

                outcome = queue(ctx, payload.id, payload.title, [r.model_dump() for r in payload.rewards])
            else:
                raise DomainError("NOT_IMPLEMENTED", "该 GM 操作尚未实现", 501)
            building_morale.refresh(ctx)
            building_natural.refresh(ctx)
            ctx.profile.revision += 1
            audit(session, payload.action, ctx.account_id, id=payload.id, value=payload.value,
                  title=payload.title, rewards=[r.model_dump() for r in payload.rewards], outcome=outcome)
            extra = ({"cache": outcome} if payload.action == "queue-mainline-cache" else
                     {"collectionMail": outcome} if payload.action == "send-collection-mail" else
                     {"roster": outcome} if payload.action == "complete-roster" else
                     {"trainingRoom": outcome} if payload.action == "prepare-training-room" else
                     {"acquisition": outcome}) if outcome else {}
            return {"ok": True, "revision": ctx.profile.revision, **extra}

    @app.post("/api/clock", dependencies=[Depends(authorize)])
    def clock_set(payload: s.ClockSet):
        with runtime.maintenance, runtime.database.transaction() as session:
            state = session.get(m.ServerClockState, 1)
            clock = ServerClock(state)
            clock.configure(payload.mode, payload.value)
            audit(session, "set-clock", mode=payload.mode, value=payload.value)
            return {"mode": state.mode, "now": clock.now()}

    @app.get("/api/backups", dependencies=[Depends(authorize)])
    def list_backups():
        return backups.list()

    @app.post("/api/backups", dependencies=[Depends(authorize)])
    def create_backup():
        result = backups.create()
        with runtime.maintenance, runtime.database.transaction() as session:
            audit(session, "backup", name=result["name"])
        return result

    @app.post("/api/backups/{name}/restore", dependencies=[Depends(authorize)])
    def restore_backup(name: str):
        try:
            result = backups.restore(name)
        except ValueError as exc:
            raise DomainError("RESTORE_REJECTED", str(exc)) from exc
        with runtime.maintenance, runtime.database.transaction() as session:
            audit(session, "restore", **result)
        return result

    @app.get("/api/logs", dependencies=[Depends(authorize)])
    def logs():
        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            audit_rows = session.scalars(select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(100)).all()
            return {"requests": request_log.snapshot() if request_log else [],
                    "logging": request_log.status() if request_log else None, "audit": [
                {"id": r.id, "actor": r.actor, "accountId": r.account_id, "action": r.action,
                 "detail": r.detail, "createdAt": r.created_at} for r in audit_rows]}

    @app.get("/api/settings", dependencies=[Depends(authorize)])
    def get_settings():
        return settings.model_dump(mode="json", exclude={"admin_password_hash"})

    return app
