"""Once-only permanent mission credit bound to actual synthesis receipts.

Internal DomainEvent records preserve an explicit legacy baseline and every
later synthesis. Observation never adopts a baseline or replays old crafts.
"""

import copy
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.workshop_missions import POLICY
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

BASELINE = "BuildingWorkshopMissionBaseline"
COUNTED = "BuildingWorkshopMissionProgressed"
EVENTS = {BASELINE, COUNTED}
SCHEMA = "permanent-workshop-mission-ledger-v1"
FLAG = "workshop_mission_source_v1"
LIMIT = 2_000_000_000


def bad():
    return DomainError("BUILDING_WORKSHOP_MISSION_SOURCE_INVALID", "加工任务缺少匹配的实际来源或进度保存", 503)


def configured(data):
    return getattr(data, "workshop_mission_catalog", None) if data else None


def _integer(value):
    if type(value) is not int or not 0 <= value <= LIMIT:
        raise bad()
    return value


def _payload(value):
    return {"value": 1, "schema": SCHEMA, "definition": value, "definition_hash": fingerprint(value)}


def _unwrap(event, account, uid, source):
    value = event.payload.get("definition") if type(event.payload) is dict else None
    if (type(value) is not dict or not same_json_value(event.payload, _payload(value))
            or event.account_id != account or value.get("uid") != uid or value.get("account_id") != account
            or type(value.get("account_id")) is not int or type(value.get("at")) is not int
            or value.get("policy") != POLICY or value.get("data_hash") != source.data_hash
            or value.get("catalog_hash") != source.hash or value.get("at") != event.occurred_at
            or type(event.occurred_at) is not int or event.occurred_at < 0):
        raise bad()
    return value


def _progress(source, rows):
    selected = {row.mission_id: row for row in rows if row.period == "permanent" and row.mission_id in source.rules}
    return {ident: _integer(selected[ident].progress) if ident in selected else 0 for ident in sorted(source.rules)}, sorted(selected)


def _facts(data, craft, event):
    from terralocal.server.domain import building_workshop as workshop

    if (event is None or event.event_type != workshop.EVENT or event.account_id != craft.account_id
            or event.occurred_at != craft.processed_at or not same_json_value(event.payload, workshop.payload(craft))
            or craft.data_hash != data.manifest["hash"]):
        raise bad()
    recipe = data.building_workshop_catalog.recipe(craft.formula_id)
    response = craft.definition["response"]
    primary = {"id": recipe.output.item_id, "type": recipe.output.item_type, "count": recipe.output.count * craft.times}
    extra = response["additional"]
    if (not same_json_value(response["results"], primary) or type(extra) is not list or len(extra) > craft.times
            or _integer(primary["count"]) < 1):
        raise bad()
    return {"primary": primary, "additional": copy.deepcopy(extra), "byproduct_occurrences": len(extra),
        "craft_definition_hash": fingerprint(craft.definition)}


def _increments(source, facts, eligible):
    result = {}
    for ident in eligible:
        rule = source.rules[ident]
        amount = facts["byproduct_occurrences"] if rule["template"] == "WorkshopExBonus" else (
            facts["primary"]["count"] if rule["item_id"] == facts["primary"]["id"] else 0)
        if amount:
            result[ident] = _integer(amount)
    return result


