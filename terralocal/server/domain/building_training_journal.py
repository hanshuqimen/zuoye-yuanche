"""Append-only player provenance for the joint training consumer.

Definitions retain the original paid job and command boundary. A projected ETA
is never used as the immutable start receipt's deadline.
"""

import copy
import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = "building-training-player-boundary-v1"
CARRY_BOUNDARY_SCHEMA = "building-training-player-boundary-v2"
GROUP_BOUNDARY_SCHEMA = "building-training-player-boundary-v3"
WORLDLY_BOUNDARY_SCHEMA = "building-training-player-boundary-v4"
BINDING_SCHEMA = "building-training-placement-v1"
JOB_SCHEMA = "building-training-paid-work-v1"
CARRY_JOB_SCHEMA = "building-training-paid-work-v2"
GROUP_JOB_SCHEMA = "building-training-paid-work-v3"
WORLDLY_JOB_SCHEMA = "building-training-paid-work-v4"
EVENT = "TrainingAssistVersionAppended"
ORIGINS = {"ADOPT", "ASSIGN", "START", "COMPLETE"}
MAX_TIME = 253_402_300_799


def bad():
    return DomainError("TRAINING_ASSIST_HISTORY_INVALID", "训练协助派驻、已付费任务或时间轴来源不匹配", 503)


def _int(value, low=0, high=MAX_TIME):
    if type(value) is not int or not low <= value <= high:
        raise bad()
    return value


def _uuid(value):
    try:
        if type(value) is not str or str(uuid.UUID(value)) != value:
            raise bad()
    except (ValueError, AttributeError) as error:
        raise bad() from error
    return value


def positions(value):
    """Canonical role parsing; the journal, not this parser, proves ownership."""
    if (type(value) is not dict or set(value) != {"schema", "version_id", "slot_id", "trainer_id", "trainee_id", "job_id"}
            or value["schema"] != BINDING_SCHEMA or type(value["slot_id"]) is not str or not value["slot_id"]):
        raise bad()
    _uuid(value["version_id"])
    if value["job_id"] is not None:
        _uuid(value["job_id"])
        if value["trainee_id"] is None:
            raise bad()
    roles = {}
    for index, key in enumerate(("trainer_id", "trainee_id")):
        ident = value[key]
        if ident is not None:
            _int(ident, 1, 2_147_483_647)
            if str(ident) in roles:
                raise bad()
            roles[str(ident)] = (value["slot_id"], index)
    return roles


def binding(row):
    value = row.definition
    result = {"schema": BINDING_SCHEMA, "version_id": row.id,
        **{key: value[key] for key in ("slot_id", "trainer_id", "trainee_id", "job_id")}}
    positions(result)
    return result


def payload(row):
    return {"value": 1, "version_id": row.id, "sequence": row.sequence, "previous_id": row.previous_id,
        "origin": row.origin, "definition_hash": row.definition_hash}


def definition(before_id, after_id, context, *, trainer_id, trainee_id, job_id, room_definition_hash, operation=None):
    result = {"schema": SCHEMA, "before_morale_id": _uuid(before_id), "after_morale_id": _uuid(after_id),
        "slot_id": context["station"]["slot_id"], "trainer_id": trainer_id, "trainee_id": trainee_id,
        "job_id": job_id, "room_definition_hash": room_definition_hash, "context": copy.deepcopy(context)}
    if context["schema"] == state.CARRY_SCHEMA:
        result.update(schema=CARRY_BOUNDARY_SCHEMA, operation=operation)
    if context["schema"] == state.GROUP_SCHEMA:
        result.update(schema=GROUP_BOUNDARY_SCHEMA, operation=operation)
    if context['schema'] == state.WORLDLY_SCHEMA:
        result.update(schema=WORLDLY_BOUNDARY_SCHEMA, operation=operation)
    return result


def operation(row):
    return row.definition["operation"] if row.definition["schema"] in {CARRY_BOUNDARY_SCHEMA, GROUP_BOUNDARY_SCHEMA, WORLDLY_BOUNDARY_SCHEMA} else row.origin


