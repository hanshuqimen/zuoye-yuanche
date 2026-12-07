"""Modern fee/practice branches on explicitly registered synthetic tables."""

import copy
import hashlib
import json
import sqlite3

import pytest
import test_retro_wallet as archive_support
from fastapi.testclient import TestClient
from test_native_battle_finish import complete, encoded
from test_native_battle_start import battle_runtime as battle_runtime
from test_native_battle_start import begin, body, login
from test_native_replay import load, save
from test_retro_wallet import rows

from terralocal.server.domain import accounts, battle_rules
from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata.drops import DefinitionDropCatalog
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.backups import BackupService, recover_backup, restore_existing_save
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def modern(battle_runtime, monkeypatch):
    rt = battle_runtime
    assert not profile.available(rt.data)
    # This opt-in is solely a QA fixture; production requires the pinned v077
    # version and both real table hashes in gamedata/battle_rules.py.
    monkeypatch.setattr(profile, "VERSION", rt.data.manifest["version"])
    monkeypatch.setattr(profile, "STAGE_HASH", rt.data.manifest["tables"]["stage_table"])
    monkeypatch.setattr(profile, "CONSTANTS_HASH", rt.data.manifest["tables"]["gamedata_const"])
    assert profile.available(rt.data)
    secret = login(rt)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client


def test_profile_requires_version_and_both_table_fingerprints(modern, monkeypatch):
    rt, _, _ = modern
    for key in ("VERSION", "STAGE_HASH", "CONSTANTS_HASH"):
        with monkeypatch.context() as scoped:
            scoped.setattr(profile, key, "unrecognized")
            assert profile.available(rt.data) is False


def test_full_refund_survives_legacy_counter_fields_and_repeated_settlement(modern):
    rt, secret, client = modern
    before = rt.sync(secret)["user"]["status"]["ap"]
    command = {**body(), "stageId": "protected"}
    rt.drop_rules["protected"] = copy.deepcopy(rt.drop_rules["test_1"])
    started = begin(client, secret, command)
    assert started.status_code == 200, started.text
    assert started.json()["apFailReturn"] == 6
    ident = started.json()["battleId"]
    assert rt.sync(secret)["user"]["status"]["ap"] == before - 6
    result = complete(client, secret, encoded(ident, changes={"stageId": "protected", "giveUp": 1}))
    assert result.status_code == 200 and result.json()["apFailReturn"] == 6
    assert rt.sync(secret)["user"]["status"]["ap"] == before
    assert complete(client, secret, encoded(ident, changes={"stageId": "protected", "giveUp": 1}), "new-finish").json()["apFailReturn"] == 6
    assert rt.sync(secret)["user"]["status"]["ap"] == before
    with rt.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context["codec_version"] == battle_rules.CODEC
        assert source.native_context[battle_rules.KEY]["definition"]["apProtectTimes"] == 1


def test_practice_works_without_drop_catalog_and_changes_only_attempt_history(modern):
    rt, secret, client = modern
    rt.drop_rules = {}
    before = rt.sync(secret)["user"]
    started = begin(client, secret, {**body(), "usePracticeTicket": True})
    assert started.status_code == 200 and started.json()["apFailReturn"] == 0
    ident = started.json()["battleId"]
    outcome = complete(client, secret, encoded(ident, state=3))
    assert outcome.status_code == 200, outcome.text
    assert outcome.json()["rewards"] == outcome.json()["firstRewards"] == []
    after = rt.sync(secret)["user"]
    for key in ("ap", "gold", "freeDiamond", "level", "exp"):
        assert after["status"][key] == before["status"][key]
    assert after["dungeon"]["stages"]["test_1"] == {
        **before["dungeon"]["stages"]["test_1"], "practiceTimes": 1}
    with rt.database.transaction(write=False) as session:
        progress = session.get(m.StageProgress, (1, "test_1"))
        assert (progress.start_count, progress.clear_count, progress.stars, progress.first_clear_claimed) == (0, 0, 0, False)


