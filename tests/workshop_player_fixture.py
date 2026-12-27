"""Authored staffed material transaction world; explicit balances and prerequisites."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, qualify
from workshop_consumer_fixture import make_runtime
from workshop_consumer_fixture import tables as consumer_tables

from terralocal.server.main import create_game_app

UNIT = 3600


def tables():
    values = consumer_tables()
    building = values["building_data"]
    building["chars"]["char_staff_third"]["maxManpower"] = 24 * UNIT
    for ident, cost in [("build", 2), ("skill", 1), ("chip", 2), ("high", 4), ("self", 2)]:
        recipe = building["workshopFormulas"][ident]
        recipe["apCost"] = cost * UNIT
        recipe["extraOutcomeGroup"] = [
            {"itemId": "secondary", "itemCount": 1, "weight": 2},
            {"itemId": "material", "itemCount": 2, "weight": 3},
        ]
    return values


def make_room(tmp_path, *, values=None, adopted=True, staffed=True, ap=24 * UNIT, level=3, meeting=False):
    runtime = make_runtime(
        tmp_path,
        values=tables() if values is None else values,
        adopted=adopted,
        staffed=staffed,
        workshop_level=level,
        meeting=meeting,
        balances={"1": 1000, "2": 2000, "3": ap},
    )
    qualify(runtime, stage="main_00-11", stars=2)

    def fund(ctx):
        for ident in ("material", "book", "token", "crafted"):
            ctx.change_item(ident, 100 - ctx.balance(ident))
        ctx.change_item("4001", 10000 - ctx.balance("4001"))

    command(runtime, fund)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1)
    runtime.database.close()
