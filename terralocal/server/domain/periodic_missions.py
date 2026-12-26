"""Calendar assignment and auditable periodic counters and claim projection."""

import copy
import json
import sqlite3
from contextlib import closing
from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import or_, select

from terralocal.server.domain.clock import CN_EPOCH, MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "versioned-periodic-counter-sources-v1"
NAMES = {"PeriodicBattleSettled", "OperatorLeveled", "RecruitCompleted", "SocialShopPurchased", "SocialCreditReceived", "BuildingVisited"}
TABLES = {"periodic_mission_accounts", "periodic_mission_periods", "periodic_mission_events"}


def configured(data):
    return getattr(data, "periodic_mission_catalog", None) if data else None


def key(category, at):
    if category not in {"DAILY", "WEEKLY"} or type(at) is not int or not 0 <= at <= MAX_TIMESTAMP:
        raise ValueError("周期任务时间或类别无效")
    date = CN_EPOCH + timedelta(seconds=at, hours=-4)
    if category == "WEEKLY":
        date -= timedelta(days=date.weekday())
    return date.strftime("%Y-%m-%d")


def _owner(ctx):
    return ctx.session.get(m.Account, ctx.account_id).uid


def _account(source, owner, state):
    if (source is None or state.uid != owner or state.data_hash != source.data_hash or state.catalog_hash != source.hash
            or type(state.initialized_at) is not int or type(state.last_at) is not int
            or not 0 <= state.initialized_at <= state.last_at <= MAX_TIMESTAMP):
        raise ValueError("周期任务账号、来源或时间不匹配")


def _selection(source, category, at, owner, opening):
    selected = source.selection(category, at)
    if selected is None:
        return None
    return {"policy": POLICY, "uid": owner, "selection": selected, "opening": copy.deepcopy(opening),
            "opening_policy": "preserve-existing-counters-without-retroactive-points"}


def _period(source, owner, state, row):
    value = row.definition
    if (type(row.created_at) is not int or not state.initialized_at <= row.created_at <= state.last_at
            or row.period != key(row.category, row.created_at) or type(value) is not dict
            or row.definition_hash != fingerprint(value)):
        raise ValueError("周期任务分配来源或日期无效")
    expected = _selection(source, row.category, row.created_at, owner, value.get("opening"))
    if expected is None or expected != value or type(value["opening"]) is not dict:
        raise ValueError("周期任务组与当时日历不一致")
    members = {r["id"] for r in expected["selection"]["missions"]}
    for ident, original in value["opening"].items():
        if (ident not in members or type(original) is not dict or set(original) != {"progress", "claimed"}
                or type(original["progress"]) is not int or not 0 <= original["progress"] <= 2_000_000_000
                or type(original["claimed"]) is not bool):
            raise ValueError("周期任务旧计数基线无效")


def _reconcile(ctx):
    source = configured(ctx.data)
    state = ctx.session.get(m.PeriodicMissionAccount, ctx.account_id)
    if source is None:
        if state is not None:
            raise DomainError("PERIODIC_DATA_UNAVAILABLE", "周期任务保存缺少匹配目录", 503)
        return False
    owner, changed, new_account = _owner(ctx), False, state is None
    if state is None:
        state = m.PeriodicMissionAccount(account_id=ctx.account_id, uid=owner, data_hash=source.data_hash,
            catalog_hash=source.hash, initialized_at=ctx.now, last_at=ctx.now)
        ctx.session.add(state)
        changed = True
    _account(source, owner, state)
    if ctx.now < state.last_at:
        return False
    previous_at = state.last_at
    for category in ("DAILY", "WEEKLY"):
        target = key(category, ctx.now)
        selected = source.selection(category, ctx.now)
        if selected is None:
            continue
        row = ctx.session.get(m.PeriodicMissionPeriod, (ctx.account_id, category, target))
        if row is not None:
            _period(source, owner, state, row)
            if row.definition["selection"] != selected:
                raise ValueError("同一日期内的任务组变化尚未适配")
            continue
        if (not new_account and key(category, previous_at) == target
                and source.selection(category, previous_at) is not None):
            raise ValueError("周期任务保存缺少已分配来源")
        ids = {r["id"] for r in selected["missions"]}
        opening = {r.mission_id: {"progress": r.progress, "claimed": r.claimed}
                   for r in ctx.rows(m.MissionProgress) if r.period == target and r.mission_id in ids}
        value = _selection(source, category, ctx.now, owner, opening)
        ctx.session.add(m.PeriodicMissionPeriod(account_id=ctx.account_id, category=category, period=target,
            created_at=ctx.now, definition=value, definition_hash=fingerprint(value)))
        state.last_at = ctx.now
        changed = True
    ctx.session.flush()
    return changed


