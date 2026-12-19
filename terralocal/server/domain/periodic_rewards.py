"""Auditable periodic stamp claims, separate redemptions and timed supplies.

Wire evidence is the frozen plain type index and a historical public client
wrapper. Original-client consumption of the new nonzero state remains to verify.
The supply deadline uses the explicit CN game-week policy below, not an activity
or mail deadline. It is not claimed as a captured official Monday-edge response.
"""

import copy
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import timedelta
from functools import wraps
from types import SimpleNamespace

from terralocal.server.domain import periodic_missions as periodic
from terralocal.server.domain.clock import CN_EPOCH, MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "periodic-stamp-claims-and-exchanges-v1"
SUPPLY_POLICY = "cn-game-week-start-plus-fourteen-days-v1"
LIMIT = 2_000_000_000
POINT = "PeriodicMissionClaimed"
REWARD = "PeriodicRewardRedeemed"
GRANTED, USED, EXPIRED = "PeriodicSupplyGranted", "PeriodicSupplyUsed", "PeriodicSupplyExpired"
TABLES = {"periodic_point_claims", "periodic_reward_claims", "periodic_supply_grants"}


def checked(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, StopIteration) as error:
            raise DomainError("PERIODIC_REWARD_STATE", "任务积分、奖励或药品来源无法核实，操作已回滚", 503) from error
    return call


def supply_deadline(at):
    """Explicit local boundary model; 04:00 is the first invalid second."""
    if type(at) is not int or not 0 <= at <= MAX_TIMESTAMP:
        raise ValueError("周期药品领取时间无效")
    try:
        date = CN_EPOCH + timedelta(seconds=at, hours=-4)
        monday = date.replace(hour=4, minute=0, second=0, microsecond=0) - timedelta(days=date.weekday())
        result = int((monday + timedelta(days=14) - CN_EPOCH).total_seconds())
    except OverflowError as error:
        raise ValueError("周期药品到期时间超出客户端范围") from error
    if not at < result <= MAX_TIMESTAMP:
        raise ValueError("周期药品到期时间超出客户端范围")
    return result


def _supplies(data, reward, at):
    result = {}
    for item in reward["items"]:
        if item["type"] != "AP_SUPPLY":
            continue
        row = data.table("item_table").get("apSupplies", {}).get(item["id"])
        if (reward["category"] != "WEEKLY" or type(row) is not dict or row.get("id") != item["id"]
                or row.get("hasTs") is not True or type(row.get("ap")) is not int or not 1 <= row["ap"] <= LIMIT):
            raise ValueError("周期药品缺少匹配的恢复量或已实现期限来源")
        result[item["id"]] = {"ap": row["ap"], "expires_at": supply_deadline(at), "policy": SUPPLY_POLICY}
    return result


def _base(data, account_id, owner, category, period, at, get, bases=None):
    if type(at) is not int:
        raise ValueError("任务领取时间不是整数")
    key = (account_id, owner, category, period, at)
    if bases is not None and key in bases:
        return bases[key]
    source = periodic.configured(data)
    state = get(m.PeriodicMissionAccount, account_id)
    periodic._account(source, owner, state)
    allocation = get(m.PeriodicMissionPeriod, (account_id, category, period))
    if allocation is None or type(at) is not int or not allocation.created_at <= at <= state.last_at:
        raise ValueError("任务领取缺少周期分配或时间来源")
    periodic._period(source, owner, state, allocation)
    selected = allocation.definition["selection"]
    if periodic.key(category, at) != period or source.selection(category, at) != selected:
        raise ValueError("任务领取日期或开放组不匹配")
    result = source, state, allocation, selected
    if bases is not None:
        bases[key] = result
    return result


def _audit(ctx, name, payload):
    # These new ledger event names have no legacy mission-counter subscription.
    event = m.DomainEvent(id=str(uuid.uuid4()), account_id=ctx.account_id,
        event_type=name, occurred_at=ctx.now, payload={"value": 1, **payload})
    ctx.session.add(event)
    return event.id


def _check_audit(row, name, ident, get):
    event = get(m.DomainEvent, row.event_id)
    if (event is None or event.account_id != row.account_id or event.event_type != name
            or event.occurred_at != row.claimed_at or fingerprint(event.payload) != fingerprint({"value": 1, "category": row.category,
                "period": row.period, "id": ident, "definition_hash": row.definition_hash})):
        raise ValueError("任务领取记录与原子事件不匹配")


