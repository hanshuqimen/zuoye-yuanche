"""Authored material recipes and explicit room/balance QA, not official data."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, start
from natural_building_fixture import tables as base_tables

from terralocal.server.domain import building_construction as construction
from terralocal.server.main import create_game_app


def tables():
    values = base_tables()
    items, building = values["item_table"]["items"], values["building_data"]
    for ident in ("crafted", "skill_result", "chip_result", "high", "secondary"):
        items[ident] = {"itemId": ident, "itemType": "MATERIAL", "name": "Authored " + ident}
    building["workshopData"] = {"phases": [{"manpowerFactor": n} for n in (1, 2.5, 3)]}

    def recipe(ident, kind, output, costs, *, level=1, count=1, gold=7, stages=None):
        return {
            "formulaId": ident,
            "formulaType": "F_" + kind,
            "buffType": "W_" + kind,
            "itemId": output,
            "count": count,
            "costs": [{"id": item, "type": "MATERIAL", "count": n} for item, n in costs],
            "goldCost": gold,
            "apCost": 19,
            "rarity": 1,
            "sortId": 1,
            "requireRooms": [{"roomId": "WORKSHOP", "roomLevel": level, "roomCount": 1}],
            "requireStages": stages or [],
            "extraOutcomeRate": 0.1,
            "extraOutcomeGroup": [{"itemId": "secondary", "itemCount": 1, "weight": 1}],
        }

    building["workshopFormulas"] = {
        "build": recipe("build", "BUILDING", "crafted", [("material", 2)]),
        "skill": recipe("skill", "SKILL", "skill_result", [("book", 3)], count=2, gold=0),
        "chip": recipe("chip", "ASC", "chip_result", [("token", 3)], level=2, count=2, gold=0),
        "high": recipe(
            "high",
            "EVOLVE",
            "high",
            [("material", 1), ("crafted", 2)],
            level=3,
            stages=[{"stageId": "main_00-11", "rank": 2}],
        ),
        "self": recipe("self", "EVOLVE", "material", [("material", 3)], count=2, gold=0),
    }
    return values


def prepare(runtime, *, account=1, level=3, materials=100, gold=10000):
    def action(ctx):
        construction.prepare(
            ctx,
            list(runtime.construction_catalog.slot_ids),
            {
                "central": {"room_id": "CONTROL", "level": 3},
                "output_a": {"room_id": "POWER", "level": 3},
                "function_a": {"room_id": "WORKSHOP", "level": level},
            },
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason="Explicit authored workshop rooms, not a natural construction playthrough",
        )
        for ident in ("material", "book", "token", "crafted"):
            ctx.change_item(ident, materials - ctx.balance(ident))
        ctx.change_item("4001", gold - ctx.balance("4001"))

    command(runtime, action, account)


def make_room(tmp_path, *, values=None, level=3, materials=100, gold=10000):
    runtime = start(tmp_path, tables() if values is None else values)
    prepare(runtime, level=level, materials=materials, gold=gold)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1)
    runtime.database.close()
