"""Player counter transactions, cross-batch conservation, projection and source adoption."""

from collections import deque

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_building_workshop_player import ap
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_bonus_player_fixture import OWNER, UNIT, bank, make_room, prime_cause, rest, tables
from workshop_processing_fixture import add_buff

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def test_failed_natural_roll_commits_wallet_AP_bank_complete_delta_and_idempotence(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        before, prior_ap, draws = full(person), ap(person), []
        gold, material, output = (balance(person, ident) for ident in ("4001", "material", "crafted"))
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 9)
        response = process(person, "build", key="bonus-failure-once")
        assert response.status_code == 200 and draws == [10]
        result = response.json()
        assert result["additional"] == [] and result["recoverCost"] == 0
        assert balance(person, "4001") == gold - 7 and balance(person, "material") == material - 2
        assert balance(person, "crafted") == output + 1 and ap(person) == prior_ap - 4 * UNIT
        assert bank(person) == {OWNER: [4, 0]}
        assert full(person)["building"]["status"]["workshop"]["bonus"] == {OWNER: [4, 0]}
        assert apply(before, result["playerDataDelta"]) == full(person)
        record = command(person.runtime, workshop.history)[0].definition
        assert record["schema"] == staffed.BONUS_SCHEMA
        assert record["processing"]["bonus_before"] == {OWNER: [0, 0]}
        assert record["processing"]["bonus_after"] == {OWNER: [4, 0]}
        frozen = rows(person.runtime)
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Cached counter craft rerolled"))
        assert process(person, "build", key="bonus-failure-once").json() == result and rows(person.runtime) == frozen


def test_guaranteed_secondary_and_natural_success_preserve_pending_counter_across_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9 if upper == 10 else 0)
    for person in make_room(tmp_path):
        prime_cause(person)
        old = [row.definition for row in command(person.runtime, workshop.history)]
        before, prior_ap, secondary = full(person), ap(person), balance(person, "secondary")
        tickets, draws = deque([0, 0]), []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or tickets.popleft())
        natural = process(person, "build", key="bonus-natural-at-39")
        assert natural.status_code == 200 and draws == [10, 7] and not tickets
        assert bank(person) == {OWNER: [39, 0]} and balance(person, "secondary") == secondary + 1
        assert apply(before, natural.json()["playerDataDelta"]) == full(person)
        before = full(person)
        tickets.extend([9, 2])
        guaranteed = process(person, "build", key="bonus-guaranteed-after-natural")
        assert guaranteed.status_code == 200 and not tickets
        assert guaranteed.json()["additional"] == [{"id": "material", "type": "MATERIAL", "count": 2}]
        assert bank(person) == {OWNER: [3, 0]} and ap(person) == prior_ap - 8 * UNIT
        assert apply(before, guaranteed.json()["playerDataDelta"]) == full(person)
        records = command(person.runtime, workshop.history)
        assert [row.definition for row in records[:len(old)]] == old
        assert records[-1].definition["processing"]["bonus_plan"]["steps"][0]["guaranteed"] is True


def test_karma_accumulates_across_three_normal_rests_and_triggers_on_tenth_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9 if upper == 10 else 0)
    for person in make_room(tmp_path, phase=1):
        for batch in range(3):
            response = process(person, "high", 3, key=f"karma-paid-{batch}")
            assert response.status_code == 200 and response.json()["additional"] == []
            assert bank(person) == {OWNER: [0, 24 * (batch + 1)]} and ap(person) == 0
            rest(person)
            assert ap(person) == 24 * UNIT
        before = full(person)
        response = process(person, "high", key="karma-tenth-paid-failure")
        assert response.status_code == 200 and response.json()["additional"] == [
            {"id": "secondary", "type": "MATERIAL", "count": 1}]
        assert bank(person) == {OWNER: [0, 0]} and ap(person) == 16 * UNIT
        assert apply(before, response.json()["playerDataDelta"]) == full(person)


