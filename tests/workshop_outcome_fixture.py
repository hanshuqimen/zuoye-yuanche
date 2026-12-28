"""Authored mixed-quality byproducts with exact semantic target names, not official resources."""

from natural_building_fixture import command
from workshop_environment_fixture import UNIT as UNIT
from workshop_environment_fixture import data as environment_data
from workshop_environment_fixture import frame as frame
from workshop_environment_fixture import make_room as environment_room
from workshop_environment_fixture import tables as environment_tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.gamedata.building_workshop_outcome import TARGETS, TEXT, OutcomeCatalog

POLY, IRON, ROCK = tuple(TARGETS)


def tables(*, rule=POLY, level=1, second=None):
    values = environment_tables(rule=None)
    building, items = values["building_data"], values["item_table"]["items"]
    building["workshopFormulas"]["self"].update(formulaType="F_BUILDING", buffType="W_BUILDING")
    for item in items.values():
        if item["itemType"] == "MATERIAL":
            item["rarity"] = "TIER_2"
    for item in items.values():
        if item.get("name") in TARGETS.values():
            item["rarity"] = "TIER_3"
    items["secondary"]["rarity"], items["crafted"]["rarity"] = "TIER_3", "TIER_4"
    for recipe in building["workshopFormulas"].values():
        recipe["extraOutcomeGroup"] = [
            {"itemId": "secondary", "itemCount": 1, "weight": 2},
            {"itemId": "material", "itemCount": 2, "weight": 3},
            {"itemId": "crafted", "itemCount": 1, "weight": 2},
        ]
    for ident in TARGETS:
        add_buff(values, ident, "Authored outcome placeholder", scope="精英材料")
        building["buffs"][ident]["description"] = TEXT[ident]
    building["chars"]["char_staff_third"]["buffChar"] = [
        {"buffData": [{"buffId": ident, "cond": {"phase": 0, "level": level}}]}
        for ident in (rule, second) if ident is not None]
    return values


def target(values, rule):
    return next(ident for ident, item in values["item_table"]["items"].items() if item.get("name") == TARGETS[rule])


def data(values=None, *, identity="authored-workshop-outcome"):
    values = tables() if values is None else values
    result = environment_data(values, identity=identity)
    result.building_workshop_outcome_catalog = OutcomeCatalog(values["building_data"], values["item_table"]["items"],
        result.building_workshop_catalog, result.building_staff_catalog, data_hash=identity)
    return result


def make_room(tmp_path, *, values=None, rule=POLY, level=1, adopted=True, outcome=False, staffed=True, ap=24 * UNIT):
    values = tables(rule=rule, level=level) if values is None else values
    for person in environment_room(tmp_path, values=values, dorm_ap=(), adopted=adopted, staffed=False, ap=ap):
        if outcome:
            command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Explicit authored specified outcome source", outcome=True))
        if staffed:
            from test_friend_relations import post

            response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "outcome-fixture-assign")
            assert response.status_code == 200
        yield person