def reconcile(ctx):
    try:
        return _reconcile(ctx)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise DomainError("PERIODIC_STATE_INVALID", "周期任务保存无法核实，未重新生成来源", 503) from error


def _facts(data, event, get):
    if event.event_type not in NAMES or type(event.payload) is not dict or event.payload.get("value") != 1:
        raise ValueError("周期任务事件类型或次数无效")
    payload = event.payload
    if event.event_type == "BuildingVisited":
        from terralocal.server.domain.building_visits import require_event

        return require_event(data, event, get)
    if event.event_type in {"OperatorLeveled", "RecruitCompleted"}:
        return {"kind": event.event_type, "quantity": 1}
    if event.event_type == "SocialShopPurchased":
        row = get(m.SocialShopPurchase, (event.account_id, payload.get("good_id")))
        if (row is None or row.purchased_at != event.occurred_at or row.period != payload.get("period")
                or row.amount != payload.get("amount")):
            raise ValueError("信用购买事件缺少同事务来源")
        return {"kind": "SocialShopPurchased", "quantity": 1, "source_hash": row.definition_hash}
    if event.event_type == "SocialCreditReceived":
        row = get(m.SocialCreditClaim, (event.account_id, payload.get("period")))
        if row is None or row.claimed_at != event.occurred_at or row.amount != payload.get("amount"):
            raise ValueError("收取信用事件缺少领取来源")
        return {"kind": "SocialCreditReceived", "quantity": 1, "source_hash": row.definition_hash}
    battle = get(m.BattleSession, payload.get("battle_id"))
    if (battle is None or battle.account_id != event.account_id or battle.finished_at != event.occurred_at
            or battle.state not in {"FINISHED", "ABORTED"} or type(payload.get("stars")) is not int
            or not 0 <= payload["stars"] <= 3 or type(payload.get("kills")) is not int
            or not 0 <= payload["kills"] <= 2_000_000_000 or payload.get("practice") != battle.practice
            or not battle.settlement or battle.settlement.get("stars") != payload["stars"]):
        raise ValueError("周期战斗计数缺少完成的自有战斗")
    from terralocal.server.domain.ordinary_assists import require

    capture = require(data, battle)
    return {"kind": "PeriodicBattleSettled", "stage_id": battle.stage_id, "practice": battle.practice,
        "stars": payload["stars"], "kills": payload["kills"],
        "assist": capture is not None, "is_friend": bool(capture and capture.is_friend),
        "capture_hash": capture.hash if capture else None}


def _definition(data, source, owner, event, get):
    return {"policy": POLICY, "uid": owner, "catalog_hash": source.hash,
        "event": {"id": event.id, "name": event.event_type, "at": event.occurred_at,
                  "payload": copy.deepcopy(event.payload)}, "facts": _facts(data, event, get)}


def record(ctx, event):
    source = configured(ctx.data)
    if source is None or event.event_type not in NAMES:
        return
    if event.account_id != ctx.account_id:
        raise DomainError('PERIODIC_EVENT_ACCOUNT', '周期任务事件不属于当前账号', 503)
    try:
        reconcile(ctx)
        state = ctx.session.get(m.PeriodicMissionAccount, ctx.account_id)
        if ctx.now < state.last_at:
            raise DomainError("PERIODIC_CLOCK_REWIND", "周期任务计数不能因调时回退重复产生", 409)
        value = _definition(ctx.data, source, state.uid, event, ctx.session.get)
        periods = {c: key(c, ctx.now) if source.selection(c, ctx.now) else None for c in ("DAILY", "WEEKLY")}
        row = ctx.session.get(m.PeriodicMissionEvent, (ctx.account_id, event.id))
        if row is not None:
            if row.definition != value or row.definition_hash != fingerprint(value):
                raise ValueError("同一事件的周期计数来源冲突")
            return
        ctx.session.add(m.PeriodicMissionEvent(account_id=ctx.account_id, event_id=event.id, occurred_at=ctx.now,
            daily_period=periods["DAILY"], weekly_period=periods["WEEKLY"], definition=value, definition_hash=fingerprint(value)))
        state.last_at = ctx.now
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise DomainError("PERIODIC_EVENT_INVALID", "周期任务事件无法核实，操作已回滚", 503) from error


