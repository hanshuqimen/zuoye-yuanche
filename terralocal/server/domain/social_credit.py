"""Ordinary support evidence and next-day credit; no invented first grant.

This does not implement dorm settlement, social-shop supply or Crisis credit.
New battle evidence is independent of live accounts/operators and old battles.
"""

import copy
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from types import SimpleNamespace

from sqlalchemy import or_, select

from terralocal.server.domain import ordinary_assists
from terralocal.server.domain.clock import CN_EPOCH, MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.social_credit import POLICY, rules
from terralocal.server.persistence import models as m

KEY = "social_credit_source"


def period(at):
    if type(at) is not int or not 0 <= at <= MAX_TIMESTAMP:
        raise ValueError("信用来源时间无效")
    return (CN_EPOCH + timedelta(seconds=at, hours=-4)).strftime("%Y-%m-%d")


def day(value, offset=0):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("信用日期不是规范格式")
    return (parsed + timedelta(days=offset)).isoformat()


def uid(ctx):
    return ctx.session.get(m.Account, ctx.account_id).uid


def _account(row, configured, owner_uid):
    if (configured is None or row.uid != owner_uid or row.definition != configured
            or row.rules_hash != fingerprint(configured) or type(row.first_overflow_used) is not bool
            or type(row.initialized_at) is not int or type(row.last_at) is not int
            or not 0 <= row.initialized_at <= row.last_at <= MAX_TIMESTAMP
            or day(row.last_period) != period(row.last_at)):
        raise ValueError("信用账号来源、日期或数据版本无效")


def _require_account(row, configured, owner_uid):
    try:
        _account(row, configured, owner_uid)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise DomainError("SOCIAL_CREDIT_STATE_INVALID", "信用账号保存无法验证", 503) from error


def reconcile(ctx):
    configured = rules(ctx.data)
    row = ctx.session.get(m.SocialCreditAccount, ctx.account_id)
    if configured is None:
        if row is not None:
            raise DomainError("SOCIAL_CREDIT_DATA_UNAVAILABLE", "信用保存缺少匹配游戏表", 503)
        return False
    current = period(ctx.now)
    if row is None:
        ctx.session.add(m.SocialCreditAccount(account_id=ctx.account_id, uid=uid(ctx), definition=configured,
            rules_hash=fingerprint(configured), initialized_at=ctx.now, last_at=ctx.now,
            last_period=current, first_overflow_used=False))
        ctx.session.flush()
        return True  # No retroactive usage, reward, cap or grace is inferred.
    _require_account(row, configured, uid(ctx))
    if current <= row.last_period:
        return False
    next_day = day(row.last_period, 1)
    balance, limit = ctx.balance("SOCIAL_PT"), configured["limit"]
    if balance > limit:
        while balance > limit and next_day <= current:
            forgiven = not row.first_overflow_used
            after = balance if forgiven else limit
            value = {"policy": POLICY, "rules_hash": row.rules_hash, "uid": row.uid,
                "period": next_day, "processed_at": ctx.now, "before": balance, "after": after,
                "first_overflow": forgiven}
            ctx.session.add(m.SocialCreditRollover(account_id=ctx.account_id, period=next_day,
                definition=value, definition_hash=fingerprint(value)))
            if after != balance:
                ctx.change_item("SOCIAL_PT", after - balance)
            row.first_overflow_used = True
            ctx.emit("SocialCreditRollover", **value)
            balance = after
            if balance <= limit or next_day == current:
                break
            next_day = day(next_day, 1)
    row.last_at, row.last_period = ctx.now, current
    return True


def _new(ctx):
    reconcile(ctx)
    state = ctx.session.get(m.SocialCreditAccount, ctx.account_id)
    if state is None:
        raise DomainError("SOCIAL_CREDIT_UNAVAILABLE", "此数据版本未提供助战信用规则", 501)
    if ctx.now < state.last_at:
        raise DomainError("SOCIAL_CREDIT_CLOCK_REWIND", "信用历史不能因服务器时间回退重复产生", 409)
    return state


