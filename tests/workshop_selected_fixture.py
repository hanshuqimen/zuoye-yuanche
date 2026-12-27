"""Authored selected materials on existing v8 production, with explicit AP and stock."""

from natural_building_fixture import command
from test_friend_relations import post
from workshop_player_fixture import UNIT
from workshop_player_fixture import make_room as player_room
from workshop_player_fixture import tables as player_tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.gamedata.building_workshop_selection import TEXT

CRYSTAL, IRON = "workshop_formula_cost5[000]", "workshop_formula_cost5[100]"


def tables(*, rule=CRYSTAL, selected_level=1):
    values = player_tables()
    items, building = values["item_table"]["items"], values["building_data"]
    items["authored-noncraftable"] = {
        "itemId": "authored-noncraftable", "itemType": "MATERIAL", "name": "晶体元件", "buildingProductList": [],
    }
    for ident, name, formula, cost in (
        ("crafted", "晶体电路", "build", 4), ("high", "晶体电子单元", "high", 8),
        ("skill_result", "异铁组", "skill", 2),
    ):
        items[ident].update(name=name, buildingProductList=[{"roomType": "WORKSHOP", "formulaId": formula}])
        building["workshopFormulas"][formula].update(formulaType="F_EVOLVE", buffType="W_EVOLVE", apCost=cost * UNIT)
    for ident in (CRYSTAL, IRON):
        add_buff(values, ident, "Authored selector placeholder", scope="精英材料")
        building["buffs"][ident]["description"] = TEXT[ident]
    building["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": rule, "cond": {"phase": 0, "level": selected_level}}],
    })
    return values


def make_room(tmp_path, *, rule=CRYSTAL, selected_level=1, adopted=True, selection=False, staffed=True, ap=24 * UNIT, values=None):
    values = tables(rule=rule, selected_level=selected_level) if values is None else values
    for person in player_room(tmp_path, values=values, adopted=adopted, staffed=False, ap=ap):
        if selection:
            command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Explicit authored selected-material source", selection=True))
        if staffed:
            response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "selected-fixture-assign")
            assert response.status_code == 200
        yield person
