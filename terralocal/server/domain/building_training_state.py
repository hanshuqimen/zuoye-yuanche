"""Canonical ordinary/carry/group bindings for joint trajectories v9-v11.

Actual placement, paid mastery sources and skill completion remain validated by
player transactions; this layer owns no database rows or legacy job adoption.
"""

import copy
from fractions import Fraction

from terralocal.server.domain import building_training_carry as carry
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-training-consumer-inputs-v1"
TRAJECTORY_SCHEMA = "building-production-morale-v9"
CARRY_SCHEMA = "building-training-consumer-inputs-v2"
CARRY_TRAJECTORY_SCHEMA = "building-production-morale-v10"
GROUP_SCHEMA = "building-training-consumer-inputs-v3"
GROUP_TRAJECTORY_SCHEMA = "building-production-morale-v11"
WORLDLY_SCHEMA = "building-training-consumer-inputs-v4"
WORLDLY_TRAJECTORY_SCHEMA = "building-production-morale-v13"
POLICY = {"scope": "version-bound-ordinary-training-work-with-joint-base-AP",
    "training_work": "matched-mastery's-remaining-standard-work",
    "trainee_AP": "unchanged", "assistant_idle_AP": "zero", "completion": "exact-shared-stop-boundary",
    "unknown_active_skills": "reject", "legacy_jobs": "separate-explicit-adoption-required",
    "native_consumption_verified": False}
CARRY_POLICY = {**POLICY, "scope": "version-bound-training-carry-and-joint-base-AP",
    "carry_elapsed": "single-paid-lesson-working-nonfatigued-wall-seconds",
    "carry_start": "one-initial-work-credit-then-reset-current-lesson-timer",
    "carry_departure": "clear-future-eligibility-preserve-already-granted-work",
    "legacy_carry": "explicit-zero-elapsed-adoption-only"}
GROUP_POLICY = {**CARRY_POLICY, "scope": "version-bound-term-groups-and-joint-base-AP",
    "group_population": "complete-current-validated-base-frame-at-each-input-boundary",
    "group_members": "explicit-frozen-terms-never-battle-affiliations",
    "group_adoption": "explicit-no-retroactive-work-or-AP", "carry_consumer": "optional-separately-bound"}
WORLDLY_POLICY = {**GROUP_POLICY, 'scope': 'version-bound-worldly-training-and-global-joint-AP',
    'worldly_population': 'complete-shared-frame-and-qualification-at-every-exact-interval',
    'global_consumer': 'required-explicit-recovery-reset-and-directional-band-context',
    'work': 'preserve-paid-standard-work-no-retroactivity', 'carry_and_groups': 'optional-independent-bound-sources'}


def bad():
    return DomainError("BUILDING_TRAINING_STATE_INVALID", "训练消费者来源、资格、位置或剩余工作量不匹配", 503)


def enabled(value):
    return type(value) is dict and "training_context" in value


def carry_enabled(value):
    return (enabled(value) and type(value["training_context"]) is dict
        and (value["training_context"].get("schema") == CARRY_SCHEMA or (group_enabled(value) or worldly_enabled(value))
            and type(value["training_context"].get("station")) is dict
            and value["training_context"]["station"].get("carry") is not None))


def group_enabled(value):
    return (enabled(value) and type(value['training_context']) is dict and (
        value['training_context'].get('schema') == GROUP_SCHEMA or worldly_enabled(value)
        and type(value['training_context'].get('station')) is dict
        and value['training_context']['station'].get('groups') is True))


def worldly_enabled(value):
    return enabled(value) and type(value['training_context']) is dict and value['training_context'].get('schema') == WORLDLY_SCHEMA


def pack(data, station, room_level, members):
    station = clock.bind(data, station, members, room_level)
    result = {"schema": SCHEMA, "data_hash": clock.source(data).data_hash,
        "skill_catalog_hash": clock.source(data).hash, "training_catalog_hash": clock.standard(data).hash,
        "room_level": room_level, "station": station.definition(data=data)}
    if station.carry is not None:
        result.update(schema=CARRY_SCHEMA, carry_catalog_hash=clock.carry_source(data).hash)
    if station.groups:
        result.update(schema=GROUP_SCHEMA, group_catalog_hash=clock.group_source(data).hash)
    if station.worldly:
        result.update(schema=WORLDLY_SCHEMA, worldly_catalog_hash=clock.worldly_source(data).hash)
    return result


