"""Read-only compatibility for the project's former standard-training wire projection.

Only the known old built-room/position shape is translated. Stored receipts,
domain jobs, costs, timestamps and rewards remain untouched.
"""
from copy import deepcopy

from terralocal.server.domain.errors import DomainError


def legacy_slots(result):
    if type(result) is not dict:
        return []
    delta = result.get("playerDataDelta")
    modified = delta.get("modified") if type(delta) is dict else None
    building = modified.get("building") if type(modified) is dict else None
    slots = building.get("roomSlots") if type(building) is dict else None
    if type(slots) is not dict:
        return []
    return [(ident, slot) for ident, slot in slots.items() if type(slot) is dict
            and slot.get("roomId") == "TRAINING" and type(slot.get("state")) is int and slot["state"] == 0
            and type(slot.get("level")) is int and slot["level"] > 0]


def adapt(ctx, result):
    candidates = legacy_slots(result)
    if not candidates:
        return result
    from terralocal.server.domain.building_training import history

    try:
        room, _, _ = history(ctx)
        if len(candidates) != 1 or room is None:
            raise ValueError("Legacy response has no unique bound training room")
        ident, slot = candidates[0]
        if (ident != room.slot_id or slot["level"] != room.level or slot.get("completeConstructTime") != -1):
            raise ValueError("Legacy response does not match the bound room")
        positions = slot.get("charInstIds")
        if (type(positions) is not list or len(positions) != 2 or positions[1] != -1
                or any(type(value) is not int or value != -1 and value < 1 for value in positions)):
            raise ValueError("Unknown former training assignment shape")
        building = result["playerDataDelta"]["modified"]["building"]
        node = building["rooms"]["TRAINING"][ident]
        trainer, trainee = node["trainer"], node["trainee"]
        if (type(trainer) is not dict or type(trainee) is not dict
                or type(trainer.get("charInstId")) is not int or trainer["charInstId"] != -1
                or type(trainer.get("state")) is not int or trainer["state"] != 0
                or type(trainee.get("charInstId")) is not int or trainee["charInstId"] != positions[0]
                or type(trainee.get("state")) is not int
                or trainee["state"] not in ({0} if positions[0] == -1 else {1, 3})):
            raise ValueError("Legacy room node and slot positions disagree")
        if positions[0] != -1:
            ctx.operator(positions[0])
    except (DomainError, KeyError, ValueError, TypeError, AttributeError) as error:
        raise DomainError("TRAINING_RECEIPT_PROJECTION", "旧训练响应无法匹配已知来源，原保存和回执保持", 503) from error
    converted = deepcopy(result)
    target = converted["playerDataDelta"]["modified"]["building"]["roomSlots"][ident]
    target["state"], target["charInstIds"] = 2, [-1, positions[0]]
    return converted
