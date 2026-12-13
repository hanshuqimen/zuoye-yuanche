"""Earned login days and native CHECKIN_ONLY claims, never calendar backfills."""

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.activity_checkin import POLICY
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

TABLES = {"activity_checkin_states", "activity_reward_supplies"}


def rules(data):
    return data.checkin_activities if data is not None else {}


def invalid():
    raise DomainError("ACTIVITY_CHECKIN_STATE", "累计签到的登录天数、选项或奖励来源不一致，请保留存档", 503)


def period(at):
    # This ordinal has exactly the existing CN 04:00 boundary, without locale parsing.
    return (at + 4 * 3600) // 86400


def validate_states(ctx):
    catalog, result = rules(ctx.data), {}
    for row in ctx.rows(m.ActivityCheckinState):
        definition = catalog.get(row.activity_id)
        if (definition is None or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or row.rules_hash != definition["hash"] or not same_json_value(row.definition, definition["binding"])
                or type(row.attendance) is not list or not 1 <= len(row.attendance) <= len(definition["days"])
                or any(type(t) is not int or not definition["start"] <= t < definition["end"] for t in row.attendance)
                or any(period(a) >= period(b) for a,b in zip(row.attendance, row.attendance[1:]))):
            invalid()
        result[row.activity_id] = row
    return result


def attend(ctx):
    if not rules(ctx.data):
        return False
    from terralocal.server.domain.activity_rewards import validate

    validate(ctx)
    states = validate_states(ctx)
    local = ctx.local_session
    if local is None or local.kind != "game" or local.account_id != ctx.account_id:
        return False
    changed = False
    for key, definition in rules(ctx.data).items():
        if not definition["start"] <= ctx.now < definition["end"]:
            continue
        state = states.get(key)
        if state is None:
            state = m.ActivityCheckinState(account_id=ctx.account_id, activity_id=key,
                gamedata_hash=ctx.data.manifest["hash"], policy=POLICY, rules_hash=definition["hash"],
                definition=definition["binding"], attendance=[ctx.now])
            ctx.session.add(state)
        elif len(state.attendance) < len(definition["days"]) and period(ctx.now) > period(state.attendance[-1]):
            state.attendance = [*state.attendance, ctx.now]
        else:
            continue
        changed = True
        ctx.emit("ActivityCheckinDayEarned", activity_id=key, day_index=len(state.attendance)-1, policy=POLICY)
    ctx.session.flush()
    return changed


def selection(definition, activity_id, index, option, claims, *, at):
    """Resolve a concrete previous-option edge, not a suffix-derived reward."""
    day = definition["days"][str(index)]
    dynamic = definition["dynamic"]
    if dynamic is None or index not in {v["showDay"] for v in dynamic["dynCheckInDict"].values()}:
        if option not in (None, ""):
            raise DomainError("INVALID_CHECKIN_OPTION", "这项签到不接受动态选项")
        return day["itemList"], None
    node = dynamic["initOption"]
    for earlier in range(index):
        prior = claims.get((activity_id, f"day:{earlier}"))
        if prior is None or prior.claimed_at > at:
            raise DomainError("CHECKIN_OPTION_PREREQUISITE", "请先完成此前的签到选择", 409)
        node = prior.definition.get("option")
    branch = dynamic["dynCheckInDict"].get(node)
    if branch is None or branch["showDay"] != index or option not in branch["optionList"]:
        raise DomainError("INVALID_CHECKIN_OPTION", "签到选项不属于当前选择分支")
    rewards = dynamic["dynItemDict"].get(option) if day["isDynItem"] else day["itemList"]
    if rewards is None:
        raise DomainError("INVALID_CHECKIN_OPTION", "签到动态奖励缺少匹配末端", 503)
    return rewards, option


def validate_claim(ctx, row, claims, states):
    from terralocal.server.domain import activity_itempacks

    definition, state = rules(ctx.data).get(row.activity_id), states.get(row.activity_id)
    if (definition is None or state is None or row.policy not in {POLICY, activity_itempacks.POLICY}
            or row.gamedata_hash != ctx.data.manifest["hash"] or type(row.claimed_at) is not int
            or not definition["start"] <= row.claimed_at < definition["end"]
            or type(row.definition) is not dict
            or not same_json_value(row.definition.get("catalog"), definition["binding"])):
        invalid()
    if row.policy == POLICY:
        if set(row.definition) != {"catalog", "option"} or row.rules_hash != definition["hash"]:
            invalid()
    else:
        try:
            packs = activity_itempacks.bindings(ctx.data, row.rewards)
        except (DomainError, KeyError, TypeError):
            invalid()
        if (not packs or set(row.definition) != {"catalog", "option", "packs"}
                or not same_json_value(row.definition["packs"], packs)
                or row.rules_hash != activity_itempacks.claim_hash(definition, packs)):
            invalid()
    parts = row.claim_key.split(":")
    if len(parts) != 2 or parts[0] not in {"day", "extra"} or not parts[1].isascii() or not parts[1].isdecimal():
        invalid()
    index = int(parts[1])
    if str(index) != parts[1]:
        invalid()
    if parts[0] == "day":
        if index >= len(state.attendance) or row.claimed_at < state.attendance[index]:
            invalid()
        try:
            expected, option = selection(definition, row.activity_id, index, row.definition["option"], claims, at=row.claimed_at)
        except (DomainError, KeyError, TypeError):
            invalid()
        if option != row.definition["option"]:
            invalid()
    else:
        if index >= len(definition["extra"]) or row.definition["option"] is not None:
            invalid()
        extra = definition["extra"][index]
        count = sum(t <= row.claimed_at for t in state.attendance)
        if count < extra["relativeData"] or row.claimed_at <= extra["absolutData"]:
            invalid()
        expected = extra["itemList"]
    if not same_json_value(row.rewards, expected):
        invalid()
    return definition