def battle_finished(ctx, battle, stars, kills):
    if configured(ctx.data) is not None:
        ctx.emit("PeriodicBattleSettled", battle_id=battle.id, stars=stars, kills=kills, practice=battle.practice)


def _event(data, source, owner, state, row, get):
    event = get(m.DomainEvent, row.event_id)
    if (event is None or event.account_id != state.account_id or event.occurred_at != row.occurred_at
            or not state.initialized_at <= row.occurred_at <= state.last_at
            or row.daily_period != (key("DAILY", row.occurred_at) if source.selection("DAILY", row.occurred_at) else None)
            or row.weekly_period != (key("WEEKLY", row.occurred_at) if source.selection("WEEKLY", row.occurred_at) else None)):
        raise ValueError("周期计数缺少事件或日期归属")
    expected = _definition(data, source, owner, event, get)
    if row.definition != expected or row.definition_hash != fingerprint(expected):
        raise ValueError("周期事件的快照或来源被改变")


def contribution(rule, facts):
    name, template = facts["kind"], rule["template"]
    mapped = {"OperatorLeveled": "UpgradeChar", "RecruitCompleted": "NormalGacha",
              "SocialShopPurchased": "BuyShopItem", "SocialCreditReceived": "ReceiveSocialPoint", "BuildingVisited": "VisitBuilding"}
    if name in mapped:
        return int(template == mapped[name])
    if name != "PeriodicBattleSettled" or facts["practice"] or facts["stars"] == 0:
        return 0
    if template == "CompleteStageAnyType":
        return int(facts["stars"] >= (3 if rule["params"][2] == "3" else 1))
    if template == "EnemyKillInAnyStage":
        return facts["kills"] if facts["stars"] >= (3 if rule["params"][2] == "3" else 1) else 0
    if template == "StageWithAssistChar":
        # The task explicitly names friend support. Positive friend evidence is
        # supported; nonfriend qualification remains unverified, never inferred.
        return int(facts["assist"] and facts["is_friend"])
    return 0  # Boss/base and other mode sources have not been implemented.


def project(ctx, *, at):
    source = configured(ctx.data)
    if source is None:
        return None
    try:
        owner = _owner(ctx)
        state = ctx.session.get(m.PeriodicMissionAccount, ctx.account_id)
        if state is not None:
            _account(source, owner, state)
        targets = {c: key(c, at) for c in ("DAILY", "WEEKLY")}
        events = ctx.session.scalars(select(m.PeriodicMissionEvent).where(
            m.PeriodicMissionEvent.account_id == ctx.account_id,
            or_(m.PeriodicMissionEvent.daily_period == targets["DAILY"],
                m.PeriodicMissionEvent.weekly_period == targets["WEEKLY"]))).all()
        for row in events:
            if state is None:
                raise ValueError("周期事件缺少账号来源")
            _event(ctx.data, source, owner, state, row, ctx.session.get)
        result = {"missions": {}, "missionRewards": {"dailyPoint": 0, "weeklyPoint": 0, "rewards": {}}}
        from terralocal.server.domain.periodic_rewards import ledger

        history = ledger(ctx)["periods"]
        for category, target in targets.items():
            current_selection = source.selection(category, at)
            if current_selection is None:
                result["missions"][category] = {}
                result["missionRewards"]["rewards"][category] = {}
                continue
            row = ctx.session.get(m.PeriodicMissionPeriod, (ctx.account_id, category, target))
            if row is not None:
                if state is None:
                    raise ValueError("周期分配缺少账号来源")
                _period(source, owner, state, row)
                if row.definition["selection"] != current_selection:
                    raise ValueError("同一日期内的任务组变化尚未适配")
                value = row.definition
            else:
                if any((event.daily_period if category == "DAILY" else event.weekly_period) == target for event in events):
                    raise ValueError("周期事件的任务分配已丢失")
                selected = source.selection(category, at)
                ids = {r["id"] for r in selected["missions"]} if selected else set()
                opening = {r.mission_id: {"progress": r.progress, "claimed": r.claimed}
                           for r in ctx.rows(m.MissionProgress) if r.period == target and r.mission_id in ids}
                value = _selection(source, category, at, owner, opening)
            projected = {}
            if value:
                opening, selected = value["opening"], value["selection"]
                point_state = history.get((category, target), {"claimed": set(), "redeemed": set(), "points": 0})
                for rule in selected["missions"]:
                    original = opening.get(rule["id"], {"progress": 0, "claimed": False})
                    count = original["progress"] + sum(contribution(rule, event.definition["facts"]) for event in events
                        if (event.daily_period if category == "DAILY" else event.weekly_period) == target)
                    ready = all(opening.get(p, {}).get("claimed", False) or p in point_state["claimed"]
                                for p in rule["predecessors"])
                    claimed = original["claimed"] or rule["id"] in point_state["claimed"]
                    projected[rule["id"]] = {"state": 3 if claimed else 2 if ready else 1,
                        "progress": [{"target": rule["target"], "value": min(rule["target"], count), "compare": ">="}]}
                result["missionRewards"][category.lower() + "Point"] = point_state["points"]
                result["missionRewards"]["rewards"][category] = {
                    r["id"]: int(r["id"] in point_state["redeemed"]) for r in selected["rewards"]}
            else:
                result["missionRewards"]["rewards"][category] = {}
            result["missions"][category] = projected
        return result
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        raise DomainError("PERIODIC_STATE_INVALID", "周期任务保存无法核实", 503) from error