def validate(data, account, uid, crafts, events, progress_rows, craft_events, *, binding=None, pending=None):
    """Validate the complete local source ledger, without creating any credit."""
    source = configured(data)
    if not events:
        if binding is not None:
            raise bad()
        return None
    try:
        if source is None or not source.rules:
            raise bad()
        bases = [event for event in events if event.event_type == BASELINE]
        counts = [event for event in events if event.event_type == COUNTED]
        if len(bases) != 1 or len(bases) + len(counts) != len(events):
            raise bad()
        if not same_json_value(binding, {"baseline_event_id": bases[0].id, "policy": POLICY,
                "data_hash": source.data_hash, "catalog_hash": source.hash}):
            raise bad()
        base = _unwrap(bases[0], account, uid, source)
        if set(base) != {"policy", "uid", "account_id", "data_hash", "catalog_hash", "at", "cut", "craft_id", "progress", "assigned"}:
            raise bad()
        crafts = sorted(crafts, key=lambda row: row.sequence)
        cut = _integer(base["cut"])
        if cut > len(crafts) or base["craft_id"] != (crafts[cut - 1].id if cut else None):
            raise bad()
        if (type(base["progress"]) is not dict or set(base["progress"]) != set(source.rules)
                or type(base["assigned"]) is not list or base["assigned"] != sorted(set(base["assigned"]))
                or not set(base["assigned"]) <= set(source.rules)):
            raise bad()
        state = {ident: _integer(value) for ident, value in base["progress"].items()}
        assigned = set(base["assigned"])
        if any(value and ident not in assigned for ident, value in state.items()):
            raise bad()
        future = []
        for sequence, craft in enumerate(crafts, 1):
            if craft.sequence != sequence or craft.account_id != account or craft.uid != uid:
                raise bad()
            event = craft_events.get(craft.event_id)
            if event is None:
                raise bad()
            if sequence > cut and event.event_type == "BuildingWorkshopSynthesized":
                if craft.processed_at < base["at"]:
                    raise bad()
                future.append(craft)
        mapped = {}
        for event in counts:
            value = _unwrap(event, account, uid, source)
            if set(value) != {"policy", "uid", "account_id", "data_hash", "catalog_hash", "at", "craft_id", "source_event_id",
                    "sequence", "facts", "eligible", "amounts", "before", "after", "assigned"}:
                raise bad()
            if value["craft_id"] in mapped:
                raise bad()
            mapped[value["craft_id"]] = value
        if pending is not None:
            if not future or future[-1].id != pending or pending in mapped:
                raise bad()
            future = future[:-1]
        if {craft.id for craft in future} != set(mapped):
            raise bad()
        for craft in future:
            value = mapped[craft.id]
            eligible = value["eligible"]
            if (type(value["sequence"]) is not int or value["sequence"] != craft.sequence or value["source_event_id"] != craft.event_id
                    or value["at"] != craft.processed_at or type(eligible) is not list
                    or eligible != sorted(set(eligible)) or not set(eligible) <= set(source.rules)
                    or type(value["assigned"]) is not list or value["assigned"] != sorted(set(value["assigned"]))
                    or not assigned <= set(value["assigned"]) <= set(source.rules)
                    or not set(eligible) <= set(value["assigned"])):
                raise bad()
            facts = _facts(data, craft, craft_events.get(craft.event_id))
            increments = _increments(source, facts, eligible)
            after = {ident: min(LIMIT, amount + increments.get(ident, 0)) for ident, amount in state.items()}
            if (not same_json_value(value["facts"], facts) or not same_json_value(value["amounts"], increments)
                    or not same_json_value(value["before"], state) or not same_json_value(value["after"], after)):
                raise bad()
            state, assigned = after, set(value["assigned"])
        current, current_assigned = _progress(source, progress_rows)
        if not assigned <= set(current_assigned) or not same_json_value(current, state):
            raise bad()
        return {"baseline": bases[0], "progress": state, "assigned": sorted(assigned), "counted": mapped}
    except (DomainError, KeyError, TypeError, AttributeError, ValueError, IndexError, OverflowError) as error:
        raise bad() from error


def _events(ctx):
    return ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type.in_(EVENTS))).all()


def history(ctx, *, pending=None, crafts=None):
    events = _events(ctx)
    binding = ctx.profile.flags.get(FLAG) if type(ctx.profile.flags) is dict else None
    if not events:
        if binding is not None:
            raise bad()
        return None
    if crafts is None:
        from terralocal.server.domain.building_workshop import history as craft_history

        crafts = craft_history(ctx)
    owner = ctx.session.get(m.Account, ctx.account_id)
    return validate(ctx.data, ctx.account_id, owner.uid, crafts, events, ctx.rows(m.MissionProgress),
        {row.event_id: ctx.session.get(m.DomainEvent, row.event_id) for row in crafts}, binding=binding, pending=pending)


def _allocate(ctx):
    from terralocal.server.domain.guide_missions import active
    from terralocal.server.domain.missions import _group, _prerequisites

    source, table = configured(ctx.data), ctx.data.table("mission_table")
    guides, eligible, changed = active(ctx), [], False
    saved = {row.mission_id: row for row in ctx.rows(m.MissionProgress) if row.period == "permanent"}
    for ident in source.rules:
        definition = table["missions"][ident]
        if definition["type"] == "GUIDE" and definition["missionGroup"] not in guides:
            continue
        try:
            _prerequisites(ctx, table, definition, _group(table, definition), permanent=saved)
        except DomainError as error:
            if error.code == "MISSION_LOCKED":
                continue
            raise
        row = saved.get(ident)
        if row is None:
            row = m.MissionProgress(account_id=ctx.account_id, mission_id=ident, period="permanent", progress=0, claimed=False)
            ctx.session.add(row)
            saved[ident] = row
            changed = True
        _integer(row.progress)
        if not row.claimed:
            eligible.append(ident)
    ctx.session.flush()
    return changed, sorted(eligible)


def reconcile(ctx):
    source = configured(ctx.data)
    if source is None or not source.rules:
        return False
    history(ctx)
    return _allocate(ctx)[0]