def _point_value(data, owner, row, claims, get, bases=None):
    source, state, allocation, selected = _base(data, row.account_id, owner, row.category, row.period, row.claimed_at, get, bases)
    rule = next(r for r in selected["missions"] if r["id"] == row.mission_id)
    opening = allocation.definition["opening"]
    original = opening.get(row.mission_id, {"progress": 0, "claimed": False})
    if original["claimed"]:
        raise ValueError("未知旧领取不能追补积分")
    ids = row.definition.get("source_events")
    if type(ids) is not list or ids != sorted(set(ids)) or any(type(i) is not str for i in ids):
        raise ValueError("任务积分计数来源不规范")
    count = original["progress"]
    for ident in ids:
        event = get(m.PeriodicMissionEvent, (row.account_id, ident))
        if (event is None or event.occurred_at > row.claimed_at
                or (event.daily_period if row.category == "DAILY" else event.weekly_period) != row.period):
            raise ValueError("积分领取缺少当时的自有计数事件")
        periodic._event(data, source, owner, state, event, get)
        increment = periodic.contribution(rule, event.definition["facts"])
        if increment < 1:
            raise ValueError("积分来源与任务条件不匹配")
        count += increment
    if count < rule["target"]:
        raise ValueError("领取时任务尚未完成")
    predecessors = {}
    for ident in rule["predecessors"]:
        previous = claims.get((row.category, row.period, ident))
        if opening.get(ident, {}).get("claimed", False):
            predecessors[ident] = "opening-claimed-without-retroactive-points"
        elif previous is not None and previous.claimed_at <= row.claimed_at:
            predecessors[ident] = previous.definition_hash
        else:
            raise ValueError("任务积分领取缺少前置领取")
    return {"policy": POLICY, "uid": owner, "catalog_hash": source.hash,
        "allocation_hash": allocation.definition_hash, "mission": copy.deepcopy(rule),
        "claimed_at": row.claimed_at, "opening_progress": original["progress"],
        "source_events": ids.copy(), "predecessors": predecessors}


def _reward_value(data, owner, row, claims, rewards, get, bases=None):
    source, _, allocation, selected = _base(data, row.account_id, owner, row.category, row.period, row.claimed_at, get, bases)
    index = next(i for i, r in enumerate(selected["rewards"]) if r["id"] == row.reward_id)
    reward = selected["rewards"][index]
    refs = row.definition.get("point_claims")
    if type(refs) is not list or refs != sorted(set(refs)) or any(type(i) is not str for i in refs):
        raise ValueError("兑换积分来源不规范")
    bindings, total = {}, 0
    for ident in refs:
        claim = claims.get((row.category, row.period, ident))
        if claim is None or claim.claimed_at > row.claimed_at:
            raise ValueError("兑换缺少当时已领取的积分")
        bindings[ident] = claim.definition_hash
        total += claim.definition["mission"]["point"]
    previous = {}
    for prior in selected["rewards"][:index]:
        claim = rewards.get((row.category, row.period, prior["id"]))
        if claim is None or claim.claimed_at > row.claimed_at:
            raise ValueError("奖励档位的前置兑换缺失")
        previous[prior["id"]] = claim.definition_hash
        total -= prior["cost"]
    if total < reward["cost"]:
        raise ValueError("兑换时积分余额不足")
    return {"policy": POLICY, "uid": owner, "catalog_hash": source.hash,
        "allocation_hash": allocation.definition_hash, "reward": copy.deepcopy(reward),
        "claimed_at": row.claimed_at, "point_claims": refs.copy(), "point_bindings": bindings,
        "previous_rewards": previous, "before_points": total, "after_points": total - reward["cost"],
        "supplies": _supplies(data, reward, row.claimed_at)}


def _supply_payload(source, count, claim_hash, **extra):
    return {"value": 1, "inst_id": source.consumable_id, "item_id": source.item_id,
        "category": source.category, "period": source.period, "reward_id": source.reward_id,
        "claim_hash": claim_hash, "count": count, **extra}