def test_qualified_learning_keeps_cause_and_new_optional_sources_keep_bank_and_receipts(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9)
    for person in make_room(tmp_path):
        assert process(person, "build", key="before-karma-learning").status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        prior_ap = ap(person)

        def learn(ctx):
            ctx.operator(3).evolve_phase = 1
            ctx.operator(3).level = 1
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        assert bank(person) == {OWNER: [4, 0]} and ap(person) == prior_ap
        for flag in ("selection", "family", "environment", "outcome", "original_cost"):
            command(person.runtime, lambda ctx, selected=flag: adoption.adopt(ctx,
                reason="Explicit additional authored source preserves counters", **{selected: True}))
            assert bank(person) == {OWNER: [4, 0]} and ap(person) == prior_ap
        state = command(person.runtime, manufacture._point)[1].production
        assert all(check(state) for check in (source.selection_enabled, source.family_enabled, source.environment_enabled,
            source.outcome_enabled, source.original_cost_enabled, source.bonus_enabled))
        assert process(person, "high", key="after-karma-learning").status_code == 200
        assert bank(person) == {OWNER: [4, 8]} and ap(person) == prior_ap - 8 * UNIT
        assert command(person.runtime, workshop.history)[0].definition == old


def test_ordinary_assignment_adopts_once_with_no_AP_refill_or_client_state_fields(tmp_path):
    for person in make_room(tmp_path, adopted=False, staffed=False):
        prior_ap = ap(person)
        result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "ordinary-bonus-assignment")
        assert result.status_code == 200 and ap(person) == prior_ap and bank(person) == {OWNER: [0, 0]}
        full(person)
        frozen = rows(person.runtime)
        assert post(person, "/building/workshopSynthesis", {"formulaId": "build", "times": 1, "bonus": [39, 79]},
            "client-counter-state-refused").status_code == 422
        assert rows(person.runtime) == frozen


def test_unassigned_and_unstaffed_crafts_do_not_reset_or_advance_owned_bank(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9)
    for person in make_room(tmp_path):
        assert process(person, "build", key="before-unassign").status_code == 200
        before = full(person)
        result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [-1]}, "release-counter-owner")
        assert result.status_code == 200 and apply(before, result.json()["playerDataDelta"]) == full(person)
        assert bank(person) == {OWNER: [4, 0]}
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Unstaffed craft drew randomness"))
        assert process(person, "build", key="unassigned-craft").status_code == 200
        assert bank(person) == {OWNER: [4, 0]}
        assert full(person)["building"]["status"]["workshop"]["bonus"] == {OWNER: [4, 0]}


def test_unknown_skill_rolls_back_assignment_and_initial_bank_adoption(tmp_path):
    values = tables()
    add_buff(values, "unknown-bonus-effect", "未知累计条件")
    values["building_data"]["chars"][OWNER]["buffChar"].append({"buffData": [
        {"buffId": "unknown-bonus-effect", "cond": {"phase": 0, "level": 1}}]})
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-counter")
        assert response.status_code == 501 and rows(person.runtime) == frozen
        assert not source.bonus_enabled(command(person.runtime, manufacture._point)[1].production)


def test_admin_session_CSRF_duplicate_and_single_audit(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        prior = command(person.runtime, manufacture._point)
        with TestClient(create_admin_app(person.runtime), base_url="http://127.0.0.1:8080") as admin:
            path, body = "/api/accounts/1/construction/workshop/bonus/adopt", {"reason": "Explicit authored cumulative capability"}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get("/api/session").json()["csrf"]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            result = admin.post(path, json=body, headers={"x-csrf-token": csrf})
            assert result.status_code == 200 and result.json()["workshop"]["bonusAdopted"] is True
            assert result.json()["workshop"]["bonusRules"] == 2
            assert command(person.runtime, manufacture._point)[2] == prior[2]
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={"x-csrf-token": csrf}).status_code == 409
            assert admin.get("/api/accounts/1/construction/workshop").status_code == 200 and rows(person.runtime) == frozen
        with person.runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action="adopt-building-workshop-bonus").count() == 1
