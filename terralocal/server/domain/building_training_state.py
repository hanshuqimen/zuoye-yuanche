"""Canonical training input/progress binding for joint trajectory v9.

Actual placement, paid mastery sources and skill completion remain validated by
player transactions; this layer owns no database rows or legacy job adoption.
"""

import copy
from fractions import Fraction

from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-training-consumer-inputs-v1"
TRAJECTORY_SCHEMA = "building-production-morale-v9"
POLICY = {"scope": "version-bound-ordinary-training-work-with-joint-base-AP",
    "training_work": "matched-mastery's-remaining-standard-work",
    "trainee_AP": "unchanged", "assistant_idle_AP": "zero", "completion": "exact-shared-stop-boundary",
    "unknown_active_skills": "reject", "legacy_jobs": "separate-explicit-adoption-required",
    "native_consumption_verified": False}


def bad():
    return DomainError("BUILDING_TRAINING_STATE_INVALID", "训练消费者来源、资格、位置或剩余工作量不匹配", 503)


def enabled(value):
    return type(value) is dict and "training_context" in value


def pack(data, station, room_level, members):
    station = clock.bind(data, station, members, room_level)
    return {"schema": SCHEMA, "data_hash": clock.source(data).data_hash,
        "skill_catalog_hash": clock.source(data).hash, "training_catalog_hash": clock.standard(data).hash,
        "room_level": room_level, "station": station.definition()}


def _station(value):
    if (type(value) is not dict or set(value) != {"schema", "slot_id", "trainer_id", "trainee_id", "work"}
            or value["schema"] != clock.SCHEMA):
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
    return clock.Station(value["slot_id"], value["trainer_id"], value["trainee_id"], work)


def bindings(data, value, members):
    try:
        if (type(value) is not dict or set(value) != {"schema", "data_hash", "skill_catalog_hash",
                "training_catalog_hash", "room_level", "station"} or value["schema"] != SCHEMA):
            raise bad()
        canonical = pack(data, _station(value["station"]), value["room_level"], members)
        if not same_json_value(canonical, value):
            raise bad()
        return canonical
    except (DomainError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as error:
        raise bad() from error


def clock_inputs(data, frame, value, members):
    if value is None:
        return None
    value = bindings(data, value, members)
    station = _station(value["station"])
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
    before = _station(bindings(data, value, members)["station"])
    if (type(station) is not clock.Station or station.slot_id != before.slot_id
            or station.trainer_id != before.trainer_id or station.trainee_id != before.trainee_id
            or (station.work is None) != (before.work is None)):
        raise bad()
    if station.work is not None and (station.work.skill_index != before.work.skill_index
            or station.work.initial_level != before.work.initial_level
            or station.work.remaining_work > before.work.remaining_work):
        raise bad()
    return pack(data, station, value["room_level"], members)


def rebind(data, value, frame, members):
    if value is None:
        return None
    station = _station(bindings(data, value, members)["station"])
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
    return result
