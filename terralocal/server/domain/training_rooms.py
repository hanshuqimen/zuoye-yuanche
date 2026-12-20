"""Training definitions bound to immutable construction room versions."""
import uuid

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m


def _bad():
    return DomainError("TRAINING_ROOM_VERSION", "训练室的建造版本或来源不匹配", 503)


def definition(data, ident, get, *, account_id, uid, slot_id):
    if type(ident) is not str or str(uuid.UUID(ident)) != ident:
        raise _bad()
    version = get(m.BuildingRoomVersion, ident)
    building = getattr(data, "construction_catalog", None)
    training = getattr(data, "training_catalog", None)
    if (version is None or building is None or training is None or version.account_id != account_id
            or version.uid != uid or version.data_hash != building.data_hash or version.room_id != "TRAINING"
            or version.slot_id != slot_id or version.state != "COMPLETED" or type(version.completed_at) is not int
            or type(version.started_at) is not int or type(version.due_at) is not int
            or version.started_at != version.completed_at or version.due_at != version.completed_at
            or version.origin not in {"PREPARED", "BUILD", "UPGRADE"} or type(version.definition) is not dict):
        raise _bad()
    expected = building.room(slot_id, "TRAINING", version.level,
                             instance_number=version.definition["instance_number"])
    if not same_json_value(version.definition, expected) or version.definition_hash != fingerprint(expected):
        raise _bad()
    return version, {**training.room(slot_id, version.level), "building_version_id": version.id}


def chain(data, room, get):
    state = get(m.NativeBuildingAccount, room.account_id)
    slot = get(m.NativeBuildingSlot, (room.account_id, room.slot_id))
    if (state is None or state.uid != room.uid or state.data_hash != room.data_hash or slot is None
            or type(room.definition) is not dict or slot.current_version != room.definition.get("building_version_id")):
        raise _bad()
    result, next_at, next_level, ident = {}, None, None, slot.current_version
    while ident is not None:
        if ident in result or len(result) >= 32:
            raise _bad()
        version, expected = definition(data, ident, get, account_id=room.account_id, uid=room.uid, slot_id=room.slot_id)
        if next_level is not None and (version.level != next_level - 1 or version.completed_at > next_at):
            raise _bad()
        if (version.previous_id is None and version.origin not in {"BUILD", "PREPARED"}
                or version.previous_id is not None and version.origin != "UPGRADE"):
            raise _bad()
        result[ident] = {"version": version, "definition": expected, "until": next_at}
        ident, next_at, next_level = version.previous_id, version.completed_at, version.level
    return result
