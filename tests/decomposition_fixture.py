"""Authored furniture payouts and explicit owned inventory, never official fixtures."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, start
from test_building_diy import A, B, C
from workshop_fixture import tables as material_tables

from terralocal.server.domain import building_construction as construction
from terralocal.server.main import create_game_app

PARTS = "3401"


def add_decomposition(values):
    values["item_table"]["items"][PARTS] = {
        "itemId": PARTS, "name": "Authored furniture parts", "itemType": "MATERIAL",
    }
    for ident, row in values["building_data"]["customData"]["furnitures"].items():
        row.update(
            canBeDestroy=ident != B, processedProductId=PARTS,
            processedProductCount={A: 7, B: 0, C: 198}[ident],
            processedByProductPercentage=0, processedByProductGroup=[],
        )
    return values


def tables():
    return add_decomposition(material_tables())


def make_room(tmp_path, *, values=None, legacy_dorm=False, workshop=True):
    runtime = start(tmp_path, tables() if values is None else values)

    def prepare(ctx):
        construction.prepare(
            ctx, list(runtime.construction_catalog.slot_ids),
            {
                "central": {"room_id": "CONTROL", "level": 3},
                "output_a": {"room_id": "POWER", "level": 3},
                **({"function_a": {"room_id": "WORKSHOP", "level": 1}} if workshop else {}),
                **({"dorm_a": {"room_id": "DORMITORY", "level": 1}} if legacy_dorm else {}),
            },
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason="Explicit authored furniture inventory and room QA",
        )
        for ident, amount in ((A, 6), (B, 10), (C, 3), (PARTS, 10), ("4001", 10000), ("material", 100)):
            ctx.change_item(ident, amount - ctx.balance(ident))

    command(runtime, prepare)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1)
    runtime.database.close()


def process(person, ident=A, times=1, key="furniture-process"):
    return person.client.post(
        "/building/workshopDecomposition", json={"furniId": ident, "times": times},
        headers={"secret": person.token, "idempotency-key": key},
    )
