"""Adversarial cumulative-event boundaries on independent authored profiles."""

import pytest
import test_module_event_total as fixtures
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_module_profession_exclusion import mission_id, progress
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_battle_usage import database_rows
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.server.domain import accounts
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.services.runtime import Runtime

total_task = fixtures.total_task


@pytest.mark.parametrize("damage", ["boolean", "duplicate", "negative", "excess"])
def test_malformed_pool_never_commits(total_task, damage):
    runtime, token, actor, key = total_task
    value = fixtures.telemetry(key, 3)
    if damage == "boolean":
        value["extraBattleInfo"][0]["Value"] = True
    elif damage == "duplicate":
        value["extraBattleInfo"] *= 2
    elif damage == "negative":
        value["extraBattleInfo"][0]["Value"] = -1
    else:
        value["extraBattleInfo"][0]["Value"] = 100001
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": value}))
        assert reply.status_code == 400 and reply.json()["error"]["code"] == "INVALID_BATTLE_EVENT_STATS"
        assert database_rows(runtime) == held


def test_foreign_owner_is_rejected_before_bad_telemetry(total_task):
    runtime, token, actor, key = total_task
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherEventQA")
        other = accounts.login(session, runtime.settings, name="OtherEventQA")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        reply = complete(client, other, encoded(ident, state=3,
            trace_changes={"stats": fixtures.telemetry(key, True)}))
        assert reply.status_code == 404 and database_rows(runtime) == held


def test_other_saved_form_cannot_credit_declared_owner(total_task):
    runtime, token, actor, key = total_task
    other = PATCH if actor == BASE else BASE
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="other-form").status_code == 200
        reply = fixtures.settle(client, runtime, token, other, key)[2]
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor)["value"] == 0


def test_frozen_growth_and_time_remain_valid_after_current_changes(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
            session.get(m.ServerClockState, 1).fixed_at = 1_650_000_000
        reply = complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": fixtures.telemetry(key, 3)}))
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor)["value"] == 3
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token, actor)["value"] == 3
    finally:
        cold.database.close()


def test_unknown_receipt_is_not_backfilled_with_late_counts(total_task):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": {}}), key="unknown").status_code == 200
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": fixtures.telemetry(key, 3)}), key="late")
        assert reply.status_code == 409 and database_rows(runtime) == held
    assert progress(runtime, token, actor)["value"] == 0


def test_injected_source_after_completion_fails_preflight(total_task, monkeypatch):
    runtime, token, actor, key = total_task
    with TestClient(create_game_app(runtime)) as client:
        assert fixtures.settle(client, runtime, token, actor, key, 3, name="first")[2].status_code == 200
        assert fixtures.settle(client, runtime, token, actor, key, 4, name="second")[2].status_code == 200
        last, _, reply = fixtures.settle(client, runtime, token, actor, key, 9, name="after-complete")
        assert reply.status_code == 200
    with runtime.database.transaction() as session:
        source = session.get(m.BattleSession, last)
        row = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
        session.add(m.ModuleMissionEvent(battle_id=last, mission_id=mission_id(actor), rule_hash=row.rule_hash,
            account_id=1, operator_id=1, observed_count=9, credited_at=source.finished_at))
        row.battle_id, row.updated_at = last, source.finished_at
    runtime.database.close()
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held
