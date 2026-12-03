"""Authored encrypted finishes exercise persistent selected usage facts only."""

import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_native_battle_finish import complete, encoded, start_native
from test_native_battle_start import battle_runtime as battle_runtime
from test_native_battle_start import login

from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime


def authored_stats():
    return {"charStats": [{"Key": {"charId": "char_synthetic", "counterType": "SPAWN"}, "Value": 2}],
            "skillTrigStats": [{"Key": {"charId": "char_synthetic", "skillId": "skill"}, "Value": 3}],
            "access": "synthetic-ignored-usage-telemetry"}


def database_rows(runtime):
    with sqlite3.connect(runtime.database.path) as connection:
        names = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: connection.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall()
                for name in names}


def test_native_finish_retains_selected_usage_without_private_telemetry(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": authored_stats()}))
        assert response.status_code == 200
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.BattleSession, ident)
        assert row.native_context["usage_stats"] == {
            "codec": "cn-android-2.7.71-usage-counters-v1",
            "characters": [["char_synthetic", "SPAWN", 2]],
            "skills": [["char_synthetic", "skill", 3]],
        }
        assert "synthetic-ignored-usage-telemetry" not in str(row.native_context)


def test_bracketed_skill_id_survives_encrypted_settlement_and_storage(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    stats = authored_stats()
    stats["skillTrigStats"][0]["Key"]["skillId"] = "skill_authored[2]"
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}))
        assert response.status_code == 200
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.BattleSession, ident).native_context["usage_stats"]["skills"] == [
            ["char_synthetic", "skill_authored[2]", 3]]


def test_cached_native_finish_still_checks_the_battle_mode(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        payload = encoded(ident, state=3)
        assert complete(client, token, payload).status_code == 200
        with runtime.database.transaction() as session:
            row = session.get(m.BattleSession, ident)
            row.native_context = {**row.native_context, "formation_mode": "CRISIS_V2"}
        response = complete(client, token, payload, "different-sequence")
        assert response.status_code == 501
        assert response.json()["error"]["code"] == "CRISIS_V2_BATTLE_REQUIRES_DEDICATED_FLOW"


def test_reordered_counters_new_iv_and_private_fields_retry_after_cold_restart(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    stats = authored_stats()
    stats["charStats"].append({"Key": {"charId": "char_synthetic", "counterType": "DEAD"}, "Value": 1})
    stats["skillTrigStats"].append({"Key": {"charId": "template_authored", "skillId": "other_skill"}, "Value": 1})
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats})).status_code == 200
    with runtime.database.transaction(write=False) as session:
        saved = copy.deepcopy(session.get(m.BattleSession, ident).native_context)
    stats["charStats"].reverse()
    stats["skillTrigStats"].reverse()
    stats["access"] = "another-ignored-marker"
    runtime.database.close()
    restarted = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(restarted)) as client:
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats},
                                iv=b"synthetic-IV-002"), "cold-retry")
            assert response.status_code == 200
        with restarted.database.transaction(write=False) as session:
            assert session.get(m.BattleSession, ident).native_context == saved
            assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1
    finally:
        restarted.database.close()


@pytest.mark.parametrize("change", ["skill-count", "character-count", "unknown-pool"])
def test_conflicting_usage_cannot_change_any_table_or_repeat_rewards(battle_runtime, change):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        stats = authored_stats()
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats})).status_code == 200
        before = database_rows(runtime)
        if change == "skill-count":
            stats["skillTrigStats"][0]["Value"] += 1
        elif change == "character-count":
            stats["charStats"][0]["Value"] += 1
        else:
            del stats["skillTrigStats"]
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}), "conflict")
        assert response.status_code == 409 and response.json()["error"]["code"] == "SETTLEMENT_CONFLICT"
        assert database_rows(runtime) == before


@pytest.mark.parametrize("source", [None, {}, [{"Key": None, "Value": 1}],
                                     [{"Key": {"charId": "actor", "skillId": "skill"}, "Value": True}]])
def test_malformed_known_pool_rolls_back_before_settlement(battle_runtime, source):
    runtime = battle_runtime
    token = login(runtime)
    stats = authored_stats()
    # Null means unknown and is valid; use an invalid charStats pool alongside
    # it to cover that failure path without changing the null-pool contract.
    if source is None:
        stats["charStats"] = {}
    stats["skillTrigStats"] = source
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        before = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}))
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_BATTLE_USAGE_STATS"
        assert database_rows(runtime) == before


def test_failure_after_usage_is_stored_rolls_back_usage_and_all_other_rows(battle_runtime, monkeypatch):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = start_native(client, runtime, token)
        before = database_rows(runtime)
        original, calls = SyncDataAssembler.assemble, 0

        def fail_after_usage(self):
            nonlocal calls
            calls += 1
            if calls == 2:
                assert self.ctx.session.get(m.BattleSession, ident).native_context["usage_stats"]["skills"]
                raise RuntimeError("Authored failure after selected usage storage")
            return original(self)

        with monkeypatch.context() as patch:
            patch.setattr(SyncDataAssembler, "assemble", fail_after_usage)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": authored_stats()}))
            assert response.status_code == 500
        assert database_rows(runtime) == before


def test_legacy_finished_battle_is_not_backfilled_from_a_retry(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        assert complete(client, token, encoded(ident, state=3)).status_code == 200
        with runtime.database.transaction() as session:
            row = session.get(m.BattleSession, ident)
            saved = {k: v for k, v in row.native_context.items() if k not in {"usage_stats", "usage_hash"}}
            row.native_context = saved
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": authored_stats()}),
                        "legacy-retry").status_code == 200
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.BattleSession, ident).native_context == saved
            assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1


@pytest.mark.parametrize("corrupt", ["missing-hash", "wrong-hash", "bad-record"])
def test_corrupt_saved_usage_blocks_cached_return_without_writes(battle_runtime, corrupt):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        payload = encoded(ident, state=3, trace_changes={"stats": authored_stats()})
        assert complete(client, token, payload).status_code == 200
        with runtime.database.transaction() as session:
            row = session.get(m.BattleSession, ident)
            value = dict(row.native_context)
            if corrupt == "missing-hash":
                del value["usage_hash"]
            elif corrupt == "wrong-hash":
                value["usage_hash"] = "0" * 64
            else:
                value["usage_stats"] = {"codec": "unknown"}
            row.native_context = value
        before = database_rows(runtime)
        response = complete(client, token, payload, "corrupt-retry")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "INVALID_BATTLE_SETTLEMENT"
        assert database_rows(runtime) == before


def test_concurrent_different_usage_selects_one_receipt_and_awards_once(battle_runtime):
    runtime = battle_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        ident = start_native(client, runtime, token)
        payloads = []
        for count in (3, 4):
            stats = authored_stats()
            stats["skillTrigStats"][0]["Value"] = count
            payloads.append(encoded(ident, state=3, trace_changes={"stats": stats}))
        with ThreadPoolExecutor(max_workers=6) as workers:
            responses = list(workers.map(lambda i: complete(client, token, payloads[i % 2], "race-" + str(i)),
                                        range(6)))
        assert {row.status_code for row in responses} == {200, 409}
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.BattleSession, ident)
        assert row.native_context["usage_stats"]["skills"][0][2] in {3, 4}
        assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1
