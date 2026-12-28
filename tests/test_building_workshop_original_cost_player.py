"""Original-cost probability is an explicit player capability committed with AP, wallet and replay."""

from collections import deque

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_environment_fixture import DORM4
from workshop_family_fixture import IRON_FAMILY
from workshop_original_cost_fixture import UNIT, make_room, tables
from workshop_outcome_fixture import POLY
from workshop_processing_fixture import add_buff
from workshop_selected_fixture import IRON

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.gamedata.building_workshop_original_cost import RULE
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def test_success_boundary_wallet_AP_delta_and_cached_intent(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        old_book, old_output, old_secondary = (balance(person, ident) for ident in ("book", "skill_result", "secondary"))
        before, prior_ap, tickets, draws = full(person), ap(person), deque([18, 0, 19]), []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or tickets.popleft())
        response = process(person, "skill", 2, key="original-once")
        assert response.status_code == 200 and draws == [100, 7, 100] and not tickets
        result = response.json()
        assert result["results"] == {"id": "skill_result", "type": "MATERIAL", "count": 4}
        assert result["additional"] == [{"id": "secondary", "type": "MATERIAL", "count": 1}] and result["recoverCost"] == 0
        assert balance(person, "book") == old_book - 6 and balance(person, "skill_result") == old_output + 4
        assert balance(person, "secondary") == old_secondary + 1 and ap(person) == prior_ap - 4 * UNIT
        assert apply(before, result["playerDataDelta"]) == full(person)
        record = command(person.runtime, workshop.history)[0].definition
        assert record["schema"] == staffed.ORIGINAL_COST_SCHEMA
        assert record["processing"]["original_cost_quotes"][RULE]["original_ap_cost"] == 2 * UNIT
        assert record["processing"]["probability"] == {"numerator": 19, "denominator": 100}
        frozen = rows(person.runtime)
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Cached probability rerolled"))
        assert process(person, "skill", 2, key="original-once").json() == result and rows(person.runtime) == frozen


@pytest.mark.parametrize("original_level,prior_level,old_schema", [(1, 3, staffed.ORIGINAL_COST_SCHEMA), (3, 1, staffed.OUTCOME_SCHEMA)])
def test_unlock_order_keeps_all_prior_sources_and_old_receipt(tmp_path, monkeypatch, original_level, prior_level, old_schema):
    values = tables(level=original_level)
    for rule in (IRON, IRON_FAMILY, DORM4, POLY):
        values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
            {"buffId": rule, "cond": {"phase": 0, "level": prior_level}}]})
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, values=values):
        assert process(person, "skill", key="before-original-learning").status_code == 200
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
            source.environment_enabled, source.outcome_enabled, source.original_cost_enabled))
        assert ap(person) == prior_ap
        before = full(person)
        response = process(person, "skill", key="after-original-learning")
        assert response.status_code == 200 and apply(before, response.json()["playerDataDelta"]) == full(person)
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition["schema"] == staffed.ORIGINAL_COST_SCHEMA
        assert records[1].definition["processing"]["probability"] == {"numerator": 7, "denominator": 25}
        assert records[1].definition["processing"]["outcome_quotes"][0]["selected"] is True
        assert ap(person) == prior_ap - UNIT


def test_first_assignment_adopts_once_without_refill_or_player_source_fields(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        prior_ap = ap(person)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "first-original-assignment")
        assert response.status_code == 200 and ap(person) == prior_ap
        point = command(person.runtime, manufacture._point)[1]
        assert source.original_cost_enabled(point.production) and not source.outcome_enabled(point.production)
        full(person)
        frozen = rows(person.runtime)
        result = post(person, "/building/workshopSynthesis", {"formulaId": "skill", "times": 1, "originalCost": True}, "client-original-refused")
        assert result.status_code == 422 and rows(person.runtime) == frozen


def test_unknown_skill_is_not_hidden_and_failed_adoption_rolls_back(tmp_path):
    values = tables()
    add_buff(values, "authored-original-unknown", "另一个尚未声明的累计条件")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({"buffData": [
        {"buffId": "authored-original-unknown", "cond": {"phase": 0, "level": 1}}]})
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-original")
        assert result.status_code == 501 and rows(person.runtime) == frozen
        assert not source.original_cost_enabled(command(person.runtime, manufacture._point)[1].production)


def test_admin_session_CSRF_duplicate_and_audit(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path, body = "/api/accounts/1/construction/workshop/original-cost/adopt", {"reason": "Explicit authored original cost probability"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            result = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert result.status_code == 200 and result.json()["workshop"]["originalCostProbabilityAdopted"] is True
            assert result.json()["workshop"]["originalCostProbabilityRules"] == 1
            after = command(person.runtime, manufacture._point)
            assert prior[2] == after[2]
            assert {key: value for key, value in prior[1].production.items() if key != "workshop_context"} == {
                key: value for key, value in after[1].production.items() if key != "workshop_context"}
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200 and rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-original-cost").count() == 1
