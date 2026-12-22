"""Transactional room versions and standard unstaffed drones.

Baseline preparation is explicit local provenance, not an inferred official new
account. Clearing/connectivity and native room-node projections remain separate.
Only the matched zero-duration construction phases are enabled here.
"""
import copy
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_diy as diy
from terralocal.server.domain import building_initial_furniture as initial_furniture
from terralocal.server.domain import building_manufacture_labor as manufacture_labor
from terralocal.server.domain.building_clearing import CLEARED
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

PREPARED = "BuildingBaselinePrepared"
STARTED = "BuildingRoomConstructionStarted"
COMPLETED = "BuildingRoomConstructionCompleted"
EVENTS = {PREPARED, STARTED, COMPLETED, CLEARED} | initial_furniture.EVENTS | diy.EVENTS | manufacture_labor.EVENTS
MAX_TIME = 253_402_300_799


def _bad():
    return DomainError("BUILDING_STATE", "基建版本、来源或无人机账本不匹配，请保留原保存", 503)


def _int(value, minimum=0, maximum=MAX_TIME):
    if type(value) is not int or not minimum <= value <= maximum:
        raise _bad()
    return value


def _uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise _bad()
    return value


def _source(data):
    result = getattr(data, "construction_catalog", None)
    if result is None:
        raise DomainError("BUILDING_UNAVAILABLE", "当前数据没有匹配的建造目录", 501)
    return result


def _advance(value, progress, seconds, capacity, interval):
    # Whole drones overflow at capacity; fractional recovery is not reset there.
    units, remainder = divmod(progress + seconds, interval)
    return min(capacity, value + units), remainder


def _placements(current):
    return {slot: {"room_id": version.room_id, "level": version.level} for slot, version in current.items()}


def _floor(source, slot_id, current):
    floor = source.storey(slot_id)
    control = current.get(source.control_slot_id)
    if (control is None or control.room_id != "CONTROL"
            or floor is not None and control.level < floor["unlockControlLevel"]):
        raise DomainError("BUILDING_FLOOR_LOCKED", "控制中枢未达到此楼层的开放条件", 409)


def _payload(version):
    return {"version_id": version.id, "slot_id": version.slot_id, "room_id": version.room_id,
        "level": version.level, "previous_id": version.previous_id, "sequence": version.sequence,
        "definition_hash": version.definition_hash}


def _event(get, ident, name, account, at, payload):
    row = get(m.DomainEvent, ident)
    if (row is None or row.account_id != account or row.event_type != name
            or type(row.occurred_at) is not int or row.occurred_at != at
            or not same_json_value(row.payload, {"value": 1, **payload})):
        raise _bad()


def _emit(ctx, name, **payload):
    ctx.emit(name, **payload)
    ctx.session.flush()
    key = "version_id" if "version_id" in payload else "definition_hash"
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == name, m.DomainEvent.payload[key].as_string() == payload[key])).all()
    if len(events) != 1:
        raise _bad()
    return events[0].id


def _definition(source, slot_id, room_id, level, current, previous, *, automatic=False):
    number = (previous.definition["instance_number"] if previous else
              1 + sum(row.room_id == room_id for row in current.values()))
    definition = source.room(slot_id, room_id, level, instance_number=number)
    if room_id in {"CORRIDOR", "ELEVATOR"}:
        if not automatic:
            raise DomainError("BUILDING_AUTOMATIC_ROOM_UNVERIFIED", "交通房间只能由匹配的清理交易创建", 501)
        if (previous is not None or level != 1 or definition["items"] or definition["labor"]
                or definition["duration"] or definition["electricity"] or definition["max_stationed"]):
            raise _bad()
        _floor(source, slot_id, current)
        return definition
    if automatic:
        raise _bad()
    if definition["duration"] != 0:
        raise DomainError("BUILDING_DURATION_UNVERIFIED", "当前只启用已匹配的即时建造阶段", 501)
    _floor(source, slot_id, current)
    if not source.requirement_met(slot_id, room_id, level, _placements(current), instance_number=number):
        raise DomainError("BUILDING_PREREQUISITE_REQUIRED", "未达到该阶段及实例的房间前置条件", 409)
    if definition["requirement"]["type"] == "FUNCTIONAL":
        # Bind the exact aggregate rule to this new version. Old prepared and
        # concrete-prerequisite definitions retain their original shape.
        definition["functional_rule"] = source.functional_rule()
    replacement = {**_placements(current), slot_id: {"room_id": room_id, "level": level}}
    if source.power(replacement)["available"] < 0:
        raise DomainError("BUILDING_POWER_REQUIRED", "可用电力不足以建造或升级此房间", 409)
    return definition


