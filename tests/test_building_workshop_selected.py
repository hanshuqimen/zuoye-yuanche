"""Selected effects reach player transactions only through explicit versioned inputs."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_selected_fixture import CRYSTAL, IRON, UNIT, make_room

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.mark.parametrize("rule,formula,cost", [
    (CRYSTAL, "build", 3), (CRYSTAL, "high", 7), (CRYSTAL, "skill", 2),
    (IRON, "skill", 1), (IRON, "build", 4), (IRON, "high", 8),
])
def test_native_assignment_and_material_transaction_apply_exact_selected_cost_only(tmp_path, monkeypatch, rule, formula, cost):
    for person in make_room(tmp_path, rule=rule):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        runtime = person.runtime
        point = command(runtime, manufacture._point)
        assert source.selection_enabled(point[1].production)
        assert point[1].production["workshop_context"]["selection_catalog_hash"] == runtime.building_workshop_selection_catalog.hash
        before, prior_ap, gold = full(person), ap(person), balance(person, "4001")
        recipe = runtime.building_workshop_catalog.recipe(formula)
        inputs = {value.item_id: balance(person, value.item_id) for value in recipe.costs}
        response = process(person, formula, 2, key="selected-batch")
        assert response.status_code == 200
        result = response.json()
        assert ap(person) == prior_ap - cost * UNIT * 2
        assert balance(person, "4001") == gold - recipe.gold_cost * 2
        for value in recipe.costs:
            expected = inputs[value.item_id] - value.count * 2
            if value.item_id == recipe.output.item_id:
                expected += recipe.output.count * 2
            assert balance(person, value.item_id) == expected
        assert result["results"]["count"] == recipe.output.count * 2
        assert apply(before, result["playerDataDelta"]) == full(person)
        receipt = command(runtime, workshop.history)[0]
        assert receipt.definition["schema"] == staffed.SELECTED_SCHEMA
        assert receipt.definition["processing"]["schema"] == processing.SELECTED_SCHEMA
        assert receipt.definition["processing"]["unit_ap_cost"] == {"numerator": cost * UNIT, "denominator": 1}
        assert len(result["additional"]) == 2


def test_first_native_assignment_can_bind_both_versions_without_refilling_ap(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        before_ap = command(person.runtime, manufacture._point)[2]["workers"]["3"]["ap"]
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-selected-assignment")
        assert response.status_code == 200
        last, point, frame = command(person.runtime, manufacture._point)
        assert source.selection_enabled(point.production) and frame["workers"]["3"]["ap"] == before_ap
        with person.runtime.database.transaction(write=False) as session:
            operations = [row.definition["command"]["workshop"]["op"] for row in session.query(m.BuildingMoraleVersion).order_by(m.BuildingMoraleVersion.sequence)
                if "workshop" in row.definition["command"]]
        assert operations == ["ADOPT", "ADOPT_SELECTION"]
        frozen = rows(person.runtime)
        assert post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-selected-assignment").json() == response.json()
        assert rows(person.runtime) == frozen


def test_cached_and_concurrent_processing_keep_one_plan_one_debit_and_one_receipt(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        draws = []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
        before_ap = ap(person)
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(lambda _: process(person, "build", 2, key="same-selected-intent"), range(2)))
        assert [r.status_code for r in responses] == [200, 200]
        assert responses[0].json() == responses[1].json() and len(draws) == 4
        frozen = rows(person.runtime)
        assert process(person, "build", 2, key="same-selected-intent").json() == responses[0].json()
        assert rows(person.runtime) == frozen and ap(person) == before_ap - 6 * UNIT
        assert len(command(person.runtime, workshop.history)) == 1


def test_reduced_cost_budget_is_used_before_request_rejection(tmp_path, monkeypatch):
    for person in make_room(tmp_path, rule=IRON, ap=6 * UNIT):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        assert process(person, "skill", 4).status_code == 200
        assert ap(person) == 2 * UNIT
        full(person)
        frozen = rows(person.runtime)
        assert process(person, "skill", 3, key="insufficient-selected-budget").status_code == 501
        assert rows(person.runtime) == frozen


def test_in_room_growth_binds_selection_before_new_qualification_without_rewriting_old_receipt(tmp_path, monkeypatch):
    for person in make_room(tmp_path, selected_level=3):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        assert not source.selection_enabled(command(person.runtime, manufacture._point)[1].production)
        assert process(person, "build", key="before-learning").status_code == 200
        first = command(person.runtime, workshop.history)[0]
        frozen_definition = first.definition.copy()
        before_ap = ap(person)

        def grow(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, grow)
        assert source.selection_enabled(command(person.runtime, manufacture._point)[1].production)
        assert ap(person) == before_ap
        assert process(person, "build", key="after-learning").status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == frozen_definition and records[0].definition["schema"] == staffed.SCHEMA
        assert records[1].definition["schema"] == staffed.SELECTED_SCHEMA
        assert records[0].definition["processing"]["qualifications"]["3"]["level"] == 1
        assert records[1].definition["processing"]["qualifications"]["3"]["level"] == 3


def test_admin_binding_requires_session_csrf_one_audit_and_preserves_other_consumers(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path = "/api/accounts/1/construction/workshop/selection/adopt"
            body = {"reason": "Explicit selected material inputs"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            result = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert result.status_code == 200 and result.json()["workshop"]["selectionAdopted"] is True
            after = command(person.runtime, manufacture._point)
            assert after[2] == prior[2]
            assert {k: v for k, v in after[1].production.items() if k != "workshop_context"} == {
                k: v for k, v in prior[1].production.items() if k != "workshop_context"}
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200
            assert rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-selection").count() == 1


@pytest.mark.parametrize("rule,formulas", [(CRYSTAL, ["build", "high"]), (IRON, ["skill"])])
def test_specified_cost_field_changes_with_assignment_and_clears_on_release_without_read_writes(tmp_path, monkeypatch, rule, formulas):
    for person in make_room(tmp_path, rule=rule, staffed=False):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
        before = full(person)
        assert before["building"]["rooms"]["WORKSHOP"]["function_a"]["buff"]["costFormula"] is None
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "preview-selected-assign")
        assert response.status_code == 200
        user = full(person)
        assert apply(before, response.json()["playerDataDelta"]) == user
        assert user["building"]["rooms"]["WORKSHOP"]["function_a"]["buff"]["costFormula"] == {"formulaIds": formulas, "reduction": UNIT}
        formula = "skill" if rule == IRON else "build"
        before_ap = ap(person)
        crafted = process(person, formula, key="projected-selected-craft")
        assert crafted.status_code == 200 and apply(user, crafted.json()["playerDataDelta"]) == full(person)
        assert ap(person) == before_ap - (UNIT if rule == IRON else 3 * UNIT)
        released = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [-1]}, "preview-selected-release")
        assert released.status_code == 200
        user = full(person)
        assert user["building"]["rooms"]["WORKSHOP"]["function_a"]["buff"]["costFormula"] is None
        assert source.selection_enabled(command(person.runtime, manufacture._point)[1].production)
        frozen = rows(person.runtime)
        assert full(person) == user and rows(person.runtime) == frozen