def snapshot(ctx):
    from terralocal.server.domain.activity_rewards import validate

    claims, states = validate(ctx), validate_states(ctx)
    result = {}
    for key, definition in rules(ctx.data).items():
        if not definition["start"] <= ctx.now < definition["end"]:
            continue
        state = states.get(key)
        times = state.attendance if state is not None else []
        history = [int((key, f"day:{i}") not in claims) for i in range(len(times))]
        selected = [claims[(key, f"day:{i}")].definition["option"] for i in range(len(times))
                    if (key, f"day:{i}") in claims and claims[(key, f"day:{i}")].definition["option"] is not None]
        high_water = max([ctx.now, *times])
        extra = [int((key, f"extra:{i}") not in claims) for i, item in enumerate(definition["extra"])
                 if len(times) >= item["relativeData"] and high_water > item["absolutData"]]
        result[key] = {"history": history, "dynOpt": selected, "extraHistory": extra}
    return result


def claim(ctx, activity_id, index, option=None):
    from terralocal.server.domain import activity_itempacks
    from terralocal.server.domain.activity_rewards import grant, validate

    if type(index) is not int or not 0 <= index < 64 or option is not None and (type(option) is not str or len(option) > 96):
        raise DomainError("INVALID_CHECKIN_INDEX", "签到序号或选项格式非法")
    definition = rules(ctx.data).get(activity_id)
    if definition is None:
        table = ctx.data.table("activity_table") if "activity_table" in ctx.data.manifest["tables"] else {}
        if activity_id in table.get("basicInfo", {}):
            raise NotImplementedFeature("此活动不是已匹配的累计签到")
        raise DomainError("UNKNOWN_CHECKIN_ACTIVITY", "签到活动不在当前数据中", 404)
    if not definition["start"] <= ctx.now < definition["end"]:
        raise DomainError("CHECKIN_ACTIVITY_CLOSED", "签到活动尚未开始或已经结束", 409)
    claims, states = validate(ctx), validate_states(ctx)
    state = states.get(activity_id)
    if state is None or not state.attendance or ctx.now < state.attendance[0]:
        raise DomainError("CHECKIN_LOGIN_REQUIRED", "请先通过游戏登录同步签到资格", 409)
    kind = "extra" if option == "ex" else "day"
    key = f"{kind}:{index}"
    if (activity_id, key) in claims:
        raise DomainError("CHECKIN_ALREADY_CLAIMED", "这项签到奖励已经领取", 409)
    if kind == "extra":
        if index >= len(definition["extra"]):
            raise DomainError("INVALID_CHECKIN_INDEX", "额外签到序号超出范围")
        extra = definition["extra"][index]
        if sum(t <= ctx.now for t in state.attendance) < extra["relativeData"] or ctx.now <= extra["absolutData"]:
            raise DomainError("CHECKIN_EXTRA_LOCKED", "尚未满足额外签到的日期和累计登录条件", 409)
        rewards, option = extra["itemList"], None
    else:
        if index >= len(state.attendance) or ctx.now < state.attendance[index]:
            raise DomainError("CHECKIN_DAY_NOT_EARNED", "尚未获得这一天的累计签到资格", 409)
        rewards, option = selection(definition, activity_id, index, option, claims, at=ctx.now)
    packs = activity_itempacks.bindings(ctx.data, rewards)
    policy = activity_itempacks.POLICY if packs else POLICY
    saved_definition = {"catalog": definition["binding"], "option": option, **({"packs": packs} if packs else {})}
    row = m.ActivityRewardClaim(account_id=ctx.account_id, activity_id=activity_id, claim_key=key,
        activity_type="CHECKIN_ONLY", gamedata_hash=ctx.data.manifest["hash"], policy=policy,
        rules_hash=activity_itempacks.claim_hash(definition, packs) if packs else definition["hash"], definition=saved_definition,
        rewards=rewards, claimed_at=ctx.now)
    ctx.session.add(row)
    ctx.session.flush()
    items = grant(ctx, row, definition)
    ctx.emit("ActivityCheckinRewardClaimed", activity_id=activity_id, claim_key=key, option=option, policy=policy)
    return {"items": items}


def preflight(data, path):
    rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import ACTIVITY_CHECKIN_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        saved = any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in TABLES & tables)
        checkin_claims = "activity_reward_claims" in tables and db.execute(
            "SELECT 1 FROM activity_reward_claims WHERE activity_type='CHECKIN_ONLY' LIMIT 1").fetchone()
        if TABLES - tables:
            if saved or checkin_claims or version and revision_at_least(version[0], ACTIVITY_CHECKIN_REVISION):
                raise ValueError("累计签到存档缺少登录或物品来源表，不能补空")
            return
        if not saved and not checkin_claims:
            return
        for name in TABLES:
            if db.execute(f"PRAGMA foreign_key_check({name})").fetchone():
                raise ValueError("累计签到存档的来源引用不完整")
        from terralocal.server.domain.activity_cosmetics import TABLES as cosmetic_tables

        include_cosmetics = cosmetic_tables <= tables
    from terralocal.server.domain.activity_rewards import validate
    from terralocal.server.domain.context import Context

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for account in session.scalars(select(m.Account.id)):
                validate(Context(session, data, account), include_cosmetics=include_cosmetics)
    except (DomainError, ValueError, KeyError, TypeError) as error:
        raise ValueError("累计签到存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
