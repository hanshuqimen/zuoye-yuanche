"""Material probability reaches player writes through an explicit immutable boundary."""

from collections import Counter, deque
from fractions import Fraction

from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_family_fixture import CRYSTAL, UNIT, make_room, tables
from workshop_processing_fixture import add_buff

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def test_first_native_assignment_binds_three_versions_without_refilling_and_commits_exact_boosted_batch(tmp_path, monkeypatch):
    for person in make_room(tmp_path, adopted=False, staffed=False, cost_rule=CRYSTAL):
        before_ap = ap(person)
        before = full(person)
        assigned = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-family")
        assert assigned.status_code == 200 and ap(person) == before_ap
        user = full(person)
        assert apply(before, assigned.json()["playerDataDelta"]) == user
        assert user["building"]["rooms"]["WORKSHOP"]["function_a"]["buff"]["costFormula"] == {
            "formulaIds": ["build", "high"], "reduction": UNIT}
        point = command(person.runtime, manufacture._point)[1]
        assert source.family_enabled(point.production) and source.selection_enabled(point.production)
        with person.runtime.database.transaction(write=False) as session:
            operations = [row.definition["command"]["workshop"]["op"]
                for row in session.query(m.BuildingMoraleVersion).order_by(m.BuildingMoraleVersion.sequence)
                if "workshop" in row.definition["command"]]
        assert operations == ["ADOPT", "ADOPT_SELECTION", "ADOPT_FAMILY"]
        tickets, uppers = deque([8, 4, 9]), []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: uppers.append(upper) or tickets.popleft())
        recipe = person.runtime.building_workshop_catalog.recipe("build")
        expected = Counter({value.item_id: -2 * value.count for value in recipe.costs})
        expected["4001"] -= recipe.gold_cost * 2
        expected[recipe.output.item_id] += recipe.output.count * 2
        expected["material"] += 2
        balances = {ident: balance(person, ident) for ident in expected}
        crafted = process(person, "build", 2, key="boosted-family-boundary")
        assert crafted.status_code == 200 and uppers == [50, 5, 50] and not tickets
        result = crafted.json()
        assert result["additional"] == [{"id": "material", "type": "MATERIAL", "count": 2}]
        assert ap(person) == before_ap - 6 * UNIT
        assert all(balance(person, ident) == balances[ident] + change for ident, change in expected.items())
        assert apply(user, result["playerDataDelta"]) == full(person)
        receipt = command(person.runtime, workshop.history)[0]
        assert receipt.definition["schema"] == staffed.FAMILY_SCHEMA
        assert receipt.definition["processing"]["probability"] == {"numerator": 9, "denominator": 50}
        frozen = rows(person.runtime)
        assert process(person, "build", 2, key="boosted-family-boundary").json() == result
        assert rows(person.runtime) == frozen and uppers == [50, 5, 50]


def test_learning_family_effect_preserves_prior_v2_receipt_and_uses_new_probability_only_after_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, cost_rule=CRYSTAL, family_level=3):
        assert not source.family_enabled(command(person.runtime, manufacture._point)[1].production)
        assert process(person, "build", key="before-family-learning").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old["schema"] == staffed.SELECTED_SCHEMA
        assert old["processing"]["probability"] == {"numerator": 1, "denominator": 10}
        prior_ap = ap(person)

        def learn(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        assert ap(person) == prior_ap and source.family_enabled(command(person.runtime, manufacture._point)[1].production)
        assert process(person, "build", key="after-family-learning").status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition["schema"] == staffed.FAMILY_SCHEMA
        assert records[1].definition["processing"]["probability"] == {"numerator": 9, "denominator": 50}
        assert records[0].definition["processing"]["qualifications"]["3"]["level"] == 1


def test_learning_cost_selector_later_keeps_existing_family_v3_and_old_source_exact(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, cost_rule=CRYSTAL, cost_level=3):
        point = command(person.runtime, manufacture._point)[1]
        assert source.family_enabled(point.production) and not source.selection_enabled(point.production)
        assert process(person, "build", key="family-before-cost").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old["schema"] == staffed.FAMILY_SCHEMA and "selection_catalog_hash" not in old["processing"]
        prior_ap = ap(person)

        def learn(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        point = command(person.runtime, manufacture._point)[1]
        assert source.family_enabled(point.production) and source.selection_enabled(point.production)
        assert ap(person) == prior_ap
        assert process(person, "build", key="family-after-cost").status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old
        assert records[0].definition["processing"]["unit_ap_cost"] == {"numerator": 4 * UNIT, "denominator": 1}
        assert records[1].definition["processing"]["unit_ap_cost"] == {"numerator": 3 * UNIT, "denominator": 1}
        assert ap(person) == prior_ap - 3 * UNIT


def test_admin_family_binding_requires_session_csrf_one_audit_and_preserves_live_consumers(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path, body = "/api/accounts/1/construction/workshop/family/adopt", {"reason": "Explicit QA probability source"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            result = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert result.status_code == 200 and result.json()["workshop"]["materialProbabilityAdopted"] is True
            after = command(person.runtime, manufacture._point)
            assert after[2] == prior[2]
            assert {key: value for key, value in prior[1].production.items() if key != "workshop_context"} == {
                key: value for key, value in after[1].production.items() if key != "workshop_context"}
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200 and rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-family").count() == 1


def test_family_adoption_does_not_hide_another_unimplemented_active_statement(tmp_path):
    values = tables()
    add_buff(values, "unknown-workshop-condition", "每次未声明的历史条件触发效果")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": "unknown-workshop-condition", "cond": {"phase": 0, "level": 1}}]})
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-family-effect")
        assert response.status_code == 501 and rows(person.runtime) == frozen
        assert not source.family_enabled(command(person.runtime, manufacture._point)[1].production)


def test_nonmatching_formula_keeps_original_probability_under_new_consumer(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        tickets = deque([1])
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: tickets.popleft())
        before_ap = ap(person)
        response = process(person, "chip", key="family-nonmatching-chip")
        assert response.status_code == 200 and response.json()["additional"] == []
        assert ap(person) == before_ap - 2 * UNIT
        record = command(person.runtime, workshop.history)[0].definition["processing"]
        assert Fraction(**record["probability"]) == Fraction(1, 10)
