"""Specified byproducts commit once with wallet, AP and full delta, without player-controlled rolls."""

from collections import deque

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_environment_fixture import DORM4
from workshop_family_fixture import CRYSTAL, CRYSTAL_FAMILY
from workshop_outcome_fixture import IRON, POLY, ROCK, UNIT, make_room, tables, target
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


@pytest.mark.parametrize("rule", [POLY, IRON, ROCK])
def test_each_target_commits_exact_gross_payment_original_primary_mixed_secondary_and_AP_once(tmp_path, monkeypatch, rule):
    values = tables(rule=rule)
    for person in make_room(tmp_path, values=values):
        material = target(values, rule)
        old = {ident: balance(person, ident) for ident in (material, "material", "crafted", "4001", "secondary")}
        before, prior_ap, draws, tickets = full(person), ap(person), [], deque([0, 0, 0, 2, 0, 5, 1])
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or tickets.popleft())
        response = process(person, "build", 4, key="one-specified-outcome")
        assert response.status_code == 200 and draws == [10, 7, 10, 7, 10, 7, 10] and not tickets
        result = response.json()
        assert result["results"] == {"id": "crafted", "type": "MATERIAL", "count": 4}
        assert result["additional"] == [{"id": material, "type": "MATERIAL", "count": 1},
            {"id": "material", "type": "MATERIAL", "count": 2}, {"id": "crafted", "type": "MATERIAL", "count": 1}]
        assert result["recoverCost"] == 0 and apply(before, result["playerDataDelta"]) == full(person)
        assert ap(person) == prior_ap - 16 * UNIT
        assert balance(person, "material") == old["material"] - 6
        assert balance(person, "4001") == old["4001"] - 28
        assert balance(person, "crafted") == old["crafted"] + 5
        assert balance(person, material) == old[material] + 1 and balance(person, "secondary") == old["secondary"]
        saved = command(person.runtime, workshop.history)[0].definition
        assert saved["schema"] == staffed.OUTCOME_SCHEMA
        assert [quote["selected"] for quote in saved["processing"]["outcome_quotes"]] == [True, False, False]
        frozen = rows(person.runtime)
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Cached craft drew again"))
        again = process(person, "build", 4, key="one-specified-outcome")
        assert again.status_code == 200 and again.json() == result and rows(person.runtime) == frozen


@pytest.mark.parametrize("outcome_level,prior_level,old_schema", [(1, 3, staffed.OUTCOME_SCHEMA), (3, 1, staffed.ENVIRONMENT_SCHEMA)])
def test_learning_outcome_and_all_prior_sources_in_either_order_keeps_old_receipts_and_never_refills_AP(
        tmp_path, monkeypatch, outcome_level, prior_level, old_schema):
    values = tables(level=outcome_level)
    for rule in (CRYSTAL, CRYSTAL_FAMILY, DORM4):
        values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
            {"buffId": rule, "cond": {"phase": 0, "level": prior_level}}]})
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, values=values):
        assert process(person, "build", key="before-specified-learning").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old["schema"] == old_schema
        prior_ap = ap(person)

        def learn(ctx):
            ctx.operator(3).level = 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        point = command(person.runtime, manufacture._point)[1]
        assert all(check(point.production) for check in (source.selection_enabled, source.family_enabled,
            source.environment_enabled, source.outcome_enabled))
        assert ap(person) == prior_ap
        before = full(person)
        response = process(person, "build", key="after-specified-learning")
        assert response.status_code == 200 and apply(before, response.json()["playerDataDelta"]) == full(person)
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition["schema"] == staffed.OUTCOME_SCHEMA
        assert records[1].definition["processing"]["probability"] == {"numerator": 9, "denominator": 50}
        assert ap(person) == prior_ap - 3 * UNIT


def test_first_ordinary_assignment_adopts_outcome_without_AP_refill_and_rejects_client_source_fields(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        prior_ap = ap(person)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-outcome-assignment")
        assert response.status_code == 200 and ap(person) == prior_ap
        point = command(person.runtime, manufacture._point)[1]
        assert source.outcome_enabled(point.production) and not source.environment_enabled(point.production)
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/workshopSynthesis", {"formulaId": "build", "times": 1, "outcome": True}, "client-outcome-refused")
        assert response.status_code == 422 and rows(person.runtime) == frozen


def test_insufficient_original_inputs_do_not_draw_or_fund_themselves_with_modified_outputs(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        command(person.runtime, lambda ctx: ctx.change_item("material", -ctx.balance("material")))
        full(person)
        frozen = rows(person.runtime)
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Unfunded craft drew"))
        assert process(person, "build", key="unfunded-outcome").status_code == 400
        assert rows(person.runtime) == frozen


def test_unknown_active_skill_is_not_hidden_by_supported_outcome_and_adoption_rolls_back(tmp_path):
    values = tables()
    add_buff(values, "authored-unknown-outcome-history", "未知累计条件下获得额外材料")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
        {"buffId": "authored-unknown-outcome-history", "cond": {"phase": 0, "level": 1}}]})
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-with-outcome")
        assert response.status_code == 501 and rows(person.runtime) == frozen
        assert not source.outcome_enabled(command(person.runtime, manufacture._point)[1].production)


def test_admin_adoption_requires_session_CSRF_once_and_audits_without_resetting_other_consumers(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path, body = "/api/accounts/1/construction/workshop/outcome/adopt", {"reason": "Explicit authored specified outcome source"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            response = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert response.status_code == 200 and response.json()["workshop"]["specifiedOutcomeAdopted"] is True
            assert response.json()["workshop"]["specifiedOutcomeRules"] == 3
            after = command(person.runtime, manufacture._point)
            assert prior[2] == after[2]
            assert {key: value for key, value in prior[1].production.items() if key != "workshop_context"} == {
                key: value for key, value in after[1].production.items() if key != "workshop_context"}
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200 and rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-outcome").count() == 1
