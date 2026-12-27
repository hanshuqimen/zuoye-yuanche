"""Furniture processing, occupied stock, atomic retries and historical replay."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from decomposition_fixture import PARTS, A, B, C, add_decomposition, make_room, process, tables
from natural_building_fixture import command
from test_building_construction_transactions import construct
from test_building_diy import save, solution
from test_building_workshop import balance
from test_building_workshop import process as material_process
from test_building_workshop_player import ap
from test_friend_relations import full
from test_social_shop import rows
from workshop_player_fixture import make_room as make_staffed
from workshop_player_fixture import tables as staffed_tables

from terralocal.server.domain import accounts
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


@pytest.mark.parametrize("ident,times,amount", [(A, 1, 7), (A, 3, 21), (C, 2, 396)])
def test_exact_catalog_payout_full_delta_and_no_material_synthesis_response_fields(room, ident, times, amount):
    before, owned, parts, gold = full(room), balance(room, ident), balance(room, PARTS), balance(room, "4001")
    response = process(room, ident, times)
    assert response.status_code == 200
    result = response.json()
    assert result["results"] == {"id": PARTS, "type": "MATERIAL", "count": amount}
    assert "additional" not in result and "recoverCost" not in result
    assert balance(room, ident) == owned - times and balance(room, PARTS) == parts + amount
    assert balance(room, "4001") == gold
    assert apply(before, result["playerDataDelta"]) == full(room)
    assert len(command(room.runtime, workshop.history)) == 1


def test_last_unused_copy_can_be_decomposed_without_an_invented_keep_one_parameter(room):
    assert process(room, times=balance(room, A)).status_code == 200
    assert balance(room, A) == 0


def test_two_dorm_reservations_and_later_unplacement_allow_zero_stock_without_breaking_old_receipts(room):
    runtime = room.runtime
    construct(runtime, "dorm_a", "DORMITORY")
    construct(runtime, "dorm_b", "DORMITORY")
    command(runtime, lambda ctx: ctx.change_item(A, 4 - ctx.balance(A)))
    full(room)
    frozen = rows(runtime)
    assert process(room, key="occupied").status_code == 409 and rows(runtime) == frozen
    command(runtime, lambda ctx: ctx.change_item(A, 1))
    assert process(room, key="one-idle").status_code == 200
    first = command(runtime, workshop.history)[0]
    assert first.definition["in_use_before"] == 4 and balance(room, A) == 4
    save(runtime, solution(), slot="dorm_a", key="unplace-first")
    save(runtime, solution(), slot="dorm_b", key="unplace-second")
    assert process(room, times=4, key="now-all-idle").status_code == 200
    assert balance(room, A) == 0 and len(command(runtime, workshop.history)) == 2
    user, frozen = full(room), rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert rows(cold) == frozen
        assert cold.sync(room.token)["user"] == user
        assert rows(cold) == frozen
    finally:
        cold.database.close()


def test_cached_and_concurrent_same_intent_have_one_inventory_change_and_receipt(room):
    full(room)
    before = balance(room, A)
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(lambda _: process(room, key="same-furniture"), range(2)))
    assert [reply.status_code for reply in replies] == [200, 200]
    assert replies[0].json() == replies[1].json()
    frozen = rows(room.runtime)
    assert process(room, key="same-furniture").json() == replies[0].json()
    assert balance(room, A) == before - 1 and rows(room.runtime) == frozen
    assert len(command(room.runtime, workshop.history)) == 1


def test_relogin_reuses_account_intent_and_different_batch_cannot_reuse_it(room):
    original = process(room, key="relogin")
    assert original.status_code == 200
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name="Doctor")["secret"]
    full(room)
    frozen = rows(room.runtime)
    assert process(room, key="relogin").json() == original.json()
    assert process(room, times=2, key="relogin").status_code == 409
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize("ident,times,status", [(B, 1, 409), ("unknown-furniture", 1, 404), (A, 100, 409)])
def test_unknown_forbidden_and_short_stock_fail_without_mutation(room, ident, times, status):
    full(room)
    frozen = rows(room.runtime)
    assert process(room, ident, times).status_code == status
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize("times", [True, "1", 1.0, 0, -1, 2_147_483_648])
def test_strict_client_times_are_rejected_before_mutation(room, times):
    full(room)
    frozen = rows(room.runtime)
    assert process(room, times=times).status_code == 422
    assert rows(room.runtime) == frozen


def test_furniture_request_does_not_accept_material_formula_or_keep_one_fields(room):
    full(room)
    frozen = rows(room.runtime)
    response = room.client.post(
        "/building/workshopDecomposition", json={"formulaId": A, "times": 1, "keepOne": True},
        headers={"secret": room.token, "idempotency-key": "wrong-contract"},
    )
    assert response.status_code == 422 and rows(room.runtime) == frozen


def test_overflow_and_post_inventory_fault_roll_back_all_tables_and_allow_same_key_retry(room, monkeypatch):
    runtime = room.runtime
    command(runtime, lambda ctx: ctx.change_item(PARTS, 2_000_000_000 - ctx.balance(PARTS)))
    full(room)
    frozen = rows(runtime)
    assert process(room, key="overflow").status_code == 400 and rows(runtime) == frozen
    command(runtime, lambda ctx: ctx.change_item(PARTS, -100))
    full(room)
    frozen, original, fail = rows(runtime), workshop.history, True

    def injected(ctx):
        if fail and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected after furniture inventory and receipt writes")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", injected)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, key="fault-then-retry")
    assert rows(runtime) == frozen
    fail = False
    assert process(room, key="fault-then-retry").status_code == 200
    assert len(command(runtime, workshop.history)) == 1


def test_untracked_legacy_dorm_is_not_assumed_empty(tmp_path):
    for person in make_room(tmp_path, legacy_dorm=True):
        full(person)
        frozen = rows(person.runtime)
        response = process(person)
        assert response.status_code == 501 and rows(person.runtime) == frozen
        save(person.runtime, solution(), key="explicit-legacy-layout")
        assert process(person, key="after-explicit-layout").status_code == 200


def test_completed_workshop_is_required(tmp_path):
    for person in make_room(tmp_path, workshop=False):
        full(person)
        frozen = rows(person.runtime)
        assert process(person).status_code == 409 and rows(person.runtime) == frozen


def test_declared_future_byproduct_is_explicitly_unavailable(tmp_path):
    values = tables()
    values["building_data"]["customData"]["furnitures"][A]["processedByProductPercentage"] = 1
    for person in make_room(tmp_path, values=values):
        full(person)
        frozen = rows(person.runtime)
        assert process(person).status_code == 501 and rows(person.runtime) == frozen


def test_staffed_materials_and_furniture_share_chronology_but_furniture_costs_no_ap_or_gold(tmp_path, monkeypatch):
    from terralocal.server.domain import building_workshop_processing as processing

    for person in make_staffed(tmp_path, values=add_decomposition(staffed_tables())):
        command(person.runtime, lambda ctx: ctx.change_item(A, 3))
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        assert material_process(person, "build", key="before-furniture").status_code == 200
        before, before_ap, gold = full(person), ap(person), balance(person, "4001")
        response = process(person, key="staffed-furniture")
        assert response.status_code == 200 and apply(before, response.json()["playerDataDelta"]) == full(person)
        assert ap(person) == before_ap and balance(person, "4001") == gold
        assert material_process(person, "skill", key="after-furniture").status_code == 200
        records = command(person.runtime, workshop.history)
        assert [row.definition["mode"] for row in records] == ["STAFFED", "DECOMPOSITION", "STAFFED"]
        saved, frozen = full(person), rows(person.runtime)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime.data._accepted_snapshot)
        try:
            assert cold.sync(person.token)["user"] == saved and rows(cold) == frozen
        finally:
            cold.database.close()


def test_admin_inspection_requires_session_reports_reservations_and_receipts_without_writing(room):
    from fastapi.testclient import TestClient

    from terralocal.admin.app import create_admin_app

    construct(room.runtime, "dorm_a", "DORMITORY")
    assert process(room).status_code == 200
    full(room)
    frozen = rows(room.runtime)
    with TestClient(create_admin_app(room.runtime), base_url="http://127.0.0.1:8080") as admin:
        path = "/api/accounts/1/construction/decomposition"
        assert admin.get(path).status_code == 401
        assert admin.get("/api/session").status_code == 200
        response = admin.get(path)
        assert response.status_code == 200
        value = response.json()
        assert value["roomReady"] and value["reservationsVerified"]
        assert value["furnitureRecords"] == 3 and value["supportedFurniture"] == 2
        assert value["forbiddenFurniture"] == 1 and value["nativeAcceptanceVerified"] is False
        stock = next(item for item in value["stock"] if item["furniId"] == A)
        assert stock["owned"] == 7 and stock["inUse"] == 2 and stock["idle"] == 5
        assert len(value["receipts"]) == 1 and value["receipts"][0]["times"] == 1
    assert rows(room.runtime) == frozen


def test_admin_inspection_does_not_invent_free_stock_for_an_untracked_legacy_dorm(tmp_path):
    from terralocal.server.domain import building_decomposition as decomposition

    for person in make_room(tmp_path, legacy_dorm=True):
        frozen = rows(person.runtime)
        value = command(person.runtime, decomposition.inspect)
        assert value["reservationsVerified"] is False
        assert all(item["idle"] is None and item["inUse"] is None and not item["canProcess"] for item in value["stock"])
        assert rows(person.runtime) == frozen