def validate_version(data, row, get):
    """Validate a single immutable source without recursively replaying AP history."""
    _uuid(row.id)
    _int(row.sequence, 1)
    _int(row.observed_at)
    if row.previous_id is not None:
        _uuid(row.previous_id)
    value = row.definition
    grouped = type(value) is dict and value.get("schema") == GROUP_BOUNDARY_SCHEMA
    carrying = type(value) is dict and value.get("schema") == CARRY_BOUNDARY_SCHEMA
    worldly = type(value) is dict and value.get('schema') == WORLDLY_BOUNDARY_SCHEMA
    keys = {
            "schema", "before_morale_id", "after_morale_id", "slot_id", "trainer_id", "trainee_id",
            "job_id", "room_definition_hash", "context"} | ({"operation"} if carrying or grouped or worldly else set())
    if (row.origin not in ORIGINS or type(value) is not dict or set(value) != keys
            or value["schema"] != (WORLDLY_BOUNDARY_SCHEMA if worldly else GROUP_BOUNDARY_SCHEMA if grouped else CARRY_BOUNDARY_SCHEMA if carrying else SCHEMA)
            or row.definition_hash != fingerprint(value)):
        raise bad()
    if type(value["context"]) is not dict:
        raise bad()
    if carrying or grouped or worldly:
        action = value["operation"]
        allowed = ({"ENABLE_CARRY", "ASSIGN", "START", "COMPLETE"}
            | ({"ENABLE_GROUPS"} if grouped or worldly else set()) | ({'ENABLE_WORLDLY'} if worldly else set()))
        if (type(action) is not str or action not in allowed
                or row.origin != ("ASSIGN" if action in {"ENABLE_CARRY", "ENABLE_GROUPS", 'ENABLE_WORLDLY'} else action)
                or value["context"].get("schema") != (state.WORLDLY_SCHEMA if worldly else state.GROUP_SCHEMA if grouped else state.CARRY_SCHEMA)):
            raise bad()
    elif value["context"].get("schema") in {state.CARRY_SCHEMA, state.GROUP_SCHEMA, state.WORLDLY_SCHEMA}:
        raise bad()
    owner = get(m.Account, row.account_id)
    if owner is None or owner.uid != row.uid or row.data_hash != clock.standard(data).data_hash:
        raise bad()
    before, after = [get(m.BuildingMoraleVersion, _uuid(value[key]))
        for key in ("before_morale_id", "after_morale_id")]
    if (before is None or after is None or before.account_id != row.account_id or after.account_id != row.account_id
            or before.uid != row.uid or after.uid != row.uid or before.data_hash != row.data_hash
            or after.data_hash != row.data_hash or after.previous_id != before.id
            or before.observed_at != row.observed_at or after.observed_at != row.observed_at
            or after.origin != "INPUTS" or not same_json_value(after.definition.get("command"), {"training": {"version_id": row.id}})
            or not same_json_value(after.definition.get("bindings", {}).get("training"), binding(row))
            or not state.enabled(after.definition.get("production"))):
        raise bad()
    if worldly:
        from terralocal.server.domain import building_worldly_state as global_worldly

        if not global_worldly.enabled(after.definition['production']):
            raise bad()
        global_worldly.bindings(data, after.definition['production']['worldly_context'])
    context = value["context"]
    members = after.definition["production"]["skill_context"]["qualifications"]
    canonical = state.bindings(data, context, members)
    station = state._station(canonical["station"], data=data)
    if (station.slot_id != value["slot_id"] or station.trainer_id != (
            str(value["trainer_id"]) if value["trainer_id"] is not None else None)
            or station.trainee_id != (str(value["trainee_id"]) if value["trainee_id"] is not None else None)
            or (station.work is None) != (value["job_id"] is None)
            or not same_json_value(context, after.definition["production"]["training_context"])):
        raise bad()
    if station.carry is not None and station.work is not None and station.carry.lesson.job_id != value["job_id"]:
        raise bad()
    for ident in positions(binding(row)):
        op = get(m.Operator, int(ident))
        if op is None or op.account_id != row.account_id or op.char_id != members[ident]["char_id"]:
            raise bad()
    # A past room upgrade remains a valid source; never compare every old
    # boundary to the mutable room's latest definition.
    cut = _int(after.definition["bindings"]["room_cut"])
    candidates = []
    # The referenced construction identity is already replayed by morale's
    # room_cut validator. Match this training room's source at this boundary.
    room = get(m.NativeTrainingRoom, row.account_id)
    if room is None or room.slot_id != value["slot_id"] or room.uid != row.uid or room.data_hash != row.data_hash:
        raise bad()
    if "building_version_id" not in room.definition:
        candidates.append(room.definition_hash)
    else:
        from terralocal.server.domain.training_rooms import chain

        eligible = [value for value in chain(data, room, get).values() if value["version"].sequence <= cut]
        if eligible:
            matched = max(eligible, key=lambda value: value["version"].sequence)
            if matched["version"].completed_at > row.observed_at:
                raise bad()
            candidates.append(fingerprint(matched["definition"]))
    if value["room_definition_hash"] not in candidates:
        raise bad()
    event = get(m.DomainEvent, _uuid(row.event_id))
    if (event is None or event.account_id != row.account_id or event.event_type != EVENT
            or type(event.occurred_at) is not int or event.occurred_at != row.observed_at
            or not same_json_value(event.payload, payload(row))):
        raise bad()
    return before, after, station