def test_practice_has_no_daily_ticket_limit(modern):
    rt, secret, client = modern
    rt.drop_rules = {}
    initial = rt.sync(secret)["user"]["status"]["ap"]
    for index in range(31):
        started = begin(client, secret, {**body(), "usePracticeTicket": True}, "practice-" + str(index))
        assert started.status_code == 200, started.text
        assert complete(client, secret, encoded(started.json()["battleId"]), "end-" + str(index)).status_code == 200
    user = rt.sync(secret)["user"]
    assert user["status"]["ap"] == initial
    assert user["dungeon"]["stages"]["test_1"]["practiceTimes"] == 31
    assert user["dungeon"]["stages"]["test_1"]["startTimes"] == 0


@pytest.mark.parametrize("fault", ["refund", "definition", "missing", "null", "codec"])
def test_corrupt_fee_snapshots_reject_finish_and_readonly_admission(modern, tmp_path, fault):
    rt, secret, client = modern
    started = begin(client, secret, body())
    ident = started.json()["battleId"]
    with rt.database.transaction() as session:
        row = session.get(m.BattleSession, ident)
        value = copy.deepcopy(row.native_context)
        if fault == "missing":
            del value[battle_rules.KEY]
        elif fault == "null":
            value[battle_rules.KEY] = None
        elif fault == "codec":
            value["codec_version"] = "cn-android-2.7.71-battle-v1"
        else:
            marker = value[battle_rules.KEY]
            if fault == "refund":
                marker["failed_ap_return"] -= 1
            else:
                marker["definition"]["apFailReturn"] += 1
                marker["definition_sha256"] = fingerprint(marker["definition"])
            marker["hash"] = fingerprint({key: item for key, item in marker.items() if key != "hash"})
        row.native_context = value
    held = rows(rt.database.path)
    assert complete(client, secret, encoded(ident)).status_code == 503
    assert rows(rt.database.path) == held
    copied = tmp_path / "corrupt-modern.sqlite3"
    rt.database.backup(copied)
    raw = copied.read_bytes()
    with pytest.raises(ValueError):
        battle_rules.preflight(rt.data, copied)
    assert copied.read_bytes() == raw


def test_restart_recovery_and_backup_preserve_frozen_rules(modern, tmp_path):
    rt, secret, client = modern
    started = begin(client, secret, body())
    old_id = started.json()["battleId"]
    rt.database.close()
    cold = Runtime(rt.settings)
    try:
        with cold.database.transaction() as session:
            auth = accounts.login(session, cold.settings, name="Doctor")
        with TestClient(create_game_app(cold)) as reopened:
            resumed = begin(reopened, auth["secret"], {**body(), "usePracticeTicket": True}, "replacement")
            assert resumed.status_code == 200, resumed.text
            with cold.database.transaction(write=False) as session:
                previous = session.get(m.BattleSession, old_id)
                assert previous.settlement["apFailReturn"] == 6 and previous.state == "ABORTED"
            expected = rows(cold.database.path)
            saved = BackupService(cold).create()
            target = tmp_path / "restored-modern.sqlite3"
            recover_backup(cold.settings, saved["name"], target)
            assert rows(target) == expected
    finally:
        cold.database.close()


def test_modern_success_retains_native_replay_and_practice_cannot_overwrite_it(modern):
    rt, secret, client = modern
    started = begin(client, secret, body())
    ident = started.json()["battleId"]
    assert complete(client, secret, encoded(ident, state=3)).status_code == 200
    assert save(client, secret, ident).status_code == 200
    original = load(client, secret)
    assert original.status_code == 200
    practice = begin(client, secret, {**body(), "usePracticeTicket": True}, "practice")
    practice_id = practice.json()["battleId"]
    assert complete(client, secret, encoded(practice_id, state=3), "practice-end").status_code == 200
    held = rows(rt.database.path)
    assert save(client, secret, practice_id, key="practice-save").status_code == 400
    assert rows(rt.database.path) == held
    assert load(client, secret).json()["battleReplay"] == original.json()["battleReplay"]