def _ledger(data, account_id, owner, get, rows):
    claims = {(r.category, r.period, r.mission_id): r for r in rows(m.PeriodicPointClaim)}
    rewards = {(r.category, r.period, r.reward_id): r for r in rows(m.PeriodicRewardClaim)}
    supplies = {r.consumable_id: r for r in rows(m.PeriodicSupplyGrant)}
    events = [e for e in rows(m.DomainEvent) if e.event_type in {POINT, REWARD, GRANTED, USED, EXPIRED}]
    # Reuse a validated allocation only within this one immutable read. No
    # cache survives a mutation, a transaction, a clock change or a restore.
    bases = {}
    periods, expected_events = {}, {POINT: set(), REWARD: set(), GRANTED: set()}
    for mapping, name, value_function, id_field in ((claims, POINT, _point_value, "mission_id"),
                                                  (rewards, REWARD, _reward_value, "reward_id")):
        for key, row in mapping.items():
            if row.account_id != account_id or type(row.definition) is not dict:
                raise ValueError("任务领奖账号或来源对象无效")
            args = (data, owner, row, claims, get, bases) if name == POINT else (data, owner, row, claims, rewards, get, bases)
            expected = value_function(*args)
            if (row.definition != expected or row.definition_hash != fingerprint(expected)
                    or fingerprint(row.definition) != row.definition_hash):
                raise ValueError("任务领奖来源或版本被改变")
            _check_audit(row, name, getattr(row, id_field), get)
            expected_events[name].add(row.event_id)
            result = periods.setdefault(key[:2], {"claimed": set(), "redeemed": set(), "points": 0})
            if name == POINT:
                result["claimed"].add(row.mission_id)
                result["points"] += expected["mission"]["point"]
            else:
                result["redeemed"].add(row.reward_id)
                result["points"] -= expected["reward"]["cost"]
    if any(not 0 <= result["points"] <= LIMIT for result in periods.values()):
        raise ValueError("任务积分没有守恒")
    expected_supplies = {}
    for key, claim in rewards.items():
        for item in claim.definition["reward"]["items"]:
            if item["type"] == "AP_SUPPLY":
                index = (*key, item["id"])
                expected_supplies[index] = expected_supplies.get(index, 0) + item["count"]
    observed, lots, totals = set(), {}, {}
    for ident, source in supplies.items():
        key = (source.category, source.period, source.reward_id)
        claim, lot = rewards.get(key), get(m.Consumable, ident)
        index = (*key, source.item_id)
        if claim is None or index not in expected_supplies:
            raise ValueError("任务药品缺少兑换来源")
        rule = claim.definition["supplies"][source.item_id]
        if (source.account_id != account_id or source.granted_at != claim.claimed_at
                or lot is None or lot.account_id != account_id or lot.item_id != source.item_id
                or lot.expires_at != rule["expires_at"] or source.credited != expected_supplies[index]
                or any(type(n) is not int or not 0 <= n <= LIMIT for n in (source.credited, source.spent, source.expired, lot.count))
                or lot.count != source.credited - source.spent - source.expired
                or source.expired_at is None and source.expired != 0
                or source.expired_at is not None and (type(source.expired_at) is not int
                    or not rule["expires_at"] <= source.expired_at <= MAX_TIMESTAMP or lot.count != 0)
                or any(r.consumable_id == ident for r in rows(m.ActivityRewardSupply))
                or any(r.consumable_id == ident for r in rows(m.MailSupplyGrant))):
            raise ValueError("任务药品实例、期限或数量不一致")
        observed.add(index)
        lots[ident] = (source, rule, lot, claim)
        totals[ident] = {GRANTED: 0, USED: 0, EXPIRED: 0, "grant_events": 0, "expiry_events": 0}
        expected_events[GRANTED].add(source.event_id)
    if set(expected_supplies) != observed:
        raise ValueError("任务奖励缺少药品实例来源")
    for name, expected in expected_events.items():
        if {e.id for e in events if e.event_type == name} != expected:
            raise ValueError("任务领奖事件与独立来源集合不一致")
    for event in events:
        if event.event_type not in {GRANTED, USED, EXPIRED}:
            continue
        payload = event.payload
        if type(payload) is not dict or payload.get("inst_id") not in lots:
            raise ValueError("任务药品事件缺少实例")
        source, rule, _, claim = lots[payload["inst_id"]]
        state = get(m.PeriodicMissionAccount, account_id)
        if (type(event.occurred_at) is not int or not source.granted_at <= event.occurred_at <= state.last_at
                or type(payload.get("count")) is not int or not 0 <= payload["count"] <= LIMIT):
            raise ValueError("任务药品事件时间或数量无效")
        count, extra = payload["count"], {}
        if event.event_type == GRANTED:
            if event.id != source.event_id or event.occurred_at != source.granted_at or count != source.credited:
                raise ValueError("任务药品发放事件不匹配")
            totals[source.consumable_id]["grant_events"] += 1
            extra = {"expires_at": rule["expires_at"], "ap_per_unit": rule["ap"]}
        elif event.event_type == USED:
            if (count < 1 or event.occurred_at >= rule["expires_at"]
                    or any(type(payload.get(k)) is not int for k in ("ap", "before_ap", "after_ap", "recovery_anchor"))
                    or payload["ap"] != rule["ap"] * count
                    or not 0 <= payload["before_ap"] <= payload["after_ap"] <= LIMIT
                    or payload["after_ap"] != payload["before_ap"] + payload["ap"]
                    or not event.occurred_at <= payload["recovery_anchor"] <= MAX_TIMESTAMP):
                raise ValueError("任务药品使用来源不一致")
            extra = {k: payload[k] for k in ("ap", "before_ap", "after_ap", "recovery_anchor")}
        else:
            if source.expired_at != event.occurred_at or event.occurred_at < rule["expires_at"] or count != source.expired:
                raise ValueError("任务药品到期来源不一致")
            totals[source.consumable_id]["expiry_events"] += 1
        if fingerprint(payload) != fingerprint(_supply_payload(source, count, claim.definition_hash, **extra)):
            raise ValueError("任务药品事件字段不一致")
        totals[source.consumable_id][event.event_type] += count
    for ident, (source, _, _, _) in lots.items():
        total = totals[ident]
        if (total[GRANTED] != source.credited or total[USED] != source.spent or total[EXPIRED] != source.expired
                or total["grant_events"] != 1 or total["expiry_events"] != int(source.expired_at is not None)):
            raise ValueError("任务药品来源事件数量没有守恒")
    return {"periods": periods, "claims": claims, "rewards": rewards, "supplies": lots}