def job_schema(context):
    if type(context) is not dict or context.get("schema") not in {state.SCHEMA, state.CARRY_SCHEMA, state.GROUP_SCHEMA, state.WORLDLY_SCHEMA}:
        raise bad()
    if context['schema'] == state.WORLDLY_SCHEMA:
        return WORLDLY_JOB_SCHEMA
    if context["schema"] == state.GROUP_SCHEMA:
        return GROUP_JOB_SCHEMA
    return CARRY_JOB_SCHEMA if context["schema"] == state.CARRY_SCHEMA else JOB_SCHEMA


def job_definition(data, job, version, *, mode, initial_due_at):
    if mode not in {"NEW", "LEGACY"}:
        raise bad()
    station = state._station(version.definition["context"]["station"], data=data)
    if station.work is None:
        raise bad()
    result = {"schema": job_schema(version.definition["context"]), "data_hash": job.data_hash, "job_id": job.id,
        "job_definition_hash": job.definition_hash, "source_version_id": version.id, "mode": mode,
        "adopted_at": version.observed_at, "initial_due_at": initial_due_at,
        "training_catalog_hash": clock.standard(data).hash,
        "initial_work": station.work.definition()}
    if station.carry is not None:
        result["carry"] = copy.deepcopy(version.definition["context"]["station"]["carry"])
    if station.groups:
        result["group_catalog_hash"] = clock.group_source(data).hash
    if station.worldly:
        result['worldly_catalog_hash'] = clock.worldly_source(data).hash
    return result


