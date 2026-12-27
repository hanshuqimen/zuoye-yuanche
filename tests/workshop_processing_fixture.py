"""Authored fixed processing rules and exact balances; no official table fixture."""

from types import SimpleNamespace

from workshop_fixture import tables as recipe_tables

from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import TYPES, WorkshopCatalog
from terralocal.server.gamedata.building_workshop_skills import WorkshopSkills

IDENTITY = "authored-workshop-processing"
UNIT = 3600


def add_buff(values, ident, body, *, scope="任意类材料", original=None):
    prefix = "" if original is None else f"原始心情消耗为{original}的"
    targets = {
        "任意类材料": sorted(TYPES),
        "基建材料": ["F_BUILDING"],
        "精英材料": ["F_EVOLVE"],
        "技巧概要": ["F_SKILL"],
        "芯片": ["F_ASC"],
    }[scope]
    values["building_data"]["buffs"][ident] = {
        "buffId": ident,
        "buffName": "Authored " + ident,
        "roomType": "WORKSHOP",
        "buffCategory": "AUTHORED",
        "description": f"进驻加工站加工{prefix}{scope}时，{body}",
        "efficiency": 0,
        "targets": targets,
    }


def groups(values, *groups):
    values["building_data"]["chars"]["char_synthetic"]["buffChar"] = [
        {
            "buffData": [
                {"buffId": ident, "cond": {"phase": phase, "level": level}} for ident, phase, level in group
            ]
        }
        for group in groups
    ]


def tables():
    values = recipe_tables()
    building = values["building_data"]
    building["manpowerDisplayFactor"], building["tiredApThreshold"] = UNIT, 0
    building["buffs"] = {}
    for char in building["chars"].values():
        char["maxManpower"], char["buffChar"] = 24 * UNIT, [{"buffData": []}]
    for formula in building["workshopFormulas"].values():
        formula["apCost"] = 2 * UNIT
        formula["extraOutcomeGroup"] = [
            {"itemId": "secondary", "itemCount": 1, "weight": 2},
            {"itemId": "material", "itemCount": 2, "weight": 3},
        ]
    add_buff(values, "probability", "副产品的产出概率提升80%")
    groups(values, [("probability", 0, 1)])
    return values


def data(values=None, identity=IDENTITY):
    values = tables() if values is None else values
    building = values["building_data"]
    staff = StaffCatalog(building, values["character_table"], data_hash=identity)
    workshop = WorkshopCatalog(
        building, values["item_table"]["items"], values["stage_table"]["stages"], data_hash=identity
    )
    return SimpleNamespace(
        building_staff_catalog=staff,
        building_workshop_catalog=workshop,
        building_workshop_skill_catalog=WorkshopSkills(staff, workshop),
        building_morale_rules=MoraleRules(building, staff),
    )


def frame(ap=24 * UNIT):
    return {
        "rooms": {"w": {"kind": "WORKSHOP", "level": 1, "status": "INSTANT", "comfort": 0}},
        "workers": {
            "1": {"char_id": "char_synthetic", "slot_id": "w", "index": 0, "ap": ap},
            "2": {"char_id": "char_other", "slot_id": "", "index": -1, "ap": UNIT},
        },
    }


def qualifications():
    return {"1": {"phase": 0, "level": 1}, "2": {"phase": 0, "level": 1}}
