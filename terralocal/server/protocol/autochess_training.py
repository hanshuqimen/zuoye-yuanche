"""Frozen LOCAL start, sync and versioned default-path result contracts.

Clear local path anchors and published route names corroborate this family;
real-client consumption remains a separate gate. The established common wire
decoder is reused unchanged. No rank is inferred to mean AutoChess victory.
"""

from fastapi import APIRouter, Request
from sqlalchemy import select

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import autochess_activity
from terralocal.server.domain import autochess_native_context as native
from terralocal.server.domain import autochess_training as training
from terralocal.server.domain import autochess_training_result as result_facts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session, receipt_key
from terralocal.server.persistence import models as m
from terralocal.server.protocol.battle_codec import (
    DecodedFinish,
    FinishRequest,
    _decode_finish,
    signature_battle_id,
)

PREFIX = "/activity/autochessSeason"


class StartRequest(Command):
    activityId: Identifier
    stageId: Identifier


class SyncInfoRequest(Command):
    actId: Identifier


class TrainingFinishRequest(FinishRequest):
    activityId: Identifier


class TrainingFinishFacts(DecodedFinish):
    """Keep the last-round rank distinct from the default LOCAL winner flag."""


def profile(runtime):
    if runtime.protocol_profile not in {native.PROFILE, native.PROFILE + "-display"}:
        raise DomainError("AUTOCHESS_NATIVE_PROFILE", "当前客户端版本尚未匹配卫戍接口", 501)


def begin(ctx, activity_id, stage_id, request_key):
    from terralocal.server.domain.rogue_battle import ensure_no_active

    origin = native.capture(ctx, activity_id, stage_id)
    ensure_no_active(ctx)
    if ctx.session.scalar(
        select(m.BattleSession.id).where(
            m.BattleSession.account_id == ctx.account_id, m.BattleSession.state == "STARTED"
        )
    ):
        raise DomainError("BATTLE_ACTIVE", "当前其他战斗尚未结束", 409)
    key = receipt_key(ctx.local_session, "native-autochess-training-start", request_key)
    result = training.start(ctx, activity_id, stage_id, key, native_context=origin)
    return {"result": 0, "battleId": result["session_id"]}


def settle(ctx, payload):
    ident = signature_battle_id(payload.battleData.isCheat)
    starts, ends = training.history(ctx)
    row = next((value for value in starts if value.id == ident), None)
    if row is None:
        raise DomainError("AUTOCHESS_TRAINING_UNKNOWN", "此账号没有这次卫戍训练", 404)
    if row.policy != native.POLICY or row.native_context is None:
        raise DomainError("AUTOCHESS_NATIVE_CONTEXT", "内部训练没有原版登录来源", 409)
    if row.activity_id != payload.activityId:
        raise DomainError("AUTOCHESS_TRAINING_ACTIVITY", "训练完成赛季与开始不同", 409)
    facts = _decode_finish(
        payload,
        [row.native_context["login_time"], ctx.profile.flags.get("loginTime", ctx.profile.last_online_at)],
        TrainingFinishFacts,
        interrupted_ranks=frozenset({1, 2, 3}),
    )
    if facts.battleId != row.id or facts.stageId != row.stage_id:
        raise DomainError("AUTOCHESS_TRAINING_STAGE", "训练完成身份或地形与开始不同", 409)
    old = next((value for value in ends if value.session_id == row.id), None)
    if old is not None and old.native_result is None and old.outcome == "ABANDONED" and facts.giveUp:
        # Preserve old events and alternate-sequence retries. Do not fabricate
        # new result provenance for a finish recorded by the older adapter.
        pass
    else:
        result = result_facts.capture(facts, row)
        training.finish(
            ctx, row.id, row.activity_id, result_facts.validate(result, row), native_result=result
        )
    return {
        "result": 0,
        "apFailReturn": 0,
        **{
            key: []
            for key in (
                "itemReturn",
                "rewards",
                "unusualRewards",
                "overrideRewards",
                "additionalRewards",
                "diamondMaterialRewards",
                "furnitureRewards",
            )
        },
    }


# Compatibility for existing local research callers; the old name does not
# establish whether a giveUp flag was caused by the player or by a defeat.
abandon = settle


def router(runtime):
    api = APIRouter()

    @api.post(PREFIX + "/startGuideBattle")
    def start(payload: StartRequest, request: Request):
        from terralocal.server.main import credentials

        profile(runtime)
        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(
            token,
            uid,
            key,
            "native-autochess-training-start",
            payload.model_dump(),
            lambda ctx: begin(ctx, payload.activityId, payload.stageId, key),
        )

    @api.post(PREFIX + "/finishGuideBattle")
    def finish(payload: TrainingFinishRequest, request: Request):
        from terralocal.server.main import credentials

        profile(runtime)
        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(
            token,
            uid,
            key,
            "native-autochess-training-abandon",  # Keep historical receipt identities.
            payload.model_dump(),
            lambda ctx: settle(ctx, payload),
        )

    @api.post(PREFIX + "/syncInfo")
    def sync_info(payload: SyncInfoRequest, request: Request):
        from terralocal.server.main import credentials

        profile(runtime)
        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, local = authenticate_session(session, *credentials(request))
            ctx = Context(session, runtime.require_data(), account.id, local_session=local)
            # LOCAL runs inside the client service. Never invent an online
            # address/token/scene for an unsupported SINGLE/MULTI match.
            return {
                "changed": [],
                "battleInfo": None,
                "ts": ctx.now,
                "playerDataDelta": autochess_activity.delta(ctx, payload.actId),
            }

    return api