def validate_job(data, row, job, get):
    if (job is None or row.job_id != job.id or row.account_id != job.account_id or row.uid != job.uid
            or row.data_hash != job.data_hash or row.mode not in {"NEW", "LEGACY"}):
        raise bad()
    version = get(m.TrainingAssistVersion, _uuid(row.version_id))
    if (version is None or version.account_id != job.account_id or version.uid != job.uid
            or version.data_hash != job.data_hash or version.definition["job_id"] != job.id
            or version.definition["trainee_id"] != job.operator_id or version.definition["slot_id"] != job.room_slot
            or row.adopted_at != version.observed_at):
        raise bad()
    expected = job_definition(data, job, version, mode=row.mode, initial_due_at=row.initial_due_at)
    if not same_json_value(row.definition, expected) or row.definition_hash != fingerprint(expected):
        raise bad()
    _int(row.adopted_at, job.started_at)
    _int(row.initial_due_at, row.adopted_at + 1)
    station = state._station(version.definition["context"]["station"], data=data)
    work = station.work
    paid_schema = job_schema(version.definition["context"])
    source = clock.standard(data).skill(job.char_id, job.skill_index, job.initial_level)
    expected_job = copy.deepcopy(source)
    expected_job["room_definition_hash"] = version.definition["room_definition_hash"]
    if "building_version_id" in job.definition:
        from terralocal.server.domain.training_rooms import definition as room_definition

        _, room = room_definition(data, job.definition["building_version_id"], get,
            account_id=job.account_id, uid=job.uid, slot_id=job.room_slot)
        if fingerprint(room) != version.definition["room_definition_hash"]:
            raise bad()
        expected_job["building_version_id"] = job.definition["building_version_id"]
    if row.mode == "NEW":
        expected_job["assistance"] = {"schema": paid_schema, "source_version_id": row.version_id,
            "initial_due_at": row.initial_due_at}
    if (work.skill_index != job.skill_index or work.initial_level != job.initial_level
            or job.target_level != source["target_level"] or job.skill_id != source["skill_id"]
            or not same_json_value(job.definition, expected_job) or job.definition_hash != fingerprint(expected_job)):
        raise bad()
    if row.mode == "LEGACY":
        if (version.origin != "ADOPT" or "assistance" in job.definition
                or row.initial_due_at != job.started_at + source["duration"]
                or work.remaining_work != row.initial_due_at - row.adopted_at):
            raise bad()
    elif (version.origin != "START" or row.adopted_at != job.started_at
            or work.remaining_work != source["duration"] - (station.carry.initial_credit if station.carry is not None else 0)
            or not same_json_value(job.definition.get("assistance"), {
                "schema": paid_schema, "source_version_id": row.version_id, "initial_due_at": row.initial_due_at})):
        raise bad()
    elif row.initial_due_at != deadline(data, get(m.BuildingMoraleVersion, version.definition["after_morale_id"])):
        raise bad()
    return version