def bind(ctx, battle):
    configured = rules(ctx.data)
    if configured is None:
        return
    capture = ordinary_assists.require(ctx.data, battle)
    if capture is None:
        return
    state = _new(ctx)
    source_battle = {"id": battle.id, "account_id": battle.account_id, "stage_id": battle.stage_id,
        "started_at": battle.started_at, "practice": battle.practice,
        "squad_snapshot": copy.deepcopy(battle.squad_snapshot),
        "native_context": {k: copy.deepcopy(battle.native_context[k]) for k in (
            "formation_mode", "gamedata_hash", "session_binding", "assist_capture", ordinary_assists.KEY)}}
    value = {"policy": POLICY, "rules": configured, "receiver_uid": state.uid, "battle": source_battle}
    hashed = fingerprint(value)
    ctx.session.add(m.SocialCreditBattle(battle_id=battle.id, receiver_id=ctx.account_id, receiver_uid=state.uid,
        provider_id=capture.provider_id, provider_uid=capture.provider_uid, source=value, source_hash=hashed,
        closed_at=None, closed_period=None, stars=0, settlement=None))
    battle.native_context = {**battle.native_context, KEY: {"policy": POLICY, "source_hash": hashed}}


def _source(data, row):
    value = row.source
    if (type(value) is not dict or set(value) != {"policy", "rules", "receiver_uid", "battle"}
            or value["policy"] != POLICY or value["rules"] != rules(data)
            or row.source_hash != fingerprint(value) or value["receiver_uid"] != row.receiver_uid
            or type(row.receiver_uid) is not str or not 1 <= len(row.receiver_uid) <= 32):
        raise ValueError("信用战斗来源无效")
    source = value["battle"]
    if (type(source) is not dict or set(source) != {"id", "account_id", "stage_id", "started_at", "practice", "squad_snapshot", "native_context"}
            or source["id"] != row.battle_id or source["account_id"] != row.receiver_id
            or type(source["practice"]) is not bool):
        raise ValueError("信用战斗身份无效")
    capture = ordinary_assists.validate(data, SimpleNamespace(**source))
    if (capture is None or capture.provider_id != row.provider_id or capture.provider_uid != row.provider_uid
            or row.provider_uid == row.receiver_uid):
        raise ValueError("信用发布者来源无效")
    if row.closed_at is None:
        if row.closed_period is not None or row.stars != 0 or row.settlement is not None:
            raise ValueError("未结算信用战斗带有结算数据")
    else:
        if (period(row.closed_at) != row.closed_period or row.closed_at < source["started_at"]
                or type(row.stars) is not int or not 0 <= row.stars <= 3):
            raise ValueError("信用结算时刻或星数无效")
        expected = {"source_hash": row.source_hash, "closed_at": row.closed_at,
                    "closed_period": row.closed_period, "stars": row.stars}
        if row.settlement != {**expected, "hash": fingerprint(expected)}:
            raise ValueError("信用结算记录无效")
    return capture


def _live(data, row, battle, *, settling=False):
    _source(data, row)
    if battle is None:
        return  # The independent historical source, not a reused account ID.
    marker = battle.native_context.get(KEY) if isinstance(battle.native_context, dict) else None
    expected = {"policy": POLICY, "source_hash": row.source_hash}
    if (marker != expected or battle.account_id != row.receiver_id or battle.id != row.battle_id
            or any(getattr(battle, k) != row.source["battle"][k] for k in (
                "stage_id", "started_at", "practice", "squad_snapshot"))
            or any(battle.native_context.get(k) != v for k, v in row.source["battle"]["native_context"].items())):
        raise ValueError("信用来源与原战斗不一致")
    if row.closed_at is not None and (battle.finished_at != row.closed_at
            or type(battle.settlement) is not dict or battle.settlement.get("stars") != row.stars
            or battle.state != ("FINISHED" if row.stars else "ABORTED")):
        raise ValueError("信用结算与原战斗不一致")
    if row.closed_at is None and not settling and battle.state != "STARTED":
        raise ValueError("已结束战斗缺少信用结算状态")


def settle(ctx, battle, stars):
    row = ctx.session.get(m.SocialCreditBattle, battle.id)
    marker = battle.native_context.get(KEY) if isinstance(battle.native_context, dict) else None
    if row is None:
        if marker is not None:
            raise DomainError("SOCIAL_CREDIT_SOURCE_MISSING", "战斗缺少已绑定的信用来源", 503)
        return  # A pre-feature battle is preserved, never retroactively granted.
    try:
        _live(ctx.data, row, battle, settling=True)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise DomainError("SOCIAL_CREDIT_SOURCE_INVALID", "助战信用来源无法验证", 503) from error
    if row.closed_at is not None:
        return
    state = _new(ctx)
    row.closed_at, row.closed_period, row.stars = ctx.now, period(ctx.now), stars
    value = {"source_hash": row.source_hash, "closed_at": row.closed_at,
             "closed_period": row.closed_period, "stars": stars}
    row.settlement = {**value, "hash": fingerprint(value)}
    state.last_at = ctx.now
    ctx.emit("SocialSupportSettled", battle_id=battle.id, practice=battle.practice, stars=stars)