def reassert(data, mission, delta):
    """Converge both previous-pool and fresh-sync clients at a calendar change."""
    source = configured(data)
    if source is None:
        return
    modified = delta["modified"].setdefault("mission", {})
    modified.setdefault("missions", {}).update({c: mission["missions"][c] for c in ("DAILY", "WEEKLY")})
    modified["missionRewards"] = mission["missionRewards"]
    for category in ("DAILY", "WEEKLY"):
        inactive = {ident: 1 for ident, rule in source.rules.items()
                    if rule["category"] == category and ident not in mission["missions"][category]}
        rewards = {r["id"]: 1 for group in source.reward_groups.values() for r in group
                   if r["category"] == category and r["id"] not in mission["missionRewards"]["rewards"][category]}
        if inactive:
            delta["deleted"].setdefault("mission", {}).setdefault("missions", {}).setdefault(category, {}).update(inactive)
        if rewards:
            delta["deleted"].setdefault("mission", {}).setdefault("missionRewards", {}).setdefault(
                "rewards", {}).setdefault(category, {}).update(rewards)


def preflight(data, path):
    source = configured(data)
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not TABLES & tables:
            from terralocal.server.persistence.migrations import revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            if version and revision_at_least(version[0], "0062_periodic_missions"):
                raise ValueError("周期任务版本缺少来源表")
            return
        if not TABLES <= tables:
            raise ValueError("周期任务来源表不完整")

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.name not in values:
                    continue
                if column.type.__class__.__name__ == "JSON" and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
                elif column.type.__class__.__name__ == "Boolean":
                    if values[column.name] not in (0, 1):
                        raise ValueError("周期来源的布尔字段无效")
                    values[column.name] = bool(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            columns = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(columns) != len(args):
                raise ValueError("周期来源主键不匹配")
            sql = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in columns)
            row = db.execute(sql, args).fetchone()
            return convert(model, row) if row is not None else None

        owners = {r["id"]: r["uid"] for r in db.execute("SELECT id,uid FROM accounts")}
        states = {r["account_id"]: convert(m.PeriodicMissionAccount, r) for r in db.execute("SELECT * FROM periodic_mission_accounts")}
        for ident, state in states.items():
            if ident not in owners:
                raise ValueError("周期任务缺少账号身份")
            _account(source, owners[ident], state)
        periods = set()
        for raw in db.execute("SELECT * FROM periodic_mission_periods"):
            row = convert(m.PeriodicMissionPeriod, raw)
            if row.account_id not in states:
                raise ValueError("周期分配缺少账号绑定")
            _period(source, owners[row.account_id], states[row.account_id], row)
            periods.add((row.account_id, row.category, row.period))
        for raw in db.execute("SELECT * FROM periodic_mission_events"):
            row = convert(m.PeriodicMissionEvent, raw)
            if row.account_id not in states:
                raise ValueError("周期事件缺少账号绑定")
            _event(data, source, owners[row.account_id], states[row.account_id], row, get)
            if any(p is not None and (row.account_id, c, p) not in periods
                   for c, p in (("DAILY", row.daily_period), ("WEEKLY", row.weekly_period))):
                raise ValueError("周期事件缺少当时的任务分配")