def _validated(data, state, slots, versions, get, legacy_conflict, clearings=(), furniture_events=(), diy_versions=(),
               labor_events=(), morale_versions=(), staff_versions=(), *, proof=None):
    from terralocal.server.domain import building_power_ledger as power_ledger

    if state is None:
        if (slots or versions or clearings or furniture_events or diy_versions or labor_events
                or any(manufacture_labor.is_acceleration(row) or power_ledger.powered(row) for row in morale_versions)):
            raise _bad()
        return {}, set()
    source = _source(data)
    owner = get(m.Account, state.account_id)
    if (owner is None or owner.uid != state.uid or state.data_hash != source.data_hash
            or state.catalog_hash != source.hash or legacy_conflict):
        raise _bad()
    baseline = state.definition
    keys = {"schema", "uid", "data_hash", "catalog_hash", "prepared_at", "reason", "cleaned_slots",
            "rooms", "labor_value", "labor_progress"}
    if (type(baseline) is not dict or set(baseline) != keys or baseline["schema"] != "local-building-baseline-v1"
            or baseline["uid"] != state.uid or baseline["data_hash"] != state.data_hash
            or baseline["catalog_hash"] != state.catalog_hash or type(baseline["reason"]) is not str
            or not baseline["reason"].strip() or len(baseline["reason"]) > 500
            or fingerprint(baseline) != state.definition_hash):
        raise _bad()
    _int(state.created_at)
    _int(state.last_observed_at, state.created_at)
    if type(baseline["prepared_at"]) is not int or baseline["prepared_at"] != state.created_at:
        raise _bad()
    cleared = baseline["cleaned_slots"]
    if type(cleared) is not list or cleared != sorted(set(cleared)):
        raise _bad()
    cleared = list(cleared)
    cleaned_times = dict.fromkeys(cleared, state.created_at)
    capacity = source.capacity(cleared)
    value = _int(baseline["labor_value"], 0, capacity)
    progress = _int(baseline["labor_progress"], 0, source.labor_recover_time - 1)
    _event(get, state.preparation_event_id, PREPARED, state.account_id, state.created_at,
        {"definition_hash": state.definition_hash, "reason": baseline["reason"]})
    references = {state.preparation_event_id}
    seeds = baseline["rooms"]
    if (type(seeds) is not list or any(type(row) is not dict or set(row) != {"slot_id", "room_id", "level", "version_id"}
                                    for row in seeds)
            or [row["slot_id"] for row in seeds] != sorted({row["slot_id"] for row in seeds})):
        raise _bad()
    expected_seeds = {row["version_id"]: row for row in seeds}
    if len(expected_seeds) != len(seeds):
        raise _bad()
    ordered = sorted(versions, key=lambda row: _int(row.sequence, 1))
    if [row.sequence for row in ordered] != list(range(1, len(ordered) + 1)):
        raise _bad()
    furniture_markers, furniture_refs = initial_furniture.validate(data, state, versions, furniture_events)
    _, diy_refs = diy.validate(data, state, versions, diy_versions, get)
    clean_order = sorted(clearings, key=lambda row: _int(row.sequence, 1))
    if [row.sequence for row in clean_order] != list(range(1, len(clean_order) + 1)):
        raise _bad()
    cuts = [_int(row.after_version_sequence, len(seeds), len(ordered)) for row in clean_order]
    if cuts != sorted(cuts):
        raise _bad()
    operations = [(row.sequence - 1, 1, 0, row) for row in ordered]
    operations.extend((row.after_version_sequence, 0, row.sequence, row) for row in clean_order)
    charging = (power_ledger.Flow(data, state, ordered, staff_versions, diy_versions, morale_versions, get)
        if any(power_ledger.powered(row) for row in morale_versions) else None)
    labor_replay = manufacture_labor.Replay(data, state, ordered, clean_order, labor_events, morale_versions, charging=charging)
    current, at, seed_count, version_count, pending = {}, state.created_at, 0, 0, None
    clearing_count = 0

    def advance(value, progress, start, end, capacity, room_cut, clearing_cut):
        return (charging.advance(value, progress, start, end, capacity, room_cut, clearing_cut, labor_replay.position)
            if charging is not None else _advance(value, progress, end - start, capacity, source.labor_recover_time))

    for _, kind, _, item in sorted(operations, key=lambda operation: operation[:3]):
        next_at = item.cleared_at if kind == 0 else item.started_at
        value, progress, at = labor_replay.before(value, progress, at, capacity, version_count, clearing_count,
            next_at, current, source.labor_recover_time)
        if kind == 0:
            from terralocal.server.domain import building_clearing

            row = item
            _uuid(row.id)
            if (pending is not None or seed_count != len(seeds) or row.after_version_sequence != version_count
                    or row.account_id != state.account_id or row.uid != state.uid or row.data_hash != state.data_hash):
                raise _bad()
            _int(row.cleared_at, at, state.last_observed_at)
            quote = building_clearing.definition(data, row.slot_id, cleared, current, sequence=row.sequence,
                after_version_sequence=row.after_version_sequence, automatic_version_id=row.automatic_version_id)
            if not same_json_value(row.definition, quote) or row.definition_hash != fingerprint(quote):
                raise _bad()
            _event(get, row.event_id, CLEARED, state.account_id, row.cleared_at, building_clearing._payload(row))
            value, progress = advance(value, progress, at, row.cleared_at, capacity, version_count, clearing_count)
            if value < quote["price"]["labor"]:
                raise _bad()
            value = value - quote["price"]["labor"] + quote["labor_grant"]
            capacity = quote["capacity_after"]
            cleared.append(row.slot_id)
            cleaned_times[row.slot_id] = row.cleared_at
            references.add(row.event_id)
            at, pending = row.cleared_at, row if row.automatic_version_id is not None else None
            clearing_count += 1
            if charging is not None:
                charging.checkpoint(value, progress, at, capacity, version_count, clearing_count, labor_replay.position)
            continue
        version = item
        version_count += 1
        _uuid(version.id)
        if (version.account_id != state.account_id or version.uid != state.uid or version.data_hash != state.data_hash
                or version.slot_id not in cleared or version.state != "COMPLETED"
                or type(version.due_at) is not int or type(version.completed_at) is not int
                or _int(version.started_at, at, state.last_observed_at) != version.due_at
                or version.completed_at != version.started_at):
            raise _bad()
        previous = current.get(version.slot_id)
        if version.origin == "PREPARED":
            if version.sequence > len(seeds) or previous is not None or version.previous_id is not None:
                raise _bad()
            row = expected_seeds.get(version.id)
            if row is None or not same_json_value(row, {"version_id": version.id, "slot_id": version.slot_id,
                    "room_id": version.room_id, "level": version.level}):
                raise _bad()
            number = 1 + sum(room.room_id == version.room_id for room in current.values())
            definition = source.room(version.slot_id, version.room_id, version.level, instance_number=number)
            if (version.started_at != state.created_at or version.start_event_id != state.preparation_event_id
                    or version.completion_event_id != state.preparation_event_id):
                raise _bad()
            seed_count += 1
        else:
            if seed_count != len(seeds):
                raise _bad()
            automatic = pending is not None
            if automatic and (version.id != pending.automatic_version_id or version.slot_id != pending.slot_id
                    or version.sequence != pending.after_version_sequence + 1 or version.started_at != pending.cleared_at):
                raise _bad()
            if version.origin == "BUILD":
                if previous is not None or version.previous_id is not None or type(version.level) is not int or version.level != 1:
                    raise _bad()
            elif version.origin == "UPGRADE":
                if (previous is None or version.previous_id != previous.id or previous.room_id != version.room_id
                        or type(version.level) is not int or version.level != previous.level + 1):
                    raise _bad()
            else:
                raise _bad()
            definition = _definition(source, version.slot_id, version.room_id, version.level, current, previous,
                                     automatic=automatic)
            if version.id in furniture_markers:
                definition[initial_furniture.MARKER] = furniture_markers[version.id]
            if 'default_diy_rule' in version.definition:
                definition['default_diy_rule'] = diy._source(data).default_marker()
            value, progress = advance(value, progress, at, version.started_at, capacity, version_count - 1, clearing_count)
            if value < definition["labor"]:
                raise _bad()
            value -= definition["labor"]
            _event(get, version.start_event_id, STARTED, state.account_id, version.started_at, _payload(version))
            _event(get, version.completion_event_id, COMPLETED, state.account_id, version.completed_at, _payload(version))
            if version.start_event_id == version.completion_event_id:
                raise _bad()
            references.update((version.start_event_id, version.completion_event_id))
        if not same_json_value(version.definition, definition) or version.definition_hash != fingerprint(definition):
            raise _bad()
        current[version.slot_id], at = version, version.started_at
        if charging is not None:
            charging.checkpoint(value, progress, at, capacity, version_count, clearing_count, labor_replay.position)
        pending = None
        if seed_count == len(seeds):
            if source.power(_placements(current))["available"] < 0:
                raise _bad()
            for ident in current:
                _floor(source, ident, current)
    if pending is not None or seed_count != len(seeds) or source.control_slot_id not in current:
        raise _bad()
    value, progress, at = labor_replay.before(value, progress, at, capacity, version_count, clearing_count,
        state.last_observed_at, current, source.labor_recover_time)
    labor_replay.finish()
    references.update(furniture_refs)
    references.update(diy_refs)
    references.update(labor_replay.references)
    if len(references) != (1 + 2 * (len(versions) - seed_count) + len(clearings) + len(furniture_refs)
                           + len(diy_refs) + len(labor_events)):
        raise _bad()
    if (len(slots) != len(cleared) or {row.slot_id for row in slots} != set(cleared)
            or any(row.account_id != state.account_id or type(row.cleaned_at) is not int
                   or row.cleaned_at != cleaned_times[row.slot_id] for row in slots)):
        raise _bad()
    for slot in slots:
        expected = current.get(slot.slot_id)
        if slot.current_version != (expected.id if expected else None):
            raise _bad()
    training = get(m.NativeTrainingRoom, state.account_id)
    if training is not None:
        version = current.get(training.slot_id)
        training_source = getattr(data, "training_catalog", None)
        if (version is None or version.room_id != "TRAINING" or training_source is None
                or training.uid != state.uid or training.data_hash != state.data_hash
                or type(training.level) is not int or training.level != version.level):
            raise _bad()
        expected_training = {**training_source.room(version.slot_id, version.level), "building_version_id": version.id}
        if (not same_json_value(training.definition, expected_training)
                or training.definition_hash != fingerprint(expected_training)):
            raise _bad()
    value, progress = advance(value, progress, at, state.last_observed_at, capacity, version_count, clearing_count)
    if charging is not None:
        charging.finish(value, progress, capacity, version_count, clearing_count, labor_replay.position)
        progress = progress.numerator // progress.denominator
    if _int(state.labor_value, 0, capacity) != value or _int(state.labor_progress, 0, source.labor_recover_time - 1) != progress:
        raise _bad()
    if proof is not None and charging is not None:
        from terralocal.server.domain.validation_memo import snapshot

        proof.update(morale_records=copy.deepcopy(snapshot(morale_versions)), root_frame=copy.deepcopy(charging.root_frame),
            morale_references=set(charging.morale_references), cursor_frame=copy.deepcopy(charging.cursor_frame),
            cursor=copy.deepcopy(snapshot(charging.cursor_row)), version=copy.deepcopy(snapshot(charging.ordered[-1])),
            native=copy.deepcopy(snapshot(state)))
    return current, references


