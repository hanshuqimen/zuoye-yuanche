"""Authored named team anchors, distinct members and exact control populations; no official files."""

import copy

from workshop_original_cost_fixture import UNIT as UNIT
from workshop_original_cost_fixture import data as original_data
from workshop_original_cost_fixture import tables as original_tables

from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.gamedata.building_r6_conditions import (
    BLITZ,
    DRINKS,
    FROST,
    FUZE,
    IANA,
    INTELLIGENCE,
    MANUFACTURE_TYPES,
    R6_RECOVERY,
    ROOMS,
    STUDENT_RECOVERY,
    TEXT,
    WORKSHOP_TYPES,
    R6Conditions,
)
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog
from terralocal.server.gamedata.building_trading import TradingCatalog

PEOPLE = {
    "ash": ("灰烬", "rainbow"), "blitz": ("闪击", "rainbow"), "frost": ("霜华", "rainbow"),
    "tachanka": ("战车", "rainbow"), "ela": ("艾拉", "rainbow"), "iana": ("双月", "rainbow"),
    "doc": ("医生", "rainbow"), "fuze": ("导火索", "rainbow"), "rosa": ("早露", "student"),
    "zima": ("凛冬", "student"), "istina": ("真理", "student"), "gummy": ("古米", "student"),
    "leto": ("烈夏", "student"), "absinthe": ("苦艾", "student"), "zima-alter": ("怒潮凛冬", "student"),
    "outside": ("Authored unrelated Ursus person", None),
}
CHARACTERS = {key: "char_authored_r6_" + key.replace("-", "_") for key in PEOPLE}
IDS = {key: str(index + 1) for index, key in enumerate(PEOPLE)}


def tables():
    values = original_tables(level=3)
    building, characters = values["building_data"], values["character_table"]
    building["rooms"]["CONTROL"]["maxCount"] = 1
    for phase in building["rooms"]["CONTROL"]["phases"]:
        phase["maxStationedNum"] = 5
    for key, (name, team) in PEOPLE.items():
        ident = CHARACTERS[key]
        characters[ident] = {**copy.deepcopy(characters["char_synthetic"]), "name": name,
            "teamId": team, "groupId": None, "nationId": "ursus" if team != "rainbow" else None}
        building["chars"][ident] = {**copy.deepcopy(building["chars"]["char_synthetic"]),
            "charId": ident, "maxManpower": 24 * UNIT, "buffChar": [{"buffData": []}]}
        values["charword_table"]["voiceLangDict"][ident] = copy.deepcopy(values["charword_table"]["voiceLangDict"]["char_synthetic"])
        values["charword_table"]["charDefaultTypeDict"][ident] = values["charword_table"]["charDefaultTypeDict"]["char_synthetic"]
    for ident, text in TEXT.items():
        building["buffs"][ident] = {"buffId": ident, "buffName": "Authored R6 condition", "roomType": ROOMS[ident],
            "buffCategory": "OUTPUT" if ident == FUZE else "FUNCTION", "description": text, "efficiency": 0,
            "targets": list(WORKSHOP_TYPES if ident == FROST else MANUFACTURE_TYPES if ident == FUZE else ())}
    owners = {"ash": [(R6_RECOVERY, 0), (INTELLIGENCE, 2)], "tachanka": [(R6_RECOVERY, 0), (DRINKS, 2)],
        "frost": [(R6_RECOVERY, 0), (FROST, 2)], "blitz": [(R6_RECOVERY, 0), (BLITZ, 2)],
        "fuze": [(FUZE, 2)], "iana": [(IANA, 2)], "rosa": [(STUDENT_RECOVERY, 0)]}
    for key, buffs in owners.items():
        building["chars"][CHARACTERS[key]]["buffChar"] = [{"buffData": [
            {"buffId": ident, "cond": {"phase": phase, "level": 1}}]} for ident, phase in buffs]
    return values


def data(values=None, *, identity="authored-r6-qualified-conditions"):
    values = tables() if values is None else values
    result = original_data(values, identity=identity)
    result.building_r6_conditions_catalog = R6Conditions(values["building_data"], values["character_table"],
        result.building_staff_catalog, result.building_workshop_catalog, result.building_morale_rules, data_hash=identity)
    result.building_skill_effects_catalog = SkillEffectCatalog(result.building_staff_catalog)
    result.building_manufacture_catalog = ManufactureCatalog(values["building_data"], values["item_table"]["items"],
        values["stage_table"]["stages"], data_hash=identity)
    result.building_trading_catalog = TradingCatalog(values["building_data"], values["item_table"]["items"], data_hash=identity)
    return result


def frame(control=(), *, phases=None, ap=None, operating=True, consumers=False):
    phases, ap = phases or {}, ap or {}
    rooms = {"c": {"kind": "CONTROL", "level": 3, "status": "WORKING" if operating else "STOPPED", "comfort": 0},
        "w": {"kind": "WORKSHOP", "level": 3, "status": "INSTANT", "comfort": 0}}
    workers = {IDS[key]: {"char_id": ident, "slot_id": "", "index": -1, "ap": ap.get(key, 24 * UNIT)}
        for key, ident in CHARACTERS.items()}
    workers[IDS["frost"]].update(slot_id="w", index=0)
    for index, key in enumerate(control):
        assert key != "frost"
        workers[IDS[key]].update(slot_id="c", index=index)
    if consumers:
        for key, slot, kind in (("blitz", "h", "HIRE"), ("fuze", "m", "MANUFACTURE"), ("iana", "q", "MEETING")):
            assert key not in control
            rooms[slot] = {"kind": kind, "level": 1, "status": "WORKING", "comfort": 0}
            workers[IDS[key]].update(slot_id=slot, index=0)
    qualified = {IDS[key]: {"phase": phases.get(key, 2 if PEOPLE[key][1] == "rainbow" else 0), "level": 1}
        for key in PEOPLE}
    return {"rooms": rooms, "workers": workers}, qualified