def _award(data, rows, owner_uid, source_day):
    own, provided = [], []
    configured = rules(data)
    for row in sorted(rows, key=lambda r: (r.closed_at or 0, r.battle_id)):
        _source(data, row)
        if row.closed_period != source_day or not row.stars or row.source["battle"]["practice"]:
            continue
        entry = {"battle_id": row.battle_id, "source_hash": row.source_hash}
        if row.receiver_uid == owner_uid:
            own.append(entry)
        if row.provider_uid == owner_uid:
            provided.append(entry)
    own, provided = own[:configured["use_max"]], provided[:configured["provided_max"]]
    return {"source_period": source_day, "receiver": own, "provider": provided,
            "amount": len(own) * configured["use"] + len(provided) * configured["provided"]}


def _rows(ctx, owner_uid, source_day):
    return ctx.session.scalars(select(m.SocialCreditBattle).where(
        m.SocialCreditBattle.closed_period == source_day,
        or_(m.SocialCreditBattle.receiver_uid == owner_uid, m.SocialCreditBattle.provider_uid == owner_uid))).all()


def _current_award(ctx, owner_uid, source_day):
    try:
        return _award(ctx.data, _rows(ctx, owner_uid, source_day), owner_uid, source_day)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise DomainError("SOCIAL_CREDIT_SOURCE_INVALID", "助战信用来源无法验证", 503) from error


def _claim(data, row, state, uses):
    value = row.definition
    if type(value) is not dict:
        raise ValueError("信用领取来源无效")
    fields = {"policy", "uid", "period", "rules_hash", "source_period", "receiver", "provider", "amount"}
    if set(value) != fields or any(type(value[k]) is not list for k in ("receiver", "provider")):
        raise ValueError("信用领取来源字段无效")
    selected = value["receiver"] + value["provider"]
    if any(type(e) is not dict or set(e) != {"battle_id", "source_hash"} for e in selected):
        raise ValueError("信用领取的战斗引用无效")
    by_id = {use.battle_id: use for use in uses}
    if any(e["battle_id"] not in by_id or by_id[e["battle_id"]].source_hash != e["source_hash"] for e in selected):
        raise ValueError("信用领取的独立战斗来源缺失")
    selected_rows = [by_id[key] for key in {e["battle_id"] for e in selected}]
    expected = {"policy": POLICY, "uid": state.uid, "period": row.period, "rules_hash": state.rules_hash,
                **_award(data, selected_rows, state.uid, day(row.period, -1))}
    if (value != expected or row.definition_hash != fingerprint(expected) or row.amount != expected["amount"]
            or row.amount <= 0 or period(row.claimed_at) != row.period or row.claimed_at > state.last_at):
        raise ValueError("信用领取来源或金额无效")


def snapshot(ctx, *, at=None):
    if rules(ctx.data) is None:
        return None
    target = period(ctx.now if at is None else at)
    owner_uid, source_day = uid(ctx), day(target, -1)
    value = _current_award(ctx, owner_uid, source_day)
    claimed = ctx.session.get(m.SocialCreditClaim, (ctx.account_id, target))
    if claimed is not None:
        state = ctx.session.get(m.SocialCreditAccount, ctx.account_id)
        try:
            _account(state, rules(ctx.data), owner_uid)
            _claim(ctx.data, claimed, state, _rows(ctx, owner_uid, source_day))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise DomainError("SOCIAL_CREDIT_CLAIM_INVALID", "信用领取保存无法验证", 503) from error
    return {"canReceive": bool(value["amount"] and claimed is None), "first": 0,
            "assistAmount": value["amount"], "comfortAmount": 0}


def receive(ctx):
    state = _new(ctx)
    target, owner_uid = period(ctx.now), state.uid
    old = ctx.session.get(m.SocialCreditClaim, (ctx.account_id, target))
    if old is not None:
        try:
            _claim(ctx.data, old, state, _rows(ctx, owner_uid, day(target, -1)))
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise DomainError("SOCIAL_CREDIT_CLAIM_INVALID", "信用领取保存无法验证", 503) from error
        return {"reward": [{"id": "SOCIAL_PT", "type": "SOCIAL_PT", "count": old.amount}]}
    # Existing dorm state needs its own real settlement, never a zero placeholder.
    if ctx.session.get(m.Building, ctx.account_id) or ctx.rows(m.BuildingRoom) or ctx.rows(m.BuildingOperatorAssignment):
        raise DomainError("SOCIAL_COMFORT_UNIMPLEMENTED", "已有基建的每日氛围信用尚未接通", 501)
    source_day = day(target, -1)
    award = _current_award(ctx, owner_uid, source_day)
    if not award["amount"]:
        raise DomainError("SOCIAL_CREDIT_NOT_READY", "没有可领取的前一日助战信用", 409)
    value = {"policy": POLICY, "uid": owner_uid, "period": target, "rules_hash": state.rules_hash, **award}
    ctx.session.add(m.SocialCreditClaim(account_id=ctx.account_id, period=target, claimed_at=ctx.now,
        amount=award["amount"], definition=value, definition_hash=fingerprint(value)))
    rewards = ctx.rewards([{"id": "SOCIAL_PT", "count": award["amount"]}])
    state.last_at = ctx.now
    ctx.emit("SocialCreditReceived", period=target, source_period=source_day, amount=award["amount"])
    return {"reward": rewards}