@checked
def ledger(ctx):
    return _ledger(ctx.data, ctx.account_id, ctx.session.get(m.Account, ctx.account_id).uid, ctx.session.get, ctx.rows)


def _prepare(ctx):
    if periodic.configured(ctx.data) is None:
        raise DomainError("PERIODIC_MISSIONS_UNAVAILABLE", "缺少匹配的日周任务目录", 501)
    periodic.reconcile(ctx)
    state = ctx.session.get(m.PeriodicMissionAccount, ctx.account_id)
    if ctx.now < state.last_at:
        raise DomainError("PERIODIC_CLOCK_REWIND", "不能在已记录时间之前重复领取任务", 409)
    return periodic.configured(ctx.data), state, ledger(ctx)


@checked
def confirm(ctx, mission_id):
    source, state, history = _prepare(ctx)
    rule = source.rules.get(mission_id)
    if rule is None:
        raise DomainError("UNKNOWN_PERIODIC_MISSION", "当前数据没有此日周任务", 404)
    category, period = rule["category"], periodic.key(rule["category"], ctx.now)
    selected = source.selection(category, ctx.now)
    if selected is None or mission_id not in selected["group"]["mission_ids"]:
        raise DomainError("PERIODIC_MISSION_NOT_ACTIVE", "任务不属于当前开放周期", 409)
    allocation = ctx.session.get(m.PeriodicMissionPeriod, (ctx.account_id, category, period))
    opening = allocation.definition["opening"]
    original = opening.get(mission_id, {"progress": 0, "claimed": False})
    if original["claimed"] or (category, period, mission_id) in history["claims"]:
        return {}
    for ident in rule["predecessors"]:
        if not opening.get(ident, {}).get("claimed", False) and (category, period, ident) not in history["claims"]:
            raise DomainError("MISSION_LOCKED", "前置任务尚未领取", 409)
    witnesses = [e for e in ctx.rows(m.PeriodicMissionEvent)
        if (e.daily_period if category == "DAILY" else e.weekly_period) == period and e.occurred_at <= ctx.now
        and periodic.contribution(rule, e.definition["facts"]) > 0]
    if original["progress"] + sum(periodic.contribution(rule, e.definition["facts"]) for e in witnesses) < rule["target"]:
        raise DomainError("MISSION_NOT_COMPLETE", "任务尚未完成", 409)
    state.last_at = ctx.now
    row = m.PeriodicPointClaim(account_id=ctx.account_id, category=category, period=period,
        mission_id=mission_id, claimed_at=ctx.now, definition={"source_events": sorted(e.event_id for e in witnesses)})
    row.definition = _point_value(ctx.data, state.uid, row, history["claims"], ctx.session.get)
    row.definition_hash = fingerprint(row.definition)
    row.event_id = _audit(ctx, POINT, {"category": category, "period": period, "id": mission_id,
        "definition_hash": row.definition_hash})
    ctx.session.add(row)
    ctx.session.flush()
    return {}


