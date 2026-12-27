"""Player material transactions on authored sources; no native UI claim."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from natural_building_fixture import command, qualify
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_fixture import make_room, tables

from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


def process(person, formula="build", times=1, key="craft"):
    return post(person, "/building/workshopSynthesis", {"formulaId": formula, "times": times}, key)


def balance(person, ident):
    return command(person.runtime, lambda ctx: ctx.balance(ident))


@pytest.mark.parametrize("formula", ["build", "skill", "chip", "high"])
def test_material_categories_debit_exact_gross_inputs_and_credit_main_output_without_worker_or_ap(
    room, formula
):
    qualify(room.runtime, stage="main_00-11", stars=2)
    recipe = room.runtime.building_workshop_catalog.recipe(formula)
    identifiers = {v.item_id for v in recipe.costs} | {recipe.output.item_id, "4001"}
    old = {ident: balance(room, ident) for ident in identifiers}
    before, frozen = full(room), rows(room.runtime)
    response = process(room, formula, 2)
    assert response.status_code == 200
    result = response.json()
    assert result["results"] == {
        "id": recipe.output.item_id,
        "type": "MATERIAL",
        "count": recipe.output.count * 2,
    }
    assert result["additional"] == [] and result["recoverCost"] == 0
    expected = dict(old)
    for value in recipe.costs:
        expected[value.item_id] -= value.count * 2
    expected["4001"] -= recipe.gold_cost * 2
    expected[recipe.output.item_id] += recipe.output.count * 2
    assert {ident: balance(room, ident) for ident in identifiers} == expected
    assert apply(before, result["playerDataDelta"]) == full(room)
    saved = command(room.runtime, workshop.history)
    assert len(saved) == 1 and saved[0].times == 2 and saved[0].definition["mode"] == "UNSTAFFED"
    after = rows(room.runtime)
    for table in (
        "building_staff_versions",
        "building_morale_versions",
        "building_morale_cursors",
        "operators",
    ):
        assert after[table] == frozen[table]
    frozen = rows(room.runtime)
    assert process(room, formula, 2).json() == result and rows(room.runtime) == frozen
    assert process(room, formula, 3).status_code == 409 and rows(room.runtime) == frozen
    assert process(room, formula, 1, "new-intent").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 2


@pytest.mark.parametrize(
    "body",
    [
        {"formulaId": "build", "times": 0},
        {"formulaId": "build", "times": True},
        {"formulaId": "build", "times": "1"},
        {"formulaId": 1, "times": 1},
        {"formulaId": "build", "count": 1},
        {"formulaId": "build", "times": 1, "additional": ["secondary"]},
        {"furniId": "build", "times": 1},
    ],
)
def test_native_request_rejects_coercion_aliases_and_client_chosen_rewards(room, body):
    frozen = rows(room.runtime)
    assert post(room, "/building/workshopSynthesis", body, "invalid").status_code == 422
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize("case", ["material", "gold", "output-overflow", "gross-self-input"])
def test_failure_never_spends_materials_gold_or_adds_receipts(room, case):
    ident, target = {
        "material": ("material", 1),
        "gold": ("4001", 6),
        "output-overflow": ("crafted", 2_000_000_000),
        "gross-self-input": ("material", 2),
    }[case]
    command(room.runtime, lambda ctx: ctx.change_item(ident, target - ctx.balance(ident)))
    frozen = rows(room.runtime)
    assert process(room, "self" if case == "gross-self-input" else "build").status_code == 400
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize(
    "stars,clears,allowed", [(0, 0, False), (1, 1, False), (2, 0, False), (2, 1, True), (3, 1, True)]
)
def test_extra_stage_requirement_is_saved_two_star_clear_not_merely_an_unlocked_stage(
    room, stars, clears, allowed
):
    qualify(room.runtime, stage="main_00-11", stars=stars, clears=clears)
    frozen = rows(room.runtime)
    result = process(room, "high")
    assert result.status_code == (200 if allowed else 409)
    if not allowed:
        assert rows(room.runtime) == frozen


def test_completed_current_workshop_level_is_required(tmp_path):
    for room in make_room(tmp_path, level=1):
        frozen = rows(room.runtime)
        assert process(room, "chip").status_code == 409 and rows(room.runtime) == frozen
        assert process(room, "unknown").status_code == 404 and rows(room.runtime) == frozen


def test_staffed_workshop_is_not_silently_treated_as_empty_or_paid_without_its_skill_consumer(room):
    command(room.runtime, lambda ctx: staffing.assign(ctx, "function_a", [1]))
    frozen = rows(room.runtime)
    assert process(room).status_code == 501 and rows(room.runtime) == frozen


def test_failure_after_complete_craft_rolls_back_all_tables(room, monkeypatch):
    original = workshop.synthesize

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError("INJECTED_WORKSHOP_FAILURE", "Injected craft rollback", 409)

    monkeypatch.setattr(workshop, "synthesize", fail)
    user, frozen = full(room), rows(room.runtime)
    assert process(room).status_code == 409
    assert rows(room.runtime) == frozen and full(room) == user


def test_concurrent_distinct_requests_cannot_spend_the_same_last_materials(tmp_path):
    for room in make_room(tmp_path, materials=2, gold=7):
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda key: process(room, key=key).status_code, ["a", "b"]))
        assert sorted(statuses) == [200, 400]
        assert balance(room, "material") == balance(room, "4001") == 0
        assert len(command(room.runtime, workshop.history)) == 1


def test_shared_time_barrier_rejects_earlier_staff_changes_after_a_successful_craft(room):
    with room.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at += 10
    response = process(room)
    assert response.status_code == 200
    with room.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at -= 1
    frozen = rows(room.runtime)
    assert process(room).json() == response.json()
    assert process(room, key="rewound").status_code == 409 and rows(room.runtime) == frozen
    with pytest.raises(DomainError):
        command(room.runtime, lambda ctx: staffing.assign(ctx, "function_a", [1]))
    assert rows(room.runtime) == frozen


def test_processing_preserves_existing_joint_office_production_and_ap_sources(tmp_path):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from hire_save_fixture import tables as joint_tables
    from natural_building_fixture import start

    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_hire as office
    from terralocal.server.domain import building_manufacture as manufacture
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.domain import building_trading as trading
    from terralocal.server.main import create_game_app
    from terralocal.server.services.runtime import Runtime

    values, recipes = joint_tables(), tables()
    for key in ("workshopData", "workshopFormulas"):
        values["building_data"][key] = recipes["building_data"][key]
    for key in ("crafted", "skill_result", "chip_result", "high", "secondary"):
        values["item_table"]["items"][key] = recipes["item_table"]["items"][key]
    runtime = start(tmp_path, values)
    try:

        def prepare(ctx):
            construction.prepare(
                ctx,
                list(runtime.construction_catalog.slot_ids),
                {
                    "central": {"room_id": "CONTROL", "level": 3},
                    "output_a": {"room_id": "POWER", "level": 3},
                    "function_a": {"room_id": "WORKSHOP", "level": 3},
                    "function_b": {"room_id": "HIRE", "level": 1},
                    "output_b": {"room_id": "MANUFACTURE", "level": 1},
                    "output_c": {"room_id": "TRADING", "level": 1},
                },
                labor_value=0,
                reason="Explicit shared source QA for material synthesis, not natural progression",
            )
            ctx.change_item("material", 10)
            morale.prepare(
                ctx,
                {"1": 1000, "2": 2000},
                {
                    "central": "WORKING",
                    "output_a": "WORKING",
                    "function_a": "INSTANT",
                    "function_b": "STOPPED",
                    "output_b": "STOPPED",
                    "output_c": "STOPPED",
                },
                reason="Explicit existing shared AP; processing cannot refill or erase it",
            )
            manufacture.adopt(ctx, reason="Explicit predecessor manufacturing source")
            trading.adopt(
                ctx,
                {"output_c": {"strategy": "O_GOLD", "enabled": True}},
                reason="Explicit predecessor trade",
            )
            office.adopt(ctx, reason="Explicit predecessor office source")

        command(runtime, prepare)
        with runtime.database.transaction() as session:
            session.get(m.ServerClockState, 1).fixed_at += 10
        before_point = command(runtime, office.current)
        before = before_point.production
        old_frame = morale._pack(before_point.frame)
        old_rows = rows(runtime)
        with TestClient(create_game_app(runtime)) as client:
            person = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1)
            assert process(person).status_code == 200
            point = command(runtime, office.current)
            assert point.production == before and morale._pack(point.frame) == old_frame
            assert rows(runtime)["building_morale_versions"] == old_rows["building_morale_versions"]
            expected = full(person)
        frozen = rows(runtime)
        runtime.database.close()
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            assert cold.sync(runtime._test_token)["user"] == expected and rows(cold) == frozen
        finally:
            cold.database.close()
    finally:
        runtime.database.close()