def preflight(data, path):
    configured = rules(data)
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"social_credit_accounts", "social_credit_battles", "social_credit_claims", "social_credit_rollovers"}
        if not required & tables:
            from terralocal.server.persistence.migrations import revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            if version is not None and revision_at_least(version[0], "0060_social_credit"):
                raise ValueError("信用版本已声明但缺少来源表")
            return
        if not required <= tables:
            raise ValueError("信用来源表不完整")

        def records(table, json_fields=(), bool_fields=()):
            for raw in db.execute('SELECT * FROM "' + table + '"'):
                row = dict(raw)
                for key in json_fields:
                    row[key] = json.loads(row[key]) if row[key] is not None else None
                for key in bool_fields:
                    if row[key] not in (0, 1):
                        raise ValueError("信用布尔字段无效")
                    row[key] = bool(row[key])
                yield SimpleNamespace(**row)

        accounts = {r.account_id: r for r in records("social_credit_accounts", ("definition",), ("first_overflow_used",))}
        uses = list(records("social_credit_battles", ("source", "settlement")))
        by_id = {use.battle_id: use for use in uses}
        for raw in db.execute("SELECT id,native_context FROM battle_sessions WHERE instr(native_context,?)>0", (KEY,)):
            context = json.loads(raw["native_context"])
            row = by_id.get(raw["id"])
            if row is None or context.get(KEY) != {"policy": POLICY, "source_hash": row.source_hash}:
                raise ValueError("战斗已绑定信用但缺少独立来源")
        for row in uses:
            _source(data, row)
            raw = db.execute("SELECT * FROM battle_sessions WHERE id=?", (row.battle_id,)).fetchone()
            if raw is not None:
                battle = dict(raw)
                for key in ("native_context", "squad_snapshot", "settlement"):
                    battle[key] = json.loads(battle[key]) if battle[key] is not None else None
                battle["practice"] = bool(battle["practice"])
                _live(data, row, SimpleNamespace(**battle))
        for row in accounts.values():
            owner = db.execute("SELECT uid FROM accounts WHERE id=?", (row.account_id,)).fetchone()
            if owner is None:
                raise ValueError("信用账号缺少本人身份")
            _account(row, configured, owner[0])
        for row in records("social_credit_claims", ("definition",)):
            state = accounts[row.account_id]
            _claim(data, row, state, uses)
        forgiven = set()
        for row in sorted(records("social_credit_rollovers", ("definition",)), key=lambda r: (r.account_id, r.period)):
            state, value = accounts[row.account_id], row.definition
            fields = {"policy", "rules_hash", "uid", "period", "processed_at", "before", "after", "first_overflow"}
            if (type(value) is not dict or set(value) != fields or value["policy"] != POLICY
                    or value["rules_hash"] != state.rules_hash or value["uid"] != state.uid or value["period"] != row.period
                    or row.definition_hash != fingerprint(value) or day(row.period) > state.last_period
                    or day(row.period) <= period(state.initialized_at)
                    or type(value["before"]) is not int or not state.definition["limit"] < value["before"] <= 2_000_000_000
                    or type(value["after"]) is not int or type(value["first_overflow"]) is not bool
                    or value["after"] != (value["before"] if value["first_overflow"] else state.definition["limit"])
                    or not state.initialized_at <= value["processed_at"] <= state.last_at
                    or period(value["processed_at"]) < row.period):
                raise ValueError("信用跨日截断来源无效")
            if value["first_overflow"]:
                if row.account_id in forgiven:
                    raise ValueError("首次溢出保护被重复使用")
                forgiven.add(row.account_id)
            elif row.account_id not in forgiven:
                raise ValueError("溢出截断缺少首次保护依据")
        if forgiven != {r.account_id for r in accounts.values() if r.first_overflow_used}:
            raise ValueError("首次溢出保护缺少独立记录")