def _station(value, *, data=None):
    worldly = type(value) is dict and value.get('schema') == clock.WORLDLY_SCHEMA
    grouped = type(value) is dict and (value.get('schema') == clock.GROUP_SCHEMA or worldly and value.get('groups') is True)
    carrying = type(value) is dict and (value.get("schema") == clock.CARRY_SCHEMA
        or (grouped or worldly) and value.get("carry") is not None)
    expected = ({"schema", "slot_id", "trainer_id", "trainee_id", "work"}
        | ({"carry"} if carrying or grouped or worldly else set()) | ({'groups'} if worldly else set()))
    if (type(value) is not dict or set(value) != expected
            or value["schema"] != (clock.WORLDLY_SCHEMA if worldly else clock.GROUP_SCHEMA if grouped else clock.CARRY_SCHEMA if carrying else clock.SCHEMA)
            or worldly and type(value['groups']) is not bool):
        raise bad()
    work = value["work"]
    if work is not None:
        if type(work) is not dict or set(work) != {"skill_index", "initial_level", "remaining_work"}:
            raise bad()
        remaining = work["remaining_work"]
        if (type(remaining) is not dict or set(remaining) != {"numerator", "denominator"}
                or type(remaining["numerator"]) is not int or remaining["numerator"] < 0
                or type(remaining["denominator"]) is not int or remaining["denominator"] < 1):
            raise bad()
        work = clock.Work(work["skill_index"], work["initial_level"], Fraction(**remaining))
    meter = carry.unpack(clock.carry_source(data), value["carry"]) if carrying else None
    return clock.Station(value["slot_id"], value["trainer_id"], value["trainee_id"], work, meter, grouped, worldly)


def bindings(data, value, members):
    try:
        worldly = type(value) is dict and value.get('schema') == WORLDLY_SCHEMA
        grouped = type(value) is dict and (value.get('schema') == GROUP_SCHEMA or worldly
            and type(value.get('station')) is dict and value['station'].get('groups') is True)
        carrying = type(value) is dict and (value.get("schema") == CARRY_SCHEMA
            or (grouped or worldly) and type(value.get("station")) is dict and value["station"].get("carry") is not None)
        expected = {"schema", "data_hash", "skill_catalog_hash", "training_catalog_hash", "room_level", "station"}
        if carrying:
            expected.add("carry_catalog_hash")
        if grouped:
            expected.add("group_catalog_hash")
        if worldly:
            expected.add('worldly_catalog_hash')
        if (type(value) is not dict or set(value) != expected
                or value["schema"] != (WORLDLY_SCHEMA if worldly else GROUP_SCHEMA if grouped else CARRY_SCHEMA if carrying else SCHEMA)):
            raise bad()
        canonical = pack(data, _station(value["station"], data=data), value["room_level"], members)
        if not same_json_value(canonical, value):
            raise bad()
        return canonical
    except (DomainError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as error:
        raise bad() from error


def clock_inputs(data, frame, value, members):
    if value is None:
        return None
    value = bindings(data, value, members)
    station = _station(value["station"], data=data)
    if frame["rooms"].get(station.slot_id, {}).get("level") != value["room_level"]:
        raise bad()
    if any(ident not in frame["workers"] or member["char_id"] != frame["workers"][ident]["char_id"]
            for ident, member in members.items()):
        raise bad()
    qualifications = {ident: {key: member[key] for key in ("phase", "level")} for ident, member in members.items()}
    return clock.validate(data, frame, qualifications, station)


def projected(data, value, station, members):
    if value is None:
        if station is not None:
            raise bad()
        return None
    before = _station(bindings(data, value, members)["station"], data=data)
    if (type(station) is not clock.Station or station.slot_id != before.slot_id
            or station.trainer_id != before.trainer_id or station.trainee_id != before.trainee_id
            or (station.work is None) != (before.work is None) or (station.carry is None) != (before.carry is None)
            or station.groups != before.groups or station.worldly != before.worldly):
        raise bad()
    if station.work is not None and (station.work.skill_index != before.work.skill_index
            or station.work.initial_level != before.work.initial_level
            or station.work.remaining_work > before.work.remaining_work):
        raise bad()
    return pack(data, station, value["room_level"], members)


def with_members(data, value, before_members, members):
    if value is None:
        return None
    old = _station(bindings(data, value, before_members)["station"], data=data)
    if old.carry is None:
        return bindings(data, value, members)
    updated = clock.relocate(data, old, old.trainer_id, old.trainee_id, members)
    return pack(data, updated, value["room_level"], members)


def rebind(data, value, frame, members):
    if value is None:
        return None
    station = _station(bindings(data, value, members)["station"], data=data)
    room = frame["rooms"].get(station.slot_id)
    if room is None or room["kind"] != "TRAINING" or clock.running(station) and room["level"] != value["room_level"]:
        raise bad()
    updated = pack(data, station, room["level"], members)
    clock_inputs(data, frame, updated, members)
    return updated


def inputs(value):
    result = copy.deepcopy(value)
    work = result["station"]["work"]
    if work is not None:
        work.pop("remaining_work")
    if result["station"].get("carry") is not None:
        # Only these values evolve under OBSERVE. Pair, job, credit and source
        # identities remain inputs and require a replayable explicit boundary.
        result["station"]["carry"].pop("elapsed")
        result["station"]["carry"].pop("phase")
    return result
