"""Authored complete material families and explicit balances; not official table copies."""

import copy
from types import SimpleNamespace

from natural_building_fixture import command
from test_friend_relations import post
from workshop_player_fixture import UNIT
from workshop_player_fixture import make_room as player_room
from workshop_processing_fixture import add_buff
from workshop_selected_fixture import CRYSTAL as CRYSTAL
from workshop_selected_fixture import tables as selected_tables

from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.building_workshop_family import REGISTERED, TEXT, FamilyCatalog
from terralocal.server.gamedata.building_workshop_selection import SelectionCatalog
from terralocal.server.gamedata.building_workshop_skills import WorkshopSkills

CRYSTAL_FAMILY, IRON_FAMILY = "workshop_formula_device[070]", "workshop_formula_device[021]"
NONCRAFTABLE = {"破损装置", "异铁碎片", "酯原料", "源岩", "双酮", "晶体元件"}


def tables(*, rule=CRYSTAL_FAMILY, family_level=1, cost_rule=None, cost_level=1):
    values = selected_tables()
    items, building = values["item_table"]["items"], values["building_data"]
    for index, name in enumerate(sorted({name for names in REGISTERED.values() for name in names})):
        if any(value.get("name") == name for value in items.values()):
            continue
        ident = f"authored-family-item-{index}"
        items[ident] = {"itemId": ident, "itemType": "MATERIAL", "name": name, "buildingProductList": []}
        if name in NONCRAFTABLE:
            continue
        formula = f"authored-family-formula-{index}"
        building["workshopFormulas"][formula] = {
            **copy.deepcopy(building["workshopFormulas"]["build"]),
            "formulaId": formula, "itemId": ident, "apCost": 2 * UNIT, "requireStages": [],
        }
        items[ident]["buildingProductList"] = [{"roomType": "WORKSHOP", "formulaId": formula}]
    for ident in REGISTERED:
        add_buff(values, ident, "Authored family placeholder", scope="精英材料")
        building["buffs"][ident]["description"] = TEXT[ident]
    groups = []
    for ident, level in ((cost_rule, cost_level), (rule, family_level)):
        if ident is not None:
            groups.append({"buffData": [{"buffId": ident, "cond": {"phase": 0, "level": level}}]})
    building["chars"]["char_staff_third"]["buffChar"] = groups
    return values


def data(values=None, *, identity="authored-material-probability"):
    values = tables() if values is None else values
    building = values["building_data"]
    staff = StaffCatalog(building, values["character_table"], data_hash=identity)
    workshop = WorkshopCatalog(building, values["item_table"]["items"], values["stage_table"]["stages"], data_hash=identity)
    return SimpleNamespace(
        building_staff_catalog=staff, building_workshop_catalog=workshop,
        building_workshop_skill_catalog=WorkshopSkills(staff, workshop),
        building_workshop_selection_catalog=SelectionCatalog(building, values["item_table"]["items"], workshop, data_hash=identity),
        building_workshop_family_catalog=FamilyCatalog(building, values["item_table"]["items"], workshop, data_hash=identity),
        building_morale_rules=MoraleRules(building, staff),
    )


def frame(ap=24 * UNIT):
    return {"rooms": {"w": {"kind": "WORKSHOP", "level": 3, "status": "INSTANT", "comfort": 0}},
        "workers": {"3": {"char_id": "char_staff_third", "slot_id": "w", "index": 0, "ap": ap}}}


def make_room(tmp_path, *, values=None, rule=CRYSTAL_FAMILY, family_level=1, cost_rule=None,
        cost_level=1, adopted=True, family_adopted=False, selection=False, staffed=True, ap=24 * UNIT):
    values = tables(rule=rule, family_level=family_level, cost_rule=cost_rule, cost_level=cost_level) if values is None else values
    for person in player_room(tmp_path, values=values, adopted=adopted, staffed=False, ap=ap):
        if selection:
            command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Authored cost selection boundary", selection=True))
        if family_adopted:
            command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Authored material probability boundary", family=True))
        if staffed:
            result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "family-fixture-assign")
            assert result.status_code == 200
        yield person
