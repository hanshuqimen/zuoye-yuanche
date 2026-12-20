"""Authored standard training rules; no official tables or natural construction."""
import copy

from conftest import miniature
from guide_fixture import add_guide_tables
from roster_mission_fixture import add_roster_tasks


def tables():
    value = miniature()
    add_guide_tables(value)
    add_roster_tasks(value)
    for char in value["character_table"].values():
        char["phases"].append({"maxLevel": 5, "evolveCost": [{"id": "material", "count": 3}]})
        char["allSkillLvlup"] = [copy.deepcopy(char["allSkillLvlup"][0]) for _ in range(6)]
        char["skills"][0]["levelUpCostCond"] = [{"unlockCond": {"phase": "PHASE_2", "level": 1},
            "levelUpCost": [{"id": "book", "type": "MATERIAL", "count": index + 2},
                            {"id": "material", "type": "MATERIAL", "count": index + 1},
                            {"id": "4001", "type": "GOLD", "count": 20}],
            "lvlUpTime": duration} for index, duration in enumerate((5, 7, 9))]
    value["gamedata_const"]["characterExpMap"].append([300, 400, 500, 600])
    value["gamedata_const"]["characterUpgradeCostMap"].append([90, 120, 150, 180])
    size = {"col": 4, "row": 2}
    value["building_data"] = {"rooms": {"TRAINING": {"id": "TRAINING", "maxCount": 1,
        "category": "FUNCTION", "size": size, "phases": [{"maxStationedNum": 2} for _ in range(3)]}},
        "trainingData": {"basicSpeedBuff": 0.05, "phases": [{"specSkillLvlLimit": level} for level in (1, 2, 3)]},
        "layouts": {"v0": {"slots": {"slot_qa": {"id": "slot_qa", "category": "FUNCTION", "size": size}}}},
        "furnitures": {}}
    return value
