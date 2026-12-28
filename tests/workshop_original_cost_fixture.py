"""Authored original costs and phase-equivalent level boundaries; no official resources."""

from test_friend_relations import post
from workshop_outcome_fixture import UNIT as UNIT
from workshop_outcome_fixture import data as outcome_data
from workshop_outcome_fixture import frame as frame
from workshop_outcome_fixture import make_room as outcome_room
from workshop_outcome_fixture import tables as outcome_tables
from workshop_processing_fixture import add_buff

from terralocal.server.gamedata.building_workshop_original_cost import RULE, TEXT, OriginalCostCatalog


def tables(*, level=1):
    values = outcome_tables(rule=None)
    add_buff(values, "authored-base-probability", "副产品的产出概率提升50%")
    add_buff(values, RULE, "Authored original cost placeholder", scope="精英材料")
    building = values["building_data"]
    building["buffs"][RULE]["description"] = TEXT
    building["chars"]["char_staff_third"]["buffChar"] = [
        {"buffData": [{"buffId": "authored-base-probability", "cond": {"phase": 0, "level": 1}}]},
        {"buffData": [{"buffId": RULE, "cond": {"phase": 0, "level": level}}]},
    ]
    return values


def data(values=None, *, identity="authored-workshop-original-cost"):
    values = tables() if values is None else values
    result = outcome_data(values, identity=identity)
    result.building_workshop_original_cost_catalog = OriginalCostCatalog(values["building_data"],
        result.building_workshop_catalog, result.building_staff_catalog, data_hash=identity)
    return result


def make_room(tmp_path, *, values=None, level=1, adopted=True, staffed=True, ap=24 * UNIT):
    values = tables(level=level) if values is None else values
    for person in outcome_room(tmp_path, values=values, adopted=adopted, staffed=False, ap=ap):
        if staffed:
            response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "original-cost-fixture-assign")
            assert response.status_code == 200
        yield person
