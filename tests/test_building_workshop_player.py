"""Player crafts commit gross payment, exact AP and both outputs exactly once."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_player_fixture import UNIT, make_room

from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


def ap(person):
    return command(person.runtime, manufacture._point)[2]["workers"]["3"]["ap"]


@pytest.mark.parametrize("formula", ["build", "skill", "chip", "high"])
def test_all_material_categories_pay_exactly_and_atomically_save_primary_secondary_and_ap(
    room, formula, monkeypatch
):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    recipe = room.runtime.building_workshop_catalog.recipe(formula)
    identifiers = {value.item_id for value in recipe.costs} | {recipe.output.item_id, "secondary", "4001"}
    old = {ident: balance(room, ident) for ident in identifiers}
    before, before_ap = full(room), ap(room)
    response = process(room, formula, 2)
    assert response.status_code == 200
    data = response.json()
    assert data["results"] == {
        "id": recipe.output.item_id,
        "type": "MATERIAL",
        "count": 2 * recipe.output.count,
    }
    assert data["additional"] == [{"id": "secondary", "type": "MATERIAL", "count": 1}] * 2
    assert data["recoverCost"] == 0
    expected = dict(old)
    for value in recipe.costs:
        expected[value.item_id] -= 2 * value.count
    expected["4001"] -= 2 * recipe.gold_cost
    expected[recipe.output.item_id] += 2 * recipe.output.count
    expected["secondary"] += 2
    assert {ident: balance(room, ident) for ident in identifiers} == expected
    assert ap(room) == before_ap - 2 * recipe.ap_cost
    assert apply(before, data["playerDataDelta"]) == full(room)
    records = command(room.runtime, workshop.history)
    assert len(records) == 1 and records[0].definition["schema"] == staffed.SCHEMA
    assert records[0].definition["processing"]["ap_debit"] == {
        "numerator": 2 * recipe.ap_cost,
        "denominator": 1,
    }


def test_cached_retry_keeps_identical_results_and_never_draws_or_charges_again(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    response = process(room, times=2, key="one-plan")
    assert response.status_code == 200 and len(draws) == 4
    frozen = rows(room.runtime)

    def forbidden(upper):
        raise AssertionError("cached request must not draw again")

    monkeypatch.setattr(processing.secrets, "randbelow", forbidden)
    assert process(room, times=2, key="one-plan").json() == response.json()
    assert rows(room.runtime) == frozen and len(command(room.runtime, workshop.history)) == 1


def test_concurrent_same_key_has_one_craft_one_ap_input_and_one_random_plan(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    before = ap(room)
    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda _: process(room, key="racing-craft"), range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json() and len(draws) == 2
    assert len(command(room.runtime, workshop.history)) == 1 and ap(room) == before - 2 * UNIT


def test_gross_input_shortage_cannot_be_funded_by_primary_or_secondary_output(room, monkeypatch):
    command(room.runtime, lambda ctx: ctx.change_item("material", 2 - ctx.balance("material")))
    full(room)
    frozen, draws = rows(room.runtime), []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    response = process(room, "self")
    assert response.status_code == 400 and not draws and rows(room.runtime) == frozen


def test_output_overflow_rolls_back_payment_ap_outputs_and_both_histories(room, monkeypatch):
    command(room.runtime, lambda ctx: ctx.change_item("crafted", 2_000_000_000 - ctx.balance("crafted")))
    full(room)
    frozen = rows(room.runtime)
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    response = process(room)
    assert response.status_code == 400 and rows(room.runtime) == frozen


def test_failure_after_ap_append_rolls_back_every_table_and_same_key_can_retry(room, monkeypatch):
    full(room)
    frozen = rows(room.runtime)
    original = workshop.history
    failed = True

    def later_failure(ctx):
        if failed and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected after workshop AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", later_failure)
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, key="rollback-then-retry")
    assert rows(room.runtime) == frozen
    failed = False
    assert process(room, key="rollback-then-retry").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_first_native_workshop_assignment_adopts_v8_once_then_crafts_without_admin_step(
    tmp_path, monkeypatch
):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        before = full(person)
        body = {"roomSlotId": "function_a", "charInstIdList": [3]}
        response = post(person, "/building/assignChar", body, "first-workshop-assignment")
        assert response.status_code == 200
        assert apply(before, response.json()["playerDataDelta"]) == full(person)
        assert (
            command(person.runtime, manufacture._point)[0].definition["schema"]
            == "building-production-morale-v8"
        )
        assert ap(person) == Fraction(24 * UNIT)
        frozen = rows(person.runtime)
        assert (
            post(person, "/building/assignChar", body, "first-workshop-assignment").json() == response.json()
        )
        assert rows(person.runtime) == frozen
        assert process(person).status_code == 200


def test_account_scoped_retry_after_new_login_reuses_the_saved_plan_without_another_debit(room, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    response = process(room, key="across-logins")
    assert response.status_code == 200
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name="Doctor")["secret"]
    before, before_ap = balance(room, "material"), ap(room)
    count = len(command(room.runtime, workshop.history))

    def forbidden(upper):
        raise AssertionError("new login must not reroll an account-scoped saved result")

    monkeypatch.setattr(processing.secrets, "randbelow", forbidden)
    assert process(room, key="across-logins").json() == response.json()
    assert balance(room, "material") == before and ap(room) == before_ap
    assert len(command(room.runtime, workshop.history)) == count == 1


def test_same_key_cannot_be_reused_for_a_different_batch_intent(room, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    assert process(room, times=1, key="bound-intent").status_code == 200
    full(room)
    frozen = rows(room.runtime)

    def forbidden(upper):
        raise AssertionError("conflicting request intent must not draw a second plan")

    monkeypatch.setattr(processing.secrets, "randbelow", forbidden)
    assert process(room, times=3, key="bound-intent").status_code == 409
    assert rows(room.runtime) == frozen