@checked
def auto_confirm(ctx, category):
    source, _, _ = _prepare(ctx)
    if category not in {"DAILY", "WEEKLY"}:
        raise DomainError("MISSION_BATCH_UNSUPPORTED", "此分类的批量领取尚未实现", 501)
    selected = source.selection(category, ctx.now)
    if selected is None:
        raise DomainError("PERIODIC_MISSION_NOT_ACTIVE", "当前没有开放的此类任务", 409)
    while True:
        view = periodic.project(ctx, at=ctx.now)["missions"][category]
        ready = [r for r in selected["missions"] if view[r["id"]]["state"] == 2
                 and view[r["id"]]["progress"][0]["value"] >= r["target"]]
        if not ready:
            break
        for rule in sorted(ready, key=lambda r: (r["sort"], r["id"])):
            confirm(ctx, rule["id"])
    return {"items": []}  # Periodic task definitions grant stamps, not direct items.


@checked
def exchange(ctx, reward_id):
    source, state, history = _prepare(ctx)
    reward = next((r for group in source.reward_groups.values() for r in group if r["id"] == reward_id), None)
    if reward is None:
        raise DomainError("UNKNOWN_MISSION_REWARD", "当前数据中没有此任务奖励", 404)
    category, period = reward["category"], periodic.key(reward["category"], ctx.now)
    selected = source.selection(category, ctx.now)
    if selected is None or reward_id not in {r["id"] for r in selected["rewards"]}:
        raise DomainError("PERIODIC_REWARD_NOT_ACTIVE", "奖励不属于当前开放周期", 409)
    if (category, period, reward_id) in history["rewards"]:
        return {}
    previous = selected["rewards"][:reward["order"] - 1]
    if any((category, period, r["id"]) not in history["rewards"] for r in previous):
        raise DomainError("MISSION_REWARD_LOCKED", "前一档任务奖励尚未兑换", 409)
    balance = history["periods"].get((category, period), {}).get("points", 0)
    if balance < reward["cost"]:
        raise DomainError("INSUFFICIENT_MISSION_POINTS", "任务积分不足", 409)
    state.last_at = ctx.now
    row = m.PeriodicRewardClaim(account_id=ctx.account_id, category=category, period=period,
        reward_id=reward_id, claimed_at=ctx.now, definition={"point_claims": sorted(
            k[2] for k in history["claims"] if k[:2] == (category, period))})
    row.definition = _reward_value(ctx.data, state.uid, row, history["claims"], history["rewards"], ctx.session.get)
    row.definition_hash = fingerprint(row.definition)
    row.event_id = _audit(ctx, REWARD, {"category": category, "period": period, "id": reward_id,
        "definition_hash": row.definition_hash})
    ctx.session.add(row)
    ctx.rewards([item for item in reward["items"] if item["type"] != "AP_SUPPLY"])
    for item_id, rule in row.definition["supplies"].items():
        count = sum(i["count"] for i in reward["items"] if i["id"] == item_id)
        lot = m.Consumable(account_id=ctx.account_id, item_id=item_id, count=count, expires_at=rule["expires_at"])
        ctx.session.add(lot)
        ctx.session.flush()
        grant = m.PeriodicSupplyGrant(account_id=ctx.account_id, consumable_id=lot.id, category=category,
            period=period, reward_id=reward_id, item_id=item_id, granted_at=ctx.now, credited=count, spent=0, expired=0)
        grant.event_id = _audit(ctx, GRANTED, {k: v for k, v in _supply_payload(grant, count, row.definition_hash,
            expires_at=rule["expires_at"], ap_per_unit=rule["ap"]).items() if k != "value"})
        ctx.session.add(grant)
    ctx.session.flush()
    return {}  # ExchangeMissionRewardsResponse adds no fields to PlayerDeltaResponse.