def record(ctx, craft):
    """Called inside a successful synthesis transaction, after receipt validation."""
    from terralocal.server.domain import building_workshop as workshop

    source = configured(ctx.data)
    if source is None or not source.rules:
        return
    crafts = workshop.history(ctx)
    if (not crafts or crafts[-1].id != craft.id or craft.account_id != ctx.account_id
            or craft.processed_at != ctx.now or not same_json_value(crafts[-1].definition, craft.definition)):
        raise bad()
    facts = _facts(ctx.data, craft, ctx.session.get(m.DomainEvent, craft.event_id))
    events = _events(ctx)
    if any(event.event_type == COUNTED and type(event.payload) is dict
            and type(event.payload.get("definition")) is dict and event.payload["definition"].get("craft_id") == craft.id
            for event in events):
        history(ctx, crafts=crafts)
        return
    if events:
        history(ctx, pending=craft.id, crafts=crafts)
    elif type(ctx.profile.flags) is not dict or FLAG in ctx.profile.flags:
        raise bad()
    _, eligible = _allocate(ctx)
    owner = ctx.session.get(m.Account, ctx.account_id)
    common = {"policy": POLICY, "uid": owner.uid, "account_id": ctx.account_id, "data_hash": source.data_hash,
        "catalog_hash": source.hash, "at": ctx.now}
    before, assigned = _progress(source, ctx.rows(m.MissionProgress))
    if not events:
        base = {**common, "cut": craft.sequence - 1, "craft_id": crafts[-2].id if len(crafts) > 1 else None,
            "progress": before.copy(), "assigned": assigned.copy()}
        baseline_id = str(uuid.uuid4())
        ctx.session.add(m.DomainEvent(id=baseline_id, account_id=ctx.account_id, event_type=BASELINE,
            occurred_at=ctx.now, payload=_payload(base)))
        ctx.profile.flags = {**copy.deepcopy(ctx.profile.flags), FLAG: {"baseline_event_id": baseline_id,
            "policy": POLICY, "data_hash": source.data_hash, "catalog_hash": source.hash}}
    increments = _increments(source, facts, eligible)
    after = {ident: min(LIMIT, amount + increments.get(ident, 0)) for ident, amount in before.items()}
    for ident in increments:
        ctx.session.get(m.MissionProgress, (ctx.account_id, ident, "permanent")).progress = after[ident]
    value = {**common, "craft_id": craft.id, "source_event_id": craft.event_id, "sequence": craft.sequence,
        "facts": facts, "eligible": eligible, "amounts": increments, "before": before, "after": after, "assigned": assigned}
    ctx.session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=ctx.account_id, event_type=COUNTED,
        occurred_at=ctx.now, payload=_payload(value)))
    ctx.session.flush()
    history(ctx, crafts=crafts)


def preflight(data, path):
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if m.DomainEvent.__tablename__ not in tables:
            return
        names = tuple(sorted(EVENTS))
        events = [SimpleNamespace(**dict(row)) for row in db.execute(
            "SELECT * FROM " + m.DomainEvent.__tablename__ + " WHERE event_type IN (?,?)", names)]
        profiles = {row["account_id"]: json.loads(row["flags"]) for row in db.execute(
            "SELECT account_id,flags FROM " + m.PlayerProfile.__tablename__)}
        bindings = {account: flags[FLAG] for account, flags in profiles.items() if type(flags) is dict and FLAG in flags}
        if not events and not bindings:
            return
        try:
            for event in events:
                event.payload = json.loads(event.payload)
            if configured(data) is None:
                raise bad()
            crafts = [SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM " + m.BuildingWorkshopCraft.__tablename__)]
            for craft in crafts:
                craft.definition = json.loads(craft.definition)
            rows = [SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM " + m.MissionProgress.__tablename__)]
            for account in {event.account_id for event in events} | set(bindings):
                owner = db.execute("SELECT id,uid FROM " + m.Account.__tablename__ + " WHERE id=?", (account,)).fetchone()
                if owner is None:
                    raise bad()
                selected = [row for row in crafts if row.account_id == account]
                craft_events = {}
                for craft in selected:
                    raw = db.execute("SELECT * FROM " + m.DomainEvent.__tablename__ + " WHERE id=?", (craft.event_id,)).fetchone()
                    if raw is None:
                        raise bad()
                    event = SimpleNamespace(**dict(raw))
                    event.payload = json.loads(event.payload)
                    craft_events[event.id] = event
                validate(data, account, owner["uid"], selected, [event for event in events if event.account_id == account],
                    [row for row in rows if row.account_id == account], craft_events, binding=bindings.get(account))
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as error:
            raise ValueError("加工任务来源或进度不匹配；启动未修改保存") from error