@pytest.mark.parametrize("practice", [False, True])
def test_archive_flags_ownership_frozen_definition_and_refund(tmp_path, monkeypatch, practice):
    rt, secret = archive_support.create_runtime(tmp_path)
    monkeypatch.setattr(profile, "VERSION", rt.data.manifest["version"])
    monkeypatch.setattr(profile, "STAGE_HASH", rt.data.manifest["tables"]["stage_table"])
    monkeypatch.setattr(profile, "CONSTANTS_HASH", rt.data.manifest["tables"]["gamedata_const"])
    fixture = DefinitionDropCatalog.model_validate({
        "schema_version": 2, "gamedata_hash": rt.data.manifest["hash"], "policy_version": "synthetic-archive-v2",
        "mode": "custom", "sources": [{"name": "Owned synthetic fixture", "url": "https://example.invalid/qa",
                                      "sha256": "0" * 64, "license": "MIT"}],
        "furniture_pool": [], "furniture_policy": "Synthetic fixture has no furniture",
        "stage_sources": {"test_1": "retro_table"}, "stages": {"test_1": {
            "ap_cost": 6, "sample_count": 1, "interval_start": 30_000,
            "patterns": [{"weight": 1, "rewards": []}], "guaranteed_rewards": [], "custom_rewards": [],
            "debug_rewards": [], "first_pass_rewards": [], "first_complete_rewards": [],
            "first_pass_basis": "Owned synthetic fixture"}}})
    rt.drop_rules = {} if practice else fixture.rules(rt.data)
    try:
        with TestClient(create_game_app(rt)) as client:
            command = {**body(), "isRetro": True, "usePracticeTicket": practice}
            held = rows(rt.database.path)
            assert begin(client, secret, command, "locked").status_code == 409
            assert rows(rt.database.path) == held
            archive_support.post(rt, client, secret, archive_support.RETRO_ID, "own")
            held = rows(rt.database.path)
            mismatch = begin(client, secret, {**command, "isRetro": False}, "wrong-mode")
            assert mismatch.status_code == 409 and "BATTLE_MODE_CONFLICT" in mismatch.text
            assert rows(rt.database.path) == held
            before = rt.sync(secret)["user"]["status"]["ap"]
            started = begin(client, secret, command)
            assert started.status_code == 200, started.text
            ident = started.json()["battleId"]
            expected = 0 if practice else 6
            assert started.json()["apFailReturn"] == expected
            with rt.database.transaction(write=False) as session:
                source = session.get(m.BattleSession, ident)
                assert source.native_context[battle_rules.KEY]["stage_source"] == "retro_table"
                assert source.native_context[battle_rules.KEY]["definition"]["apFailReturn"] == 6
                assert rt.data.stage("test_1")["apFailReturn"] == 5
                login_time = source.native_context["login_time"]
            result = complete(client, secret, encoded(ident, login_time=login_time))
            assert result.status_code == 200, result.text
            assert result.json()["apFailReturn"] == expected
            assert rt.sync(secret)["user"]["status"]["ap"] == before
    finally:
        rt.database.close()


@pytest.mark.parametrize("entry", ["online", "in-place", "output"])
def test_invalid_modern_fee_backup_never_replaces_live_save(modern, tmp_path, entry):
    rt, secret, client = modern
    ident = begin(client, secret, body()).json()["battleId"]
    service = BackupService(rt)
    saved = service.create()
    path = service.directory / saved["name"]
    with sqlite3.connect(path) as db:
        value = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        marker = value[battle_rules.KEY]
        marker["failed_ap_return"] -= 1
        marker["hash"] = fingerprint({k: v for k, v in marker.items() if k != "hash"})
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(value), ident))
    metadata = path.with_suffix(".json")
    info = json.loads(metadata.read_bytes())
    info["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    metadata.write_text(json.dumps(info), encoding="utf8")
    original = path.read_bytes(), metadata.read_bytes()
    with rt.database.transaction() as session:
        session.get(m.Currency, (1, "4001")).balance = 789
    held = rows(rt.database.path)
    target = tmp_path / "rejected-modern.sqlite3"
    if entry != "online":
        rt.database.close()
    with pytest.raises(ValueError):
        if entry == "online":
            service.restore(saved["name"])
        elif entry == "in-place":
            restore_existing_save(rt.settings, saved["name"])
        else:
            recover_backup(rt.settings, saved["name"], target)
    assert rows(rt.database.path) == held
    assert (path.read_bytes(), metadata.read_bytes()) == original
    assert not target.exists()