def _conflict(ctx, *, include_training=True):
    return bool(ctx.session.get(m.Building, ctx.account_id) or ctx.rows(m.BuildingRoom)
        or ctx.rows(m.BuildingOperatorAssignment) or include_training and (
            ctx.session.get(m.NativeTrainingRoom, ctx.account_id) or ctx.rows(m.TrainingJob)))


def history(ctx):
    from terralocal.server.domain import validation_memo as memo

    state = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    slots, versions = ctx.rows(m.NativeBuildingSlot), ctx.rows(m.BuildingRoomVersion)
    clearings = ctx.rows(m.BuildingSlotClearing)
    furniture_events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type.in_(initial_furniture.EVENTS))).all()
    diy_versions = ctx.rows(m.BuildingDiyVersion)
    labor_events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type.in_(manufacture_labor.EVENTS))).all()
    morale_versions, staff_versions = ctx.rows(m.BuildingMoraleVersion), ctx.rows(m.BuildingStaffVersion)
    conflict = _conflict(ctx, include_training=False) if state else False
    actual = set(ctx.session.scalars(select(m.DomainEvent.id).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type.in_(EVENTS))))
    inputs = {'state': state, 'slots': slots, 'rooms': versions, 'clearings': clearings,
        'furniture': furniture_events, 'diy': diy_versions, 'labor': labor_events, 'morale': morale_versions,
        'staff': staff_versions, 'conflict': conflict, 'actual_events': sorted(actual)}

    def check(get):
        proof = {}
        try:
            current, expected = _validated(ctx.data, state, slots, versions, get, conflict,
                clearings, furniture_events, diy_versions, labor_events, morale_versions, staff_versions, proof=proof)
            if actual != expected:
                raise _bad()
        except (DomainError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise _bad() from error
        return state, slots, versions, current, proof

    checked = memo.evaluate(ctx, 'construction', inputs, check)
    return checked[0], list(checked[1]), list(checked[2]), dict(checked[3])


def prepare(ctx, cleared_slots, placements, *, labor_value, reason, labor_progress=0, actor="local-gm"):
    """Explicit empty-worker baseline; never infer a retail account's initial base."""
    source = _source(ctx.data)
    state, slots, versions, _ = history(ctx)
    if state or slots or versions or _conflict(ctx):
        raise DomainError("BUILDING_PREPARATION_CONFLICT", "已有基建或专精保存不能被准备入口覆盖", 409)
    if type(reason) is not str or not reason.strip() or len(reason) > 500:
        raise DomainError("BUILDING_PREPARATION_REASON", "准备基建必须记录具体本地依据")
    _int(ctx.now)
    if type(cleared_slots) is not list:
        raise DomainError("BUILDING_SLOTS_INVALID", "准备基建必须明确已清理舱位")
    capacity = source.capacity(cleared_slots)
    _int(labor_value, 0, capacity)
    _int(labor_progress, 0, source.labor_recover_time - 1)
    if source.power(placements)["available"] < 0 or not placements:
        raise DomainError("BUILDING_PREPARATION_POWER", "准备基建必须具有足够电力及控制中枢", 409)
    cleaned, current, seeds, instances = sorted(cleared_slots), {}, [], {}
    for ident, row in sorted(placements.items()):
        if ident not in cleaned:
            raise DomainError("BUILDING_SLOT_UNCLEAN", "不能在未清理舱位准备房间", 409)
        kind = row["room_id"]
        instances[kind] = instances.get(kind, 0) + 1
        definition = source.room(ident, kind, row["level"], instance_number=instances[kind])
        version = m.BuildingRoomVersion(id=str(uuid.uuid4()), account_id=ctx.account_id,
            uid=ctx.session.get(m.Account, ctx.account_id).uid, data_hash=source.data_hash, sequence=len(seeds) + 1,
            slot_id=ident, room_id=kind, level=row["level"], previous_id=None, origin="PREPARED",
            started_at=ctx.now, due_at=ctx.now, completed_at=ctx.now, state="COMPLETED",
            start_event_id="", completion_event_id=None, definition=definition, definition_hash=fingerprint(definition))
        current[ident] = version
        seeds.append({"version_id": version.id, "slot_id": ident, "room_id": kind, "level": version.level})
    for ident in current:
        _floor(source, ident, current)
    baseline = {"schema": "local-building-baseline-v1", "uid": ctx.session.get(m.Account, ctx.account_id).uid,
        "data_hash": source.data_hash, "catalog_hash": source.hash, "prepared_at": ctx.now, "reason": reason,
        "cleaned_slots": cleaned, "rooms": seeds, "labor_value": labor_value, "labor_progress": labor_progress}
    digest = fingerprint(baseline)
    event = _emit(ctx, PREPARED, definition_hash=digest, reason=reason)
    for version in current.values():
        version.start_event_id = version.completion_event_id = event
        ctx.session.add(version)
    ctx.session.flush()
    ctx.session.add(m.NativeBuildingAccount(account_id=ctx.account_id, uid=baseline["uid"], data_hash=source.data_hash,
        catalog_hash=source.hash, created_at=ctx.now, last_observed_at=ctx.now, labor_value=labor_value,
        labor_progress=labor_progress, preparation_event_id=event, definition=baseline, definition_hash=digest))
    for ident in cleaned:
        ctx.session.add(m.NativeBuildingSlot(account_id=ctx.account_id, slot_id=ident, cleaned_at=ctx.now,
            current_version=current[ident].id if ident in current else None))
    ctx.session.add(m.AuditLog(actor=actor, account_id=ctx.account_id, action="building-baseline-prepare",
        detail={"reason": reason, "definition_hash": digest}, created_at=ctx.now))
    ctx.session.flush()
    history(ctx)
    return {"prepared": True, "definition_hash": digest}


def _account(ctx):
    source = _source(ctx.data)
    state, slots, versions, current = history(ctx)
    if state is None:
        raise DomainError("BUILDING_BASELINE_REQUIRED", "自然初始化尚未核实，需要明确绑定的基建来源", 501)
    _int(ctx.now)
    if ctx.now < state.last_observed_at:
        raise DomainError("BUILDING_CLOCK_REWOUND", "基建记录已观察到更晚时间，回调期间不能建造", 409)
    return source, state, slots, versions, current


def reconcile(ctx):
    state, slots, _, _ = history(ctx)
    if state is None or ctx.now <= state.last_observed_at:
        return False
    source = _source(ctx.data)
    _int(ctx.now)
    from terralocal.server.domain import building_power_ledger as power_ledger

    if power_ledger.current(ctx) is not None:
        from terralocal.server.domain import building_morale as morale
        from terralocal.server.domain.building_morale_cursor import observe

        last, root = morale.history(ctx)
        return observe(ctx, last, root)
    state.labor_value, state.labor_progress = _advance(state.labor_value, state.labor_progress,
        ctx.now - state.last_observed_at, source.capacity([slot.slot_id for slot in slots]), source.labor_recover_time)
    state.last_observed_at = ctx.now
    ctx.session.flush()
    return True


def construct(ctx, slot_id, room_id, *, target_level=None):
    source, state, slots, versions, current = _account(ctx)
    slot = next((row for row in slots if row.slot_id == slot_id), None)
    if slot is None:
        raise DomainError("BUILDING_SLOT_UNCLEAN", "舱位尚未清理，不能建造", 409)
    previous = current.get(slot_id)
    if target_level is None:
        if previous is not None:
            raise DomainError("BUILDING_SLOT_OCCUPIED", "舱位已有房间，不能重复建造", 409)
        level, origin = 1, "BUILD"
    else:
        if (previous is None or type(target_level) is not int or target_level != previous.level + 1
                or previous.room_id != room_id):
            raise DomainError("BUILDING_UPGRADE_INVALID", "升级必须是当前房间的下一等级", 409)
        level, origin = target_level, "UPGRADE"
    if previous is not None and room_id == "TRAINING":
        from terralocal.server.domain import building_training

        training, jobs, _ = building_training.history(ctx)
        if training is not None:
            building_training._clock(ctx, training)
            if training.trainee_id is not None or any(job.state == "RUNNING" for job in jobs):
                raise DomainError("TRAINING_UPGRADE_BUSY", "训练室需完成训练并移出学员后再升级", 409)
    from terralocal.server.domain import building_staffing

    building_staffing.construction_guard(ctx, slot_id, room_id, level, base=(state, versions, current))
    definition = _definition(source, slot_id, room_id, level, current, previous)
    from terralocal.server.domain import building_power_ledger as power_ledger

    power_change = power_ledger.prepare_change(ctx)
    capacity = source.capacity([row.slot_id for row in slots])
    value, progress = _advance(state.labor_value, state.labor_progress, ctx.now - state.last_observed_at,
                              capacity, source.labor_recover_time)
    if value < definition["labor"]:
        raise DomainError("BUILDING_LABOR_REQUIRED", "可用无人机不足", 409)
    furniture_marker = (initial_furniture.begin(ctx, state, versions, slot_id)
                        if room_id == "DORMITORY" and origin == "BUILD" else None)
    if furniture_marker is not None:
        definition[initial_furniture.MARKER] = furniture_marker
        if furniture_marker['eligible'] and getattr(ctx.data, 'building_diy_catalog', None) is not None:
            definition['default_diy_rule'] = ctx.data.building_diy_catalog.default_marker()
    ctx.consume(definition["items"])
    version = m.BuildingRoomVersion(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=state.uid,
        data_hash=state.data_hash, sequence=len(versions) + 1, slot_id=slot_id, room_id=room_id, level=level,
        previous_id=previous.id if previous else None, origin=origin, started_at=ctx.now, due_at=ctx.now,
        completed_at=ctx.now, state="COMPLETED", definition=definition, definition_hash=fingerprint(definition))
    version.start_event_id = _emit(ctx, STARTED, **_payload(version))
    version.completion_event_id = _emit(ctx, COMPLETED, **_payload(version))
    ctx.session.add(version)
    ctx.session.flush()
    slot.current_version = version.id
    state.labor_value, state.labor_progress, state.last_observed_at = value - definition["labor"], progress, ctx.now
    ctx.session.flush()
    if furniture_marker is not None:
        initial_furniture.finish(ctx, version, furniture_marker)
    if 'default_diy_rule' in definition:
        diy.install_default(ctx, state, [*versions, version], version)
    if room_id == "TRAINING":
        from terralocal.server.domain.building_training import link_constructed

        link_constructed(ctx, version)
    power_ledger.finish_change(ctx, power_change, 'ROOM', version.id)
    history(ctx)
    return {"room_slot_id": slot_id, "room_version_id": version.id, "level": level}


def upgrade(ctx, slot_id, target_level):
    _, _, _, _, current = _account(ctx)
    previous = current.get(slot_id)
    if previous is None:
        raise DomainError("BUILDING_UPGRADE_INVALID", "舱位没有可升级的房间", 409)
    return construct(ctx, slot_id, previous.room_id, target_level=target_level)


def complete(ctx, slot_id, target_level):
    _, _, _, _, current = _account(ctx)
    version = current.get(slot_id)
    if version is None or type(target_level) is not int or version.level != target_level:
        raise DomainError("BUILDING_COMPLETE_INVALID", "完成确认与当前已完成的房间阶段不匹配", 409)
    return {"room_slot_id": slot_id, "room_version_id": version.id, "level": version.level}


def inspect(ctx):
    from terralocal.server.domain import building_morale, building_staffing
    from terralocal.server.domain.building_power_ledger import current as power_current

    state, slots, versions, current = history(ctx)
    source = getattr(ctx.data, "construction_catalog", None)
    if state is None:
        return {"available": source is not None, "prepared": False, "nativeInitializationVerified": False}
    value, progress = _advance(state.labor_value, state.labor_progress, max(0, ctx.now - state.last_observed_at),
        source.capacity([slot.slot_id for slot in slots]), source.labor_recover_time)
    charging = power_current(ctx)
    exact = None
    if charging is not None:
        value = charging.battery.value
        phase = charging.battery.progress
        progress = phase.numerator // phase.denominator
        exact = {'numerator': phase.numerator, 'denominator': phase.denominator}
    return {"available": True, "prepared": True, "nativeInitializationVerified": False,
        "reason": state.definition["reason"], "preparedAt": state.created_at, "observedAt": state.last_observed_at,
        "labor": {"stored": state.labor_value, "projected": value, "progressSeconds": progress,
                  **({'progressExact': exact} if exact is not None else {}),
                  "capacity": source.capacity([slot.slot_id for slot in slots])},
        "power": source.power(_placements(current)), "clearedSlots": sorted(slot.slot_id for slot in slots),
        "diy": diy.inspect(ctx, current),
        "staff": building_staffing.inspect(ctx, base=(state, versions, current)),
        "morale": building_morale.inspect(ctx),
        "rooms": {slot: {"roomId": room.room_id, "level": room.level, "versionId": room.id} for slot, room in current.items()},
        "clearings": [{"id": row.id, "slotId": row.slot_id, "sequence": row.sequence,
            "clearedAt": row.cleared_at, "afterVersionSequence": row.after_version_sequence,
            "automaticVersionId": row.automatic_version_id, "laborGrant": row.definition["labor_grant"],
            "items": row.definition["price"]["items"]}
            for row in sorted(ctx.rows(m.BuildingSlotClearing), key=lambda item: item.sequence)],
        "versions": [{"id": row.id, "sequence": row.sequence, "slotId": row.slot_id, "roomId": row.room_id,
                      "level": row.level, "origin": row.origin, "previousId": row.previous_id,
                      "completedAt": row.completed_at} for row in sorted(versions, key=lambda row: row.sequence)]}


def preflight(data, path):
    """Read-only validation before migration or replacement of any candidate save."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        models = (m.NativeBuildingAccount, m.NativeBuildingSlot, m.BuildingRoomVersion)
        managed = {model.__tablename__ for model in models}
        names = tuple(sorted(EVENTS))
        placeholders = ",".join("?" for _ in names)
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        if not managed <= tables:
            from terralocal.server.persistence.migrations import (
                BUILDING_CONSTRUCTION_REVISION,
                revision_at_least,
            )

            orphan = (db.execute("SELECT 1 FROM domain_events WHERE event_type IN (" + placeholders + ") LIMIT 1", names).fetchone()
                      if "domain_events" in tables else None)
            diy_orphan = False
            if m.BuildingDiyVersion.__tablename__ in tables:
                columns = {r[1] for r in db.execute('PRAGMA table_info(building_diy_versions)')}
                diy_orphan = (not {c.name for c in m.BuildingDiyVersion.__table__.columns} <= columns
                    or db.execute('SELECT 1 FROM building_diy_versions LIMIT 1').fetchone() is not None)
            if (managed & tables or m.BuildingSlotClearing.__tablename__ in tables or orphan
                    or diy_orphan or version and revision_at_least(version[0], BUILDING_CONSTRUCTION_REVISION)):
                raise ValueError("基建版本保存缺少已声明的账户、舱位或版本表")
            return
        if m.BuildingSlotClearing.__tablename__ in tables:
            models += (m.BuildingSlotClearing,)
        elif version:
            from terralocal.server.persistence.migrations import BUILDING_CLEARING_REVISION, revision_at_least

            if revision_at_least(version[0], BUILDING_CLEARING_REVISION):
                raise ValueError("基建清理保存缺少已声明的清理来源表")
        from terralocal.server.persistence.migrations import BUILDING_DIY_REVISION, revision_at_least

        if m.BuildingDiyVersion.__tablename__ in tables:
            models += (m.BuildingDiyVersion,)
            if (version and not revision_at_least(version[0], BUILDING_DIY_REVISION)
                    and db.execute('SELECT 1 FROM building_diy_versions LIMIT 1').fetchone() is not None):
                raise ValueError('宿舍布置记录与较旧数据库版本戳不匹配')
        elif version and revision_at_least(version[0], BUILDING_DIY_REVISION):
            raise ValueError('宿舍布置保存缺少已声明的版本表')
        for model in models:
            columns = {r[1] for r in db.execute('PRAGMA table_info("' + model.__tablename__ + '")')}
            if not {column.name for column in model.__table__.columns} <= columns:
                raise ValueError("基建保存表缺少已声明字段")

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.type.__class__.__name__ == "JSON" and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        def rows(model, account=None):
            if model is m.BuildingSlotClearing and model.__tablename__ not in tables:
                return []  # A pre-0067 save has no clearing ledger; migration only adds it empty.
            if model is m.BuildingDiyVersion and model.__tablename__ not in tables:
                return []
            query = 'SELECT * FROM "' + model.__tablename__ + '"'
            args = () if account is None else (account,)
            if args:
                query += ' WHERE account_id=?'
            return [convert(model, row) for row in db.execute(query, args)]

        def get(model, ident):
            keys = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(keys) != len(args):
                raise ValueError("基建引用主键不匹配")
            query = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in keys)
            row = db.execute(query, args).fetchone()
            return convert(model, row) if row is not None else None

        states, slots, versions = rows(m.NativeBuildingAccount), rows(m.NativeBuildingSlot), rows(m.BuildingRoomVersion)
        clearings = rows(m.BuildingSlotClearing)
        furniture_events = [convert(m.DomainEvent, row) for row in db.execute(
            'SELECT * FROM domain_events WHERE event_type IN (?,?)', tuple(sorted(initial_furniture.EVENTS)))]
        diy_versions = rows(m.BuildingDiyVersion)
        labor_names = tuple(sorted(manufacture_labor.EVENTS))
        labor_events = [convert(m.DomainEvent, row) for row in db.execute(
            'SELECT * FROM domain_events WHERE event_type IN (' + ','.join('?' for _ in labor_names) + ')', labor_names)]
        morale_versions = (rows(m.BuildingMoraleVersion) if m.BuildingMoraleVersion.__tablename__ in tables else [])
        staff_versions = rows(m.BuildingStaffVersion) if m.BuildingStaffVersion.__tablename__ in tables else []
        from terralocal.server.domain import building_power_ledger as power_ledger
        from terralocal.server.persistence.migrations import BUILDING_POWER_REVISION

        if (any(power_ledger.powered(row) for row in morale_versions)
                and (version is None or not revision_at_least(version[0], BUILDING_POWER_REVISION))):
            raise ValueError('充能联合来源未由数据库版本声明')
        accounts = {row.account_id for row in states + slots + versions + clearings + furniture_events
                    + diy_versions + labor_events + [r for r in morale_versions if manufacture_labor.is_acceleration(r) or power_ledger.powered(r)]}
        expected = set()
        try:
            for account in accounts:
                conflict = bool(get(m.Building, account) or rows(m.BuildingRoom, account)
                    or rows(m.BuildingOperatorAssignment, account))
                _, references = _validated(data, next((row for row in states if row.account_id == account), None),
                    [row for row in slots if row.account_id == account], [row for row in versions if row.account_id == account],
                    get, conflict, [row for row in clearings if row.account_id == account],
                    [row for row in furniture_events if row.account_id == account],
                    [row for row in diy_versions if row.account_id == account],
                    [row for row in labor_events if row.account_id == account],
                    [row for row in morale_versions if row.account_id == account],
                    [row for row in staff_versions if row.account_id == account])
                expected |= references
        except (DomainError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise ValueError("基建房间版本、来源或无人机账本不匹配") from error
        actual = {row[0] for row in db.execute("SELECT id FROM domain_events WHERE event_type IN (" + placeholders + ")", names)}
        if actual != expected:
            raise ValueError("基建事件集合与版本来源不一致")
