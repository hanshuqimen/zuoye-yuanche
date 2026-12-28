"""Authored dorm populations, exact AP and named companion; no official resources."""

import copy
from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, qualify, start
from test_friend_relations import post
from workshop_family_fixture import data as family_data
from workshop_family_fixture import tables as family_tables
from workshop_player_fixture import UNIT
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.gamedata.building_workshop_environment import TEXT, EnvironmentCatalog
from terralocal.server.main import create_game_app

COST = "workshop_formula_cost&dorm[000]"
DORM4, DORM12, DORM20 = ("workshop_formula_dorm[000]", "workshop_formula_dorm[002]", "workshop_formula_dorm[001]")
COMPANION = "workshop_proc_probability&ext[001]"


def tables(*, rule=DORM4, second=None, level=1):
    values = family_tables(rule=None)
    building, characters = values["building_data"], values["character_table"]
    building["rooms"]["DORMITORY"]["maxCount"] = 4
    for phase in building["rooms"]["DORMITORY"]["phases"]:
        phase["maxStationedNum"] = 5
        condition = building["roomUnlockConds"][phase["unlockCondId"]]["number"]
        for number in (3, 4):
            condition[str(number)] = copy.deepcopy(condition["2"])
    building["chars"]["char_other"]["maxManpower"] = 24 * UNIT
    characters["char_other"]["name"] = "白铁"
    for index in range(1, 20):
        ident = f"char_authored_dorm_{index}"
        characters[ident] = {**copy.deepcopy(characters["char_other"]), "name": f"Authored dorm person {index}"}
        building["chars"][ident] = {**copy.deepcopy(building["chars"]["char_other"]), "charId": ident,
            "buffChar": [{"buffData": []}]}
        values["charword_table"]["voiceLangDict"][ident] = copy.deepcopy(values["charword_table"]["voiceLangDict"]["char_other"])
        values["charword_table"]["charDefaultTypeDict"][ident] = values["charword_table"]["charDefaultTypeDict"]["char_other"]
    for ident in TEXT:
        add_buff(values, ident, "Authored environment placeholder", scope="任意类材料" if ident == COMPANION else "精英材料")
        building["buffs"][ident]["description"] = TEXT[ident]
    building["chars"]["char_staff_third"]["buffChar"] = [
        {"buffData": [{"buffId": ident, "cond": {"phase": 0, "level": level}}]}
        for ident in (rule, second) if ident is not None]
    return values


def data(values=None, *, identity="authored-workshop-environment"):
    values = tables() if values is None else values
    result = family_data(values, identity=identity)
    result.building_workshop_environment_catalog = EnvironmentCatalog(values["building_data"], values["character_table"],
        result.building_workshop_catalog, result.building_staff_catalog, result.building_morale_rules, data_hash=identity)
    return result


def frame(dorm_ap=(), *, companion=True, outside_ap=None):
    rooms = {"w": {"kind": "WORKSHOP", "level": 3, "status": "INSTANT", "comfort": 0}}
    workers = {"3": {"char_id": "char_staff_third", "slot_id": "w", "index": 0, "ap": 24 * UNIT}}
    for index, value in enumerate(dorm_ap):
        slot = f"dorm-{index // 5}"
        rooms[slot] = {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0}
        char = "char_other" if index == 0 and companion else f"char_authored_dorm_{index or 19}"
        workers[str(100 + index)] = {"char_id": char, "slot_id": slot, "index": index % 5, "ap": value}
    if outside_ap is not None:
        workers["1"] = {"char_id": "char_synthetic", "slot_id": "", "index": -1, "ap": outside_ap}
    return {"rooms": rooms, "workers": workers}


def make_room(tmp_path, *, values=None, rule=DORM4, second=None, level=1, dorm_ap=(0,),
        adopted=True, environment=False, staffed=True, ap=24 * UNIT):
    values = tables(rule=rule, second=second, level=level) if values is None else values
    assert len(dorm_ap) <= 10
    runtime = start(tmp_path, values)
    qualify(runtime, stage="main_00-02", stars=3)
    qualify(runtime, stage="main_00-11", stars=2)
    population = []

    def prepare(ctx):
        for index, value in enumerate(dorm_ap):
            op = ctx.operator(2) if index == 0 else ctx.acquire_operator(f"char_authored_dorm_{index}")[0]
            population.append((op.id, value))
        placements = {
            "central": {"room_id": "CONTROL", "level": 3},
            "output_a": {"room_id": "POWER", "level": 3},
            "function_a": {"room_id": "WORKSHOP", "level": 3},
            "function_b": {"room_id": "HIRE", "level": 1},
            "output_b": {"room_id": "MANUFACTURE", "level": 1},
            "output_c": {"room_id": "TRADING", "level": 1},
            "dorm_a": {"room_id": "DORMITORY", "level": 1},
            "dorm_b": {"room_id": "DORMITORY", "level": 1},
        }
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason="Authored environment rooms and ten-worker population, not natural construction")
        staffing.assign(ctx, "function_b", [1])
        for index, slot in enumerate(("dorm_a", "dorm_b")):
            staffing.assign(ctx, slot, [ident for ident, _ in population[index * 5:index * 5 + 5]])
        balances = {"1": 1000, "2": 2000, "3": ap, **{str(ident): value for ident, value in population}}
        statuses = {slot: "REST" if value["room_id"] == "DORMITORY" else "INSTANT" if value["room_id"] == "WORKSHOP"
            else "STOPPED" if value["room_id"] in {"MANUFACTURE", "TRADING"} else "WORKING"
            for slot, value in placements.items()}
        morale.prepare(ctx, balances, statuses, reason="Explicit authored AP and environmental eligibility")
        manufacture.adopt(ctx, reason="Existing manufacture")
        trading.adopt(ctx, {"output_c": {"strategy": "O_GOLD", "enabled": True}}, reason="Existing trade")
        manufacture.plan(ctx, "output_b", "made-gold", 10)
        office.adopt(ctx, reason="Existing power and office")
        if adopted:
            adoption.adopt(ctx, reason="Explicit old workshop consumer")
        if environment:
            adoption.adopt(ctx, reason="Explicit authored environment consumer", environment=True)
        for ident in ("material", "book", "token", "crafted"):
            ctx.change_item(ident, 100 - ctx.balance(ident))
        ctx.change_item("4001", 10000 - ctx.balance("4001"))

    command(runtime, prepare)
    with TestClient(create_game_app(runtime)) as client:
        person = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1, dorm_workers=population)
        if staffed:
            response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "environment-fixture-assign")
            assert response.status_code == 200
        yield person
    runtime.database.close()
