"""Authored native snapshot requests: history, atomicity and old-save admission."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from crisis_v2_qa import set_time
from fastapi.testclient import TestClient
from test_crisis_v2_clears import request, setup
from test_crisis_v2_native_battles import finish, native, source, start
from test_crisis_v2_persistence import rows

from terralocal.server.domain import crisis_v2_battles, crisis_v2_snapshots, operators
from terralocal.server.domain.accounts import create_account, login
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.crisis_v2_snapshots import SnapshotResponse
from terralocal.server.protocol.delta import apply
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def ready(tmp_path):
    runtime, token, payload = setup(tmp_path, tables=source())
    with TestClient(create_game_app(runtime)) as client:
        yield runtime, client, token, payload
    runtime.database.close()


def get(client, token, key="snapshot"):
    return client.post("/crisisV2/getSnapshot", json={}, headers={"secret": token, "seqnum": key})


def snapshot(response):
    assert response.status_code == 200, response.text
    value = response.json()
    return SnapshotResponse.model_validate({key: value[key] for key in ("simple", "detail")}).model_dump()


def stats(hp=3):
    return {"leftHp": hp, "charStats": [], "extraBattleInfo": {"SIMPLE,,COST": 10},
            "access": "authored-unused-private-marker"}


def clear(client, token, payload, key, *, hp=3, rank=3):
    begun = start(client, token, payload, key + "-start")
    assert begun.status_code == 200, begun.text
    ident = begun.json()["battleId"]
    body = request(ident, payload, stats=stats(hp), rank=rank)
    result = finish(client, token, body, key + "-finish")
    assert result.status_code == 200, result.text
    return ident, body, result.json()


def legacy_start(monkeypatch, client, token, payload, key="legacy-start"):
    """Create the exact old start shape before its hash is generated."""
    original = crisis_v2_battles._start_hash

    def old_hash(parent, saved):
        parent["native_context"].pop("snapshot_squad", None)
        return original(parent, saved)

    with monkeypatch.context() as patch:
        patch.setattr(crisis_v2_battles, "_start_hash", old_hash)
        response = start(client, token, payload, key)
    assert response.status_code == 200, response.text
    return response.json()["battleId"]


def test_empty_account_auth_strict_request_and_player_delta(ready):
    runtime, client, token, _ = ready
    before = rows(runtime.database.path)
    assert get(client, "invalid").status_code == 401
    bad = client.post("/crisisV2/getSnapshot", json={"seasonId": "invented"}, headers={"secret": token})
    assert bad.status_code == 422 and rows(runtime.database.path) == before
    old_sync = runtime.sync(token)["user"]
    response = get(client, token)
    assert snapshot(response) == {"simple": {}, "detail": {}}
    assert apply(old_sync, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert get(client, token).json() == response.json()


def test_detail_keeps_start_time_squad_mastery_holes_and_encrypted_hp(ready):
    runtime, client, token, payload = ready
    op_id = payload["slots"][0]["charInstId"]
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        skill_id = runtime.data.character(ctx.operator(op_id).char_id)["skills"][0]["skillId"]
        session.query(m.OperatorSkill).filter_by(operator_id=op_id, skill_id=skill_id).one().mastery = 1
        payload["slots"] = [None, None, payload["slots"][0]]
        operators.formation(ctx, "1", payload["slots"])
    begun = start(client, token, payload).json()["battleId"]
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, op_id)
        op.level, op.trust, op.potential = 2, 111, 1
        skill = session.query(m.OperatorSkill).filter_by(operator_id=op_id, skill_id=skill_id).one()
        skill.mastery = 2
    body = request(begun, payload | {"slots": [row for row in payload["slots"] if row]}, stats=stats(7))
    # The outer telemetry dictionary is not the encrypted BattleStats source.
    body.battleData.stats["leftHp"] = "999"
    response = finish(client, token, body)
    assert response.status_code == 200, response.text
    result = snapshot(get(client, token))
    assert result["simple"] == {} and set(result["detail"]) == {"season_a"}
    detail = result["detail"]["season_a"]
    assert detail["leftHp"] == 7 and detail["scoreRecord"] == [0]*6
    assert detail["scoreCurrent"] == response.json()["scoreCurrent"] and detail["ts"] == response.json()["ts"]
    assert detail["CommentOld"] == [] and detail["CommentNew"] == ["few", "cost"]
    assert detail["rune"] == ["test", "second"] and detail["assistFriend"] is None
    assert len(detail["squad"]) == 12 and detail["squad"][:2] == [None, None]
    char = detail["squad"][2]
    assert char["level"] == 1 and char["favorPoint"] == 0 and char["potentialRank"] == 0
    assert char["skills"][0] == {"skillId": skill_id, "specializeLevel": 1}
    assert char["currentEquip"] is None and char["equip"] == {}
    assert not any(key.startswith("m_") or key.startswith("override") for key in char)
    assert "authored-unused-private-marker" not in json.dumps(rows(runtime.database.path))
    assert snapshot(get(client, token, "after-upgrade")) == result


def test_unconfigured_mode_returns_explicit_error(tmp_path):
    tables = source()
    tables.pop("crisis_v2_table")
    tables.pop("crisis_v2_server_table")
    runtime, token, _ = setup(tmp_path, tables=tables)
    try:
        with TestClient(create_game_app(runtime)) as client:
            response = get(client, token)
            assert response.status_code == 503 and response.json()["error"]["code"] == "CRISIS_V2_NOT_CONFIGURED"
    finally:
        runtime.database.close()


def test_new_best_replaces_while_equal_or_lesser_scores_keep_first_squad(ready):
    runtime, client, token, payload = ready
    payload["rune_slots"] = []
    clear(client, token, payload, "zero", hp=1)
    first = snapshot(get(client, token, "zero-record"))
    set_time(runtime, 1101)
    payload["rune_slots"] = ["rune"]
    clear(client, token, payload, "better", hp=2)
    better = snapshot(get(client, token, "better-record"))
    assert better != first and better["detail"]["season_a"]["leftHp"] == 2
    with runtime.database.transaction() as session:
        session.get(m.Operator, payload["slots"][0]["charInstId"]).level = 2
    set_time(runtime, 1201)
    clear(client, token, payload, "tie", hp=8)
    assert snapshot(get(client, token, "after-tie")) == better
    payload["rune_slots"] = []
    clear(client, token, payload, "lower", hp=9)
    assert snapshot(get(client, token, "after-lower")) == better


def test_temporary_and_defeat_records_do_not_replace_permanent_snapshot(ready):
    runtime, client, token, payload = ready
    clear(client, token, payload, "best")
    first = snapshot(get(client, token))
    clear(client, token, payload, "defeat", rank=1)
    set_time(runtime, 1300)
    payload.update(map_id="season_a_t", rune_slots=["rune"])
    clear(client, token, payload, "temporary")
    assert snapshot(get(client, token, "after-other-maps")) == first
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Receipt).filter(m.Receipt.key.startswith(crisis_v2_snapshots.PREFIX)).count() == 2


def test_account_and_closed_season_isolation(ready):
    runtime, client, token, payload = ready
    clear(client, token, payload, "owned")
    first = snapshot(get(client, token))
    with runtime.database.transaction() as session:
        other = create_account(session, runtime.data, "SnapshotOtherDoctor")
        other_token = login(session, runtime.settings, name=other.name)["secret"]
    assert snapshot(get(client, other_token, "other")) == {"simple": {}, "detail": {}}
    set_time(runtime, 2500)
    assert snapshot(get(client, token, "closed-season")) == first


def test_map_progress_without_matching_evidence_returns_an_error(ready):
    runtime, client, token, payload = ready
    clear(client, token, payload, "best")
    with runtime.database.transaction() as session:
        session.get(m.CrisisV2MapProgress, (1, "season_a", payload["map_id"])).score_single = [1]*6
    before = rows(runtime.database.path)
    result = get(client, token)
    assert result.status_code == 503 and result.json()["error"]["code"] == "CRISIS_V2_SNAPSHOT_INCOMPATIBLE"
    assert rows(runtime.database.path) == before


@pytest.mark.parametrize("old_start", [False, True], ids=["new-without-hp", "legacy-start"])
def test_missing_historic_detail_uses_simple_without_fabricating_hp(ready, monkeypatch, old_start):
    runtime, client, token, payload = ready
    ident = (legacy_start(monkeypatch, client, token, payload) if old_start
             else start(client, token, payload).json()["battleId"])
    body = request(ident, payload)
    response = finish(client, token, body)
    assert response.status_code == 200, response.text
    first = snapshot(get(client, token))
    assert first["detail"] == {} and set(first["simple"]) == {"season_a"}
    value = first["simple"]["season_a"]
    assert len(value["squad"]) == 12 and value["squad"][0] == {"charId": "char_synthetic", "tmplId": None}
    assert "leftHp" not in value and value["assistSkinId"] is None
    if old_start:
        repeated = finish(client, token, request(ident, payload, stats=stats(99)), "legacy-retry")
        assert repeated.status_code == 200 and native(repeated.json()) == native(response.json())
        assert snapshot(get(client, token, "legacy-remains-simple")) == first


def test_no_module_wire_null_preserves_earlier_empty_string_capture(ready, monkeypatch):
    runtime, client, token, payload = ready
    capture = crisis_v2_snapshots.capture_squad

    def earlier_capture(*args):
        value = capture(*args)
        for char in value["squad"]:
            if char is not None:
                char["currentEquip"] = ""
        return value

    with monkeypatch.context() as patch:
        patch.setattr(crisis_v2_snapshots, "capture_squad", earlier_capture)
        ident, _, _ = clear(client, token, payload, "earlier-capture")
    with sqlite3.connect(runtime.database.path) as db:
        original = db.execute("SELECT native_context,settlement FROM battle_sessions WHERE id=?", (ident,)).fetchone()
        receipt = db.execute("SELECT request_hash,result FROM receipts WHERE key=?",
                             (crisis_v2_snapshots.PREFIX + ident,)).fetchone()
    assert json.loads(original[0])["snapshot_squad"]["squad"][0]["currentEquip"] == ""
    result = snapshot(get(client, token))
    assert result["detail"]["season_a"]["squad"][0]["currentEquip"] is None
    runtime.database.close()
    restored = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(restored)) as new_client:
            assert snapshot(get(new_client, token, "after-cold-start")) == result
        with sqlite3.connect(restored.database.path) as db:
            assert db.execute("SELECT native_context,settlement FROM battle_sessions WHERE id=?", (ident,)).fetchone() == original
            assert db.execute("SELECT request_hash,result FROM receipts WHERE key=?",
                              (crisis_v2_snapshots.PREFIX + ident,)).fetchone() == receipt
    finally:
        restored.database.close()


@pytest.mark.parametrize("hp", [True, -1, 2**31, "3", 2.0, None, {}])
def test_invalid_encrypted_hp_rolls_back_clear_and_all_receipts(ready, hp):
    runtime, client, token, payload = ready
    ident = start(client, token, payload).json()["battleId"]
    before = rows(runtime.database.path)
    result = finish(client, token, request(ident, payload, stats=stats(hp)))
    assert result.status_code == 400 and result.json()["error"]["code"] == "INVALID_CRISIS_V2_SNAPSHOT_HP"
    assert rows(runtime.database.path) == before


@pytest.mark.parametrize("original_hp", [None, 3], ids=["originally-missing", "originally-present"])
def test_retries_cannot_change_snapshot_relevant_hp(ready, original_hp):
    runtime, client, token, payload = ready
    ident = start(client, token, payload).json()["battleId"]
    body = request(ident, payload, stats=None if original_hp is None else stats(original_hp))
    first = finish(client, token, body)
    assert first.status_code == 200, first.text
    before = rows(runtime.database.path)
    repeated = finish(client, token, request(ident, payload, iv=b"synthetic-IV-002",
        stats=None if original_hp is None else stats(original_hp)), "same-hp")
    assert repeated.status_code == 200 and native(repeated.json()) == native(first.json())
    # A new generic sequence is allowed to add its ordinary response cache.
    before = rows(runtime.database.path)
    conflict = finish(client, token, request(ident, payload, stats=stats(9)), "changed-hp")
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "CRISIS_V2_SNAPSHOT_CONFLICT"
    assert rows(runtime.database.path) == before


def test_concurrent_identical_finishes_create_one_snapshot_receipt(ready):
    runtime, client, token, payload = ready
    ident = start(client, token, payload).json()["battleId"]
    body = request(ident, payload, stats=stats())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda n: finish(client, token, body, f"parallel-{n}"), range(4)))
    assert all(result.status_code == 200 for result in results)
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Receipt).filter(m.Receipt.key.startswith(crisis_v2_snapshots.PREFIX)).count() == 1
    assert snapshot(get(client, token))["detail"]["season_a"]["leftHp"] == 3


def test_snapshot_survives_cold_restart_backup_and_new_directory_restore(ready, tmp_path):
    runtime, client, token, payload = ready
    clear(client, token, payload, "best", hp=4)
    first = snapshot(get(client, token))
    settings = runtime.settings
    before = rows(runtime.database.path)
    runtime.database.close()
    restarted = Runtime(settings)
    try:
        assert rows(restarted.database.path) == before
        with TestClient(create_game_app(restarted)) as new_client:
            assert snapshot(get(new_client, token, "restarted")) == first
        archive = backup_existing_save(settings)
        destination = tmp_path / "restored-snapshot"
        recover_backup(settings, archive["name"], destination / "terralocal.sqlite3")
        shutil.copytree(settings.data_dir / "cache", destination / "cache")
        restored = Runtime(settings.model_copy(update={"data_dir": destination}))
        try:
            with TestClient(create_game_app(restored)) as restored_client:
                assert snapshot(get(restored_client, token, "restored")) == first
        finally:
            restored.database.close()
    finally:
        restarted.database.close()


@pytest.mark.parametrize("damage", ["hp", "settlement", "binding", "owner", "orphan", "missing", "version", "capture"])
def test_corrupt_snapshots_fail_before_writable_startup(ready, monkeypatch, damage):
    runtime, client, token, payload = ready
    ident, _, _ = clear(client, token, payload, "best")
    settings = runtime.settings
    runtime.database.close()
    key = crisis_v2_snapshots.PREFIX + ident
    with sqlite3.connect(settings.database_path) as db:
        body = json.loads(db.execute("SELECT result FROM receipts WHERE account_id=1 AND key=?", (key,)).fetchone()[0])
        if damage == "binding":
            db.execute("UPDATE receipts SET request_hash=? WHERE key=?", ("0"*64, key))
        elif damage == "owner":
            db.execute("UPDATE receipts SET account_id=123 WHERE key=?", (key,))
        elif damage == "orphan":
            db.execute("UPDATE receipts SET key=? WHERE key=?", (crisis_v2_snapshots.PREFIX + "unknown", key))
        elif damage == "missing":
            db.execute("DELETE FROM receipts WHERE key=?", (key,))
        elif damage == "capture":
            parent = db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()
            context = json.loads(parent[0])
            context["snapshot_squad"]["squad"][0]["level"] += 1
            db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
        else:
            if damage == "hp":
                body["left_hp"] += 1
            elif damage == "settlement":
                body["settlement_hash"] = "0"*64
            else:
                body["version"] = "unknown"
            if damage != "hp":
                body["hash"] = fingerprint({key: value for key, value in body.items() if key != "hash"})
            db.execute("UPDATE receipts SET result=? WHERE key=?", (json.dumps(body), key))
    before = rows(settings.database_path)
    called = []
    original = Database.initialize

    def observed(self):
        called.append(True)
        return original(self)

    monkeypatch.setattr(Database, "initialize", observed)
    with pytest.raises(ValueError, match="危机合约"):
        Runtime(settings)
    assert called == [] and rows(settings.database_path) == before
