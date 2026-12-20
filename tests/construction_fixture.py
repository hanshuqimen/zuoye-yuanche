"""Authored construction scenarios, not copies of official layout or prices."""
from collections import Counter

from conftest import miniature


def tables():
    values = miniature()
    rooms, unlocks, slots = {}, {}, {}

    def room(kind, category, size, limit, power, staff=1):
        phases = []
        for index, electricity in enumerate(power, 1):
            ident = kind + "#" + str(index)
            phases.append({"buildCost": {"items": [{"id": "material", "type": "MATERIAL", "count": index}],
                "labor": index * 3, "time": 8 if index == 2 else 0}, "electricity": electricity,
                "maxStationedNum": staff, "unlockCondId": ident})
            if kind not in {"ELEVATOR", "CORRIDOR"}:
                unlocks[ident] = {"id": ident, "number": {str(n): {"type": "CONTROL", "count": 1,
                    "level": min(index + n - 1, 3)} for n in range(1, limit + 1)}}
        rooms[kind] = {"id": kind, "category": category, "size": dict(zip(("col", "row"), size, strict=True)),
            "maxCount": limit, "canLevelDown": kind in {"POWER", "MANUFACTURE", "DORMITORY"}, "phases": phases}

    room("CONTROL", "SPECIAL", (8, 4), 1, [0, 0, 0])
    room("ELEVATOR", "SPECIAL", (1, 2), -1, [0], 0)
    room("CORRIDOR", "SPECIAL", (2, 2), -1, [0], 0)
    room("HIRE", "FUNCTION", (4, 2), 1, [-3, -6, -9])
    room("TRAINING", "FUNCTION", (4, 2), 1, [-5, -20, -40], 2)
    room("WORKSHOP", "FUNCTION", (4, 2), 1, [-2, -2, -2])
    room("POWER", "OUTPUT", (4, 2), 2, [20, 50, 100])
    room("MANUFACTURE", "OUTPUT", (4, 2), 3, [-10, -20, -30])
    room("DORMITORY", "CUSTOM", (6, 2), 2, [-7, -14])
    unlocks["CONTROL#1"]["number"]["1"] = {"type": "NONE", "count": 0, "level": 0}
    unlocks["CONTROL#2"]["number"]["1"] = {"type": "FUNCTIONAL", "count": 3, "level": 1}
    unlocks["CONTROL#3"]["number"]["1"] = {"type": "FUNCTIONAL", "count": 4, "level": 2}
    unlocks["TRAINING#1"]["number"]["1"] = {"type": "HIRE", "count": 1, "level": 1}

    def slot(ident, category, size, family, capacity, floor="floor_a"):
        slots[ident] = {"id": ident, "category": category, "size": dict(zip(("col", "row"), size, strict=True)),
            "offset": {"col": len(slots) * 9, "row": 2 if floor == "floor_a" else 0},
            "storeyId": floor, "costLabor": 2, "provideLabor": capacity, "cleanCostId": family}

    slot("central", "SPECIAL", (8, 4), "SPECIAL", 11, "")
    for ident in ("lift_z", "lift_a"):
        slot(ident, "ELEVATOR", (1, 2), "LIFT", 3)
    for ident in ("hall_a", "hall_b"):
        slot(ident, "CORRIDOR", (2, 2), "HALL", 4)
    for ident in ("function_a", "function_b", "function_c"):
        slot(ident, "FUNCTION", (4, 2), "FUNCTION", 5)
    for ident in ("output_a", "output_b", "output_c"):
        slot(ident, "OUTPUT", (4, 2), "OUTPUT", 6)
    slot("output_new", "OUTPUT", (4, 2), "OUTPUT_NEW", 8, "floor_b")
    for ident in ("dorm_a", "dorm_b"):
        slot(ident, "CUSTOM", (6, 2), "CUSTOM", 7)
    clean = {}
    for family, count in Counter(row["cleanCostId"] for row in slots.values()).items():
        clean[family] = {"id": family, "number": {str(index): {"items": [] if index == 0 else [
            {"id": "material", "type": "MATERIAL", "count": index + 2}]} for index in range(count)}}
    values["building_data"] = {"controlSlotId": "central", "initMaxLabor": 7, "laborRecoverTime": 17,
        "manpowerDisplayFactor": 7200,
        "manufactData": {"phases": [{"outputCapacity": n} for n in (7, 13, 21)]},
        "tradingData": {"phases": [{"orderLimit": n} for n in (2, 4, 6)]},
        "hireData": {"phases": [{"resSpeed": n} for n in (10, 20, 30)]},
        "rooms": rooms, "roomUnlockConds": unlocks, "trainingData": {"basicSpeedBuff": 0.05,
            "phases": [{"specSkillLvlLimit": n} for n in (1, 2, 3)]},
        "layouts": {"v0": {"id": "v0", "slots": slots, "cleanCosts": clean, "storeys": {
            "floor_a": {"id": "floor_a", "type": "DOWNGROUND", "yOffset": 2, "unlockControlLevel": 1},
            "floor_b": {"id": "floor_b", "type": "DOWNGROUND", "yOffset": 0, "unlockControlLevel": 2}}}}}
    values["building_data"]["rooms"]["DORMITORY"]["defaultPrefabId"] = "authored_dorm"
    values["building_data"]["prefabs"] = {"authored_dorm": {"id": "authored_dorm", "size": {"col": 6, "row": 2}}}
    values["building_data"]["customData"] = {"furnitures": {
        "authored_starter_a": {"id": "authored_starter_a", "name": "Authored starter A", "rarity": 1},
        "authored_starter_b": {"id": "authored_starter_b", "name": "Authored starter B", "rarity": 1}},
        "defaultFurnitures": {"authored_dorm": [
            {"defaultPrefabId": "authored_dorm", "furnitureId": "authored_starter_a", "xOffset": 1, "yOffset": 0},
            {"defaultPrefabId": "authored_dorm", "furnitureId": "authored_starter_a", "xOffset": 3, "yOffset": 0},
            {"defaultPrefabId": "authored_dorm", "furnitureId": "authored_starter_b", "xOffset": 5, "yOffset": 0}]}}
    return values