def deadline(data, morale_version):
    """Ceiling of the exact shared finish boundary, for integer wire clocks."""
    from terralocal.server.domain.building_morale import _unpack

    value = morale_version.definition
    work = state._station(value["production"]["training_context"]["station"], data=data).work
    if work is None or work.remaining_work <= 0:
        raise bad()
    frame = _unpack(data.building_morale_rules, value["frame"])
    result = skills.details(data, frame, value["production"], work.remaining_work)
    after = result.training_completed_after
    if after is None or after <= 0:
        raise bad()
    return _int(morale_version.observed_at + -(-after.numerator // after.denominator), morale_version.observed_at + 1)


def placement_frame(frame, before, after):
    """Move only source-bound roles; no balance, qualification or ordinary move."""
    updated = copy.deepcopy(frame)
    if before is not None:
        old_roles = (positions(before) if before.get("schema") == BINDING_SCHEMA else
            {str(before["trainee_id"]): (before["slot_id"], 1)})
        for ident, (slot, index) in old_roles.items():
            if (updated["workers"][ident]["slot_id"], updated["workers"][ident]["index"]) != (slot, index):
                raise bad()
            updated["workers"][ident].update(slot_id="", index=-1)
    for ident, (slot, index) in positions(after).items():
        worker = updated["workers"][ident]
        if worker["slot_id"]:
            raise bad()
        worker.update(slot_id=slot, index=index)
    return updated


def apply(data, previous, row, frame, *, get):
    """Replay one source-bound action, preserving all unrelated consumers/AP."""
    if (get is None or row.origin != "INPUTS" or row.observed_at != previous.observed_at
            or not skills.is_state(previous.definition.get("production"))
            or set(row.definition["command"]) != {"training"}
            or type(row.definition["command"]["training"]) is not dict
            or set(row.definition["command"]["training"]) != {"version_id"}):
        raise bad()
    version = get(m.TrainingAssistVersion, _uuid(row.definition["command"]["training"]["version_id"]))
    if version is None:
        raise bad()
    before, after, station = validate_version(data, version, get)
    if before.id != previous.id or after.id != row.id:
        raise bad()
    old, value = previous.definition, row.definition
    prior = old["production"]
    old_binding, new_binding = old["bindings"]["training"], value["bindings"]["training"]
    if not same_json_value({key: item for key, item in old["bindings"].items() if key != "training"},
            {key: item for key, item in value["bindings"].items() if key != "training"}):
        raise bad()
    if not same_json_value(old["members"], value["members"]):
        raise bad()
    prior_station = state._station(prior["training_context"]["station"], data=data) if state.enabled(prior) else None
    members = value["production"]["skill_context"]["qualifications"]
    expected_station = station
    action = operation(version)
    if action == "ADOPT":
        if prior_station is not None or version.previous_id is not None or station.carry is not None or station.groups or station.worldly:
            raise bad()
        expected_trainee = old_binding["trainee_id"] if old_binding is not None else None
        if new_binding["trainee_id"] != expected_trainee or new_binding["trainer_id"] is not None:
            raise bad()
    else:
        if (prior_station is None or old_binding is None or old_binding.get("schema") != BINDING_SCHEMA
                or version.previous_id != old_binding["version_id"] or station.slot_id != prior_station.slot_id):
            raise bad()
        old_work = prior_station.work
        if action == "ENABLE_CARRY":
            if prior_station.carry is not None or new_binding["job_id"] != old_binding["job_id"]:
                raise bad()
            expected_station = clock.enable_carry(data, prior_station, members, job_id=old_binding["job_id"])
        elif action == "ENABLE_GROUPS":
            if prior_station.groups or new_binding["job_id"] != old_binding["job_id"]:
                raise bad()
            expected_station = clock.enable_groups(data, prior_station)
        elif action == 'ENABLE_WORLDLY':
            if prior_station.worldly or new_binding['job_id'] != old_binding['job_id']:
                raise bad()
            expected_station = clock.enable_worldly(data, prior_station)
        elif action == "ASSIGN":
            if (station.work != old_work or new_binding["job_id"] != old_binding["job_id"]
                    or clock.running(prior_station) and station.trainee_id != prior_station.trainee_id):
                raise bad()
            expected_station = clock.relocate(data, prior_station, station.trainer_id, station.trainee_id, members)
        elif action == "START":
            if (old_work is not None or old_binding["job_id"] is not None or station.work is None
                    or station.trainer_id != prior_station.trainer_id or station.trainee_id != prior_station.trainee_id):
                raise bad()
        elif action == "COMPLETE":
            if (old_work is None or old_work.remaining_work != 0 or station.work is not None
                    or new_binding["job_id"] is not None or station.trainer_id != prior_station.trainer_id
                    or station.trainee_id != prior_station.trainee_id):
                raise bad()
            expected_station = replace(prior_station, work=None)
    job_id = new_binding["job_id"]
    if job_id is not None:
        job, paid = get(m.TrainingJob, job_id), get(m.TrainingAssistJob, job_id)
        if paid is None:
            raise bad()
        validate_job(data, paid, job, get)
        if (job.operator_id != new_binding["trainee_id"] or job.room_slot != station.slot_id
                or station.work.skill_index != job.skill_index or station.work.initial_level != job.initial_level):
            raise bad()
        if action == "START":
            raw = clock.standard(data).skill(job.char_id, job.skill_index, job.initial_level)
            expected_station = clock.begin(data, prior_station, job_id=job.id, skill_index=job.skill_index,
                initial_level=job.initial_level, standard_work=raw["duration"])
    if action == "COMPLETE":
        job = get(m.TrainingJob, old_binding["job_id"])
        if job is None or job.state != "COMPLETED" or job.completed_at != row.observed_at:
            raise bad()
    if station != expected_station:
        raise bad()
    context = version.definition["context"]
    updated = copy.deepcopy(prior)
    updated["training_context"] = copy.deepcopy(context)
    return production.normalize(data, frame, updated)


def validate_bound_state(data, row, get):
    """Check each bound training version, including other-room inputs and observations."""
    value = row.definition
    placed = value["bindings"]["training"]
    enabled = state.enabled(value.get("production"))
    if not enabled:
        if type(placed) is dict and placed.get("schema") == BINDING_SCHEMA:
            raise bad()
        return
    if type(placed) is not dict or placed.get("schema") != BINDING_SCHEMA:
        raise bad()
    positions(placed)
    version = get(m.TrainingAssistVersion, placed["version_id"])
    if version is None or version.account_id != row.account_id or not same_json_value(binding(version), placed):
        raise bad()
    _, source, _ = validate_version(data, version, get)
    if source.sequence > row.sequence:
        raise bad()
    context = value["production"]["training_context"]
    from terralocal.server.domain.building_morale import _unpack

    current = state.clock_inputs(data, _unpack(data.building_morale_rules, value["frame"]), context,
        value["production"]["skill_context"]["qualifications"])
    if (current.slot_id != placed["slot_id"] or current.trainer_id != (
            str(placed["trainer_id"]) if placed["trainer_id"] is not None else None)
            or current.trainee_id != (str(placed["trainee_id"]) if placed["trainee_id"] is not None else None)
            or (current.work is None) != (placed["job_id"] is None)):
        raise bad()
    if placed["job_id"] is not None:
        job, paid = get(m.TrainingJob, placed["job_id"]), get(m.TrainingAssistJob, placed["job_id"])
        if paid is None:
            raise bad()
        root = validate_job(data, paid, job, get)
        initial = state._station(root.definition["context"]["station"], data=data).work
        if (current.trainee_id != str(job.operator_id) or current.work.skill_index != job.skill_index
                or current.work.initial_level != job.initial_level or current.work.remaining_work > initial.remaining_work):
            raise bad()
        if current.carry is not None and current.carry.lesson.job_id != job.id:
            raise bad()


def validate(data, owner, records, paid_jobs, get, *, jobs):
    ordered = sorted(records, key=lambda row: _int(row.sequence, 1))
    if [row.sequence for row in ordered] != list(range(1, len(ordered) + 1)):
        raise bad()
    previous, references, roots = None, set(), set()
    for row in ordered:
        if (owner is None or row.account_id != owner.id or row.uid != owner.uid
                or row.previous_id != (previous.id if previous else None)
                or (row.origin == "ADOPT") != (previous is None)
                or previous is not None and row.observed_at < previous.observed_at):
            raise bad()
        before, after, _ = validate_version(data, row, get)
        from terralocal.server.domain.building_morale import _unpack

        prior_frame = _unpack(data.building_morale_rules, before.definition["frame"])
        candidate = placement_frame(prior_frame, before.definition["bindings"]["training"], binding(row))
        result = apply(data, before, after, candidate, get=get)
        if (not same_json_value(result.production, after.definition["production"])
                or not same_json_value(result.frame, _unpack(data.building_morale_rules, after.definition["frame"]))):
            raise bad()
        if row.event_id in references:
            raise bad()
        references.add(row.event_id)
        if row.origin == "START" or row.origin == "ADOPT" and row.definition["job_id"] is not None:
            roots.add((row.definition["job_id"], row.id))
        previous = row
    actual = set()
    for paid in paid_jobs:
        if paid.account_id != owner.id:
            raise bad()
        validate_job(data, paid, get(m.TrainingJob, paid.job_id), get)
        actual.add((paid.job_id, paid.version_id))
    if actual != roots or len(actual) != len(paid_jobs):
        raise bad()
    mapped = {row.job_id for row in paid_jobs}
    if any(job.account_id != owner.id or "assistance" in job.definition and job.id not in mapped for job in jobs):
        raise bad()
    if ordered:
        # A still-running legacy plan must enter through ADOPT at its remaining
        # standard work. An idle adoption cannot silently bypass a paid plan.
        at = ordered[0].observed_at
        inherited = [job for job in jobs if "assistance" not in job.definition and job.started_at <= at
            and (job.state == "RUNNING" or job.completed_at > at)]
        if len(inherited) > 1 or ordered[0].definition["job_id"] != (inherited[0].id if inherited else None):
            raise bad()
        running = [job for job in jobs if job.state == "RUNNING"]
        if len(running) > 1 or ordered[-1].definition["job_id"] != (running[0].id if running else None):
            raise bad()
    return previous, references


def preflight(data, path):
    """Read-only additive-schema admission; old saves are never adopted here."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        managed = {m.TrainingAssistVersion.__tablename__, m.TrainingAssistJob.__tablename__}
        if not managed <= tables:
            from terralocal.server.persistence.migrations import (
                BUILDING_TRAINING_ASSIST_REVISION,
                revision_at_least,
            )

            stamp = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            orphan = (db.execute("SELECT 1 FROM domain_events WHERE event_type=? LIMIT 1", (EVENT,)).fetchone()
                if "domain_events" in tables else None)
            bound = False
            if "building_morale_versions" in tables:
                for raw in db.execute("SELECT definition FROM building_morale_versions"):
                    value = json.loads(raw[0])
                    if type(value) is dict and (state.enabled(value.get("production")) or (
                            type(value.get("bindings", {}).get("training")) is dict
                            and value["bindings"]["training"].get("schema") == BINDING_SCHEMA)):
                        bound = True
                        break
            if managed & tables or orphan or bound or stamp and revision_at_least(stamp[0], BUILDING_TRAINING_ASSIST_REVISION):
                raise ValueError("训练协助保存缺少版本或已付费任务绑定表")
            return
        for model in (m.TrainingAssistVersion, m.TrainingAssistJob):
            columns = {r[1] for r in db.execute('PRAGMA table_info("' + model.__tablename__ + '")')}
            if not {column.name for column in model.__table__.columns} <= columns:
                raise ValueError("训练协助保存缺少已声明字段")

        def convert(model, raw):
            values = dict(raw)
            for column in model.__table__.columns:
                if column.type.__class__.__name__ == "JSON" and values.get(column.name) is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            if model.__tablename__ not in tables:
                return None
            keys = list(model.__table__.primary_key.columns)
            args = ident if type(ident) is tuple else (ident,)
            query = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in keys)
            raw = db.execute(query, args).fetchone()
            return convert(model, raw) if raw is not None else None

        versions = [convert(m.TrainingAssistVersion, r) for r in db.execute("SELECT * FROM training_assist_versions")]
        paid = [convert(m.TrainingAssistJob, r) for r in db.execute("SELECT * FROM training_assist_jobs")]
        jobs = [convert(m.TrainingJob, r) for r in db.execute("SELECT * FROM training_jobs")] if "training_jobs" in tables else []
        references = set()
        try:
            for account in {row.account_id for row in [*versions, *paid, *jobs]}:
                _, events = validate(data, get(m.Account, account), [r for r in versions if r.account_id == account],
                    [r for r in paid if r.account_id == account], get, jobs=[r for r in jobs if r.account_id == account])
                references |= events
            actual = {r[0] for r in db.execute("SELECT id FROM domain_events WHERE event_type=?", (EVENT,))}
            if actual != references:
                raise bad()
            if "building_morale_versions" in tables:
                for raw in db.execute("SELECT * FROM building_morale_versions"):
                    validate_bound_state(data, convert(m.BuildingMoraleVersion, raw), get)
        except (DomainError, KeyError, TypeError, ValueError, AttributeError, IndexError, ArithmeticError) as error:
            raise ValueError("训练协助来源、已支付任务或共同时间轴不匹配") from error