def supply_snapshot(ctx):
    result = {}
    for ident, (source, rule, lot, _) in ledger(ctx)["supplies"].items():
        result.setdefault(source.item_id, {})[str(ident)] = {"ts": rule["expires_at"], "count": lot.count}
    return result


@checked
def reconcile_supplies(ctx):
    changed = False
    for ident, (source, rule, lot, claim) in ledger(ctx)["supplies"].items():
        if source.expired_at is not None or ctx.now < rule["expires_at"]:
            continue
        source.expired, source.expired_at, lot.count = lot.count, ctx.now, 0
        state = ctx.session.get(m.PeriodicMissionAccount, ctx.account_id)
        state.last_at = max(state.last_at, ctx.now)
        _audit(ctx, EXPIRED, {k: v for k, v in _supply_payload(source, source.expired, claim.definition_hash).items()
            if k != "value"})
        changed = True
    ctx.session.flush()
    return changed


@checked
def use_supply(ctx, item_id, instance_id, count):
    _, state, history = _prepare(ctx)
    value = history["supplies"].get(instance_id)
    if value is None or value[0].item_id != item_id:
        raise DomainError("UNKNOWN_PERIODIC_SUPPLY", "此账号不拥有匹配的任务药品实例", 404)
    source, rule, lot, claim = value
    if source.expired_at is not None or ctx.now >= rule["expires_at"]:
        raise DomainError("PERIODIC_SUPPLY_EXPIRED", "任务理智药已过期", 409)
    if ctx.now < source.granted_at:
        raise DomainError("PERIODIC_SUPPLY_BEFORE_RECEIPT", "当前时间早于任务药品领取时间", 409)
    if type(count) is not int or not 1 <= count <= lot.count:
        raise DomainError("INSUFFICIENT_ITEM", "任务理智药数量不足")
    sanity, amount = ctx.sanity(), rule["ap"] * count
    before = sanity.current
    if before + amount > LIMIT:
        raise DomainError("SANITY_LIMIT", "恢复后的理智超出范围")
    source.spent += count
    lot.count -= count
    sanity.current += amount
    sanity.last_recovery_at = max(sanity.last_recovery_at, ctx.now)
    state.last_at = ctx.now
    _audit(ctx, USED, {k: v for k, v in _supply_payload(source, count, claim.definition_hash,
        ap=amount, before_ap=before, after_ap=sanity.current, recovery_anchor=sanity.last_recovery_at).items() if k != "value"})
    return {"items": []}


def preflight(data, path):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not TABLES & tables:
            from terralocal.server.persistence.migrations import revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            if version and revision_at_least(version[0], "0063_periodic_rewards"):
                raise ValueError("任务领奖版本缺少来源表")
            return
        if not TABLES <= tables:
            raise ValueError("任务领奖来源表不完整")

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.name not in values:
                    continue
                if column.type.__class__.__name__ == "JSON" and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
                elif column.type.__class__.__name__ == "Boolean":
                    if values[column.name] not in (0, 1):
                        raise ValueError("任务来源布尔字段无效")
                    values[column.name] = bool(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            columns = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(columns) != len(args):
                raise ValueError("任务来源主键不匹配")
            sql = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in columns)
            row = db.execute(sql, args).fetchone()
            return convert(model, row) if row is not None else None

        owners = {r["id"]: r["uid"] for r in db.execute("SELECT id,uid FROM accounts")}
        account_ids = {r[0] for table in TABLES for r in db.execute('SELECT DISTINCT account_id FROM "' + table + '"')}
        account_ids.update(r[0] for r in db.execute("SELECT DISTINCT account_id FROM domain_events WHERE event_type IN (?,?,?,?,?)",
            (POINT, REWARD, GRANTED, USED, EXPIRED)))
        for ident in account_ids:
            if ident not in owners:
                raise ValueError("任务领奖缺少账号身份")

            def rows(model):
                return [convert(model, r) for r in db.execute('SELECT * FROM "' + model.__tablename__ + '" WHERE account_id=?', (ident,))]

            try:
                _ledger(data, ident, owners[ident], get, rows)
            except (KeyError, TypeError, AttributeError, OverflowError, StopIteration) as error:
                raise ValueError("任务领奖只读来源核对失败") from error
