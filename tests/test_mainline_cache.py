"""Explicit local cache grants; no simulated official compensation source."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_mainline_records import build_runtime, login

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts, mainline_cache
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAINLINE_MISSION_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def cache_runtime(tmp_path):
    runtime, accepted, _ = build_runtime(tmp_path)
    runtime.qa_accepted = accepted
    yield runtime
    runtime.database.close()


def deposit(runtime, source="repair-1", rewards=None, reason="Explicit local repair", account_id=1):
    with runtime.database.transaction() as session:
        return mainline_cache.queue(Context(session, runtime.data, account_id), source, reason,
            [{"id": "4001", "count": 7}, {"id": "material", "count": 2}] if rewards is None else rewards)


def claim(client, token, key="cache-1", body=None):
    return client.post("/quest/getMainlineCache", headers={"secret": token, "seqnum": key},
                       json={} if body is None else body)


def test_claim_is_concurrent_atomic_and_retry_safe_with_new_deposits(cache_runtime):
    runtime = cache_runtime
    token = login(runtime)
    untouched = runtime.sync(token)["user"]
    assert deposit(runtime)["created"] is True
    assert deposit(runtime)["created"] is False
    before = runtime.sync(token)["user"]
    assert before["inventory"] == untouched["inventory"]
    assert before["status"] == untouched["status"]
    assert before["mainline"]["cache"] == [{"id": "4001", "type": "GOLD", "count": 7},
                                           {"id": "material", "type": "MATERIAL", "count": 2}]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: claim(client, token), range(6)))
        assert all(r.status_code == 200 for r in results)
        result = results[0].json()
        assert all(r.json() == result for r in results)
        assert result["items"] == before["mainline"]["cache"]
        after = runtime.sync(token)["user"]
        assert apply(before, result["playerDataDelta"]) == after
        assert after["mainline"]["cache"] == []
        assert after["status"]["gold"] == before["status"]["gold"] + 7
        assert after["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 2
        assert after["dungeon"] == untouched["dungeon"]
        assert after["mainline"]["record"] == {}
        assert deposit(runtime)["claimed"] is True
        assert claim(client, token, "empty").json()["items"] == []
        deposit(runtime, "repair-2", [{"id": "material", "count": 3}])
        assert claim(client, token).json() == result  # Old receipt cannot claim a new deposit.
        assert len(runtime.sync(token)["user"]["mainline"]["cache"]) == 1
        assert claim(client, token, "new-deposit").json()["items"] == [
            {"id": "material", "type": "MATERIAL", "count": 3}]
    with runtime.database.transaction(write=False) as session:
        assert all(r.claimed_at == 1_800_000_000 for r in session.query(m.MainlineCacheGrant))
        assert session.query(m.AuditLog).filter_by(action=mainline_cache.AUDIT_ACTION).count() == 2
        assert session.query(m.Receipt).count() == 3


def test_pending_restart_full_runtime_sql_restore_and_account_isolation(cache_runtime, tmp_path):
    runtime = cache_runtime
    token = login(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherCacheDoctor")
    other = login(runtime, "OtherCacheDoctor")
    deposit(runtime)
    expected = runtime.sync(token)["user"]
    assert runtime.sync(other)["user"]["mainline"]["cache"] == []
    backup = runtime.database.backup(tmp_path / "backup/cache.sqlite3")
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"] == expected
        with TestClient(create_game_app(cold)) as client:
            assert claim(client, other).json()["items"] == []
            assert cold.sync(token)["user"] == expected
            assert claim(client, token).json()["items"] == expected["mainline"]["cache"]
    finally:
        cold.database.close()
    # A distinct complete Runtime recovers the unclaimed snapshot and its audit.
    target = tmp_path / "restored"
    shutil.copytree(runtime.settings.data_dir / "cache", target / "cache")
    settings = runtime.settings.model_copy(update={"data_dir": target})
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    settings.database_path.write_bytes(backup.read_bytes())
    from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot

    accepted = AcceptedDataSnapshot(target / "cache" / runtime.data.manifest["hash"],
        tmp_path / "accepted" / runtime.data.manifest["hash"], expected_hash=runtime.data.manifest["hash"])
    recovered = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert recovered.sync(token)["user"] == expected
        with TestClient(create_game_app(recovered)) as client:
            assert claim(client, token).json()["items"] == expected["mainline"]["cache"]
    finally:
        recovered.database.close()


def test_admin_deposit_is_csrf_protected_audited_and_visible(cache_runtime):
    runtime = cache_runtime
    token = login(runtime)
    with TestClient(create_admin_app(runtime), base_url="http://127.0.0.1:8080") as client:
        csrf = client.get("/api/session").json()["csrf"]
        command = {"accountId": 1, "action": "queue-mainline-cache", "id": "repair-from-admin",
                   "title": "Documented local correction", "rewards": [{"id": "material", "count": 4}]}
        assert client.post("/api/gm", json=command).status_code == 403
        headers = {"x-csrf-token": csrf}
        response = client.post("/api/gm", json=command, headers=headers)
        assert response.status_code == 200 and response.json()["cache"]["created"] is True
        assert client.post("/api/gm", json=command, headers=headers).json()["cache"]["created"] is False
        logs = client.get("/api/logs").json()["audit"]
        assert sum(r["action"] == mainline_cache.AUDIT_ACTION for r in logs) == 1
        assert sum(r["action"] == "queue-mainline-cache" for r in logs) == 2
    assert runtime.sync(token)["user"]["mainline"]["cache"] == [
        {"id": "material", "type": "MATERIAL", "count": 4}]


@pytest.mark.parametrize("change", ["source", "reason", "empty", "duplicate", "negative", "bool",
                                    "unknown", "special", "extra", "conflict"])
def test_invalid_deposit_preserves_grants_audit_and_inventory(cache_runtime, change):
    runtime = cache_runtime
    token = login(runtime)
    deposit(runtime)
    before = runtime.sync(token)["user"]
    source, reason, rewards = "repair-2", "Explicit local repair", [{"id": "material", "count": 1}]
    if change == "source":
        source = "bad source"
    elif change == "reason":
        reason = "   "
    elif change == "empty":
        rewards = []
    elif change == "duplicate":
        rewards *= 2
    elif change in {"negative", "bool"}:
        rewards[0]["count"] = -1 if change == "negative" else True
    elif change in {"unknown", "special"}:
        rewards[0]["id"] = "unknown" if change == "unknown" else "permit"
    elif change == "extra":
        rewards[0]["type"] = "MATERIAL"
    else:
        source = "repair-1"
    with pytest.raises(DomainError):
        deposit(runtime, source, rewards, reason)
    assert runtime.sync(token)["user"] == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineCacheGrant).count() == 1
        assert session.query(m.AuditLog).filter_by(action=mainline_cache.AUDIT_ACTION).count() == 1


@pytest.mark.parametrize("failure", ["overflow", "receipt"])
def test_failed_claim_rolls_back_every_award_and_pending_state(cache_runtime, failure):
    runtime = cache_runtime
    token = login(runtime)
    if failure == "overflow":
        with runtime.database.transaction() as session:
            Context(session, runtime.data, 1).change_item("material", 1_999_999_999)
    deposit(runtime)
    before = runtime.sync(token)["user"]

    def reject_receipt(connection, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO receipts"):
            raise RuntimeError("Owned injected receipt fault")

    if failure == "receipt":
        event.listen(runtime.database.engine, "before_cursor_execute", reject_receipt)
    try:
        with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
            response = claim(client, token)
            assert response.status_code == (400 if failure == "overflow" else 500)
    finally:
        if failure == "receipt":
            event.remove(runtime.database.engine, "before_cursor_execute", reject_receipt)
    assert runtime.sync(token)["user"] == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineCacheGrant).one().claimed_at is None
        assert session.query(m.Receipt).count() == 0


@pytest.mark.parametrize("damage", ["table", "row", "audit", "reward", "version", "policy", "owner", "time", "time-type"])
def test_corrupt_cache_fails_read_only_before_migration(cache_runtime, damage):
    runtime = cache_runtime
    deposit(runtime)
    if damage == "time-type":
        deposit(runtime, "repair-2")
    runtime.database.close()
    path = runtime.settings.database_path
    with sqlite3.connect(path) as db:
        if damage == "table":
            db.execute("DROP TABLE mainline_cache_grants")
        elif damage == "row":
            db.execute("DELETE FROM mainline_cache_grants")
        elif damage == "audit":
            db.execute("DELETE FROM audit_log WHERE action=?", (mainline_cache.AUDIT_ACTION,))
        elif damage == "reward":
            db.execute("UPDATE mainline_cache_grants SET rewards=?", (json.dumps([
                {"id": "material", "type": "MATERIAL", "count": 999}]),))
        elif damage == "version":
            db.execute("UPDATE mainline_cache_grants SET gamedata_hash=?", ("b" * 64,))
        elif damage == "policy":
            db.execute("UPDATE mainline_cache_grants SET policy='unknown'")
        elif damage == "owner":
            db.execute("UPDATE mainline_cache_grants SET account_id=999")
        elif damage == "time":
            db.execute("UPDATE mainline_cache_grants SET created_at=created_at+1")
        else:
            db.execute("UPDATE mainline_cache_grants SET created_at='invalid' WHERE source_id='repair-1'")
    before = path.read_bytes()
    with pytest.raises((ValueError, DomainError)):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert path.read_bytes() == before


def test_0045_upgrade_adds_empty_cache_without_inventing_old_compensation(cache_runtime):
    runtime = cache_runtime
    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="record_easy", unlocked=True,
                                    stars=3, clear_count=1, start_count=1, first_clear_claimed=True))
    runtime.database.close()
    path = runtime.settings.database_path
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE mainline_cache_grants")
        db.execute("UPDATE alembic_version SET version_num=?", (MAINLINE_MISSION_REVISION,))
        old = {name: list(db.execute(f'SELECT * FROM "{name}"')) for name, in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name!='alembic_version'")}
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == REVISION
            assert db.execute("SELECT count(*) FROM mainline_cache_grants").fetchone()[0] == 0
            assert all(list(db.execute(f'SELECT * FROM "{name}"')) == rows for name, rows in old.items())
    finally:
        cold.database.close()


@pytest.mark.parametrize("body", [{"stageId": "record_easy"}, {"items": []}, {"all": True}])
def test_native_cache_request_has_no_selection_fields(cache_runtime, body):
    runtime = cache_runtime
    token = login(runtime)
    deposit(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token, body=body).status_code == 422
        assert client.post("/quest/getMainlineCache", json={}, headers={"seqnum": "unauthenticated"}).status_code == 401
    assert runtime.sync(token)["user"] == before


def test_furniture_exp_and_regular_items_use_their_domain_ownership(cache_runtime):
    runtime = cache_runtime
    token = login(runtime)
    deposit(runtime, rewards=[{"id": "furn_synthetic", "count": 2}, {"id": "2001", "count": 3},
                              {"id": "5001", "count": 5}])
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        result = claim(client, token)
        assert result.status_code == 200
        after = runtime.sync(token)["user"]
        assert apply(before, result.json()["playerDataDelta"]) == after
        assert result.json()["items"] == [{"id": "furn_synthetic", "type": "FURN", "count": 2},
            {"id": "2001", "type": "CARD_EXP", "count": 3}, {"id": "5001", "type": "EXP_PLAYER", "count": 5}]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.OwnedFurniture, (1, "furn_synthetic")).count == 2
        assert session.get(m.InventoryItem, (1, "furn_synthetic")) is None
        assert session.get(m.InventoryItem, (1, "5001")) is None
        assert session.get(m.PlayerProfile, 1).exp == 5


def test_pending_capacity_and_claimed_number_cannot_be_reused(cache_runtime, monkeypatch):
    runtime = cache_runtime
    token = login(runtime)
    monkeypatch.setattr(mainline_cache, "MAX_PENDING_ITEMS", 2)
    deposit(runtime)
    with pytest.raises(DomainError, match="过多"):
        deposit(runtime, "extra", [{"id": "material", "count": 1}])
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client, token).status_code == 200
    assert deposit(runtime)["created"] is False
    with pytest.raises(DomainError, match="相同补发编号"):
        deposit(runtime, reason="Changed after claim")
    deposit(runtime, "extra", [{"id": "material", "count": 1}])
    assert runtime.sync(token)["user"]["mainline"]["cache"] == [
        {"id": "material", "type": "MATERIAL", "count": 1}]


def test_concurrent_distinct_sequences_only_pay_pending_grants_once(cache_runtime):
    runtime = cache_runtime
    token = login(runtime)
    deposit(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda i: claim(client, token, f"parallel-{i}"), range(5)))
    assert all(r.status_code == 200 for r in results)
    assert sum(bool(r.json()["items"]) for r in results) == 1
    after = runtime.sync(token)["user"]
    assert after["status"]["gold"] == before["status"]["gold"] + 7
    assert after["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 2
    assert after["mainline"]["cache"] == []


def test_failed_gm_insert_rolls_back_its_original_audit(cache_runtime):
    runtime = cache_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]

    def reject_grant(connection, cursor, statement, parameters, context, many):
        if statement.startswith("INSERT INTO mainline_cache_grants"):
            raise RuntimeError("Owned injected grant fault")

    event.listen(runtime.database.engine, "before_cursor_execute", reject_grant)
    try:
        with pytest.raises(RuntimeError, match="injected grant"):
            deposit(runtime)
    finally:
        event.remove(runtime.database.engine, "before_cursor_execute", reject_grant)
    assert runtime.sync(token)["user"] == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MainlineCacheGrant).count() == 0
        assert session.query(m.AuditLog).filter_by(action=mainline_cache.AUDIT_ACTION).count() == 0


def test_existing_cache_cannot_detach_from_its_original_data(cache_runtime):
    from types import SimpleNamespace

    runtime = cache_runtime
    deposit(runtime)
    runtime.database.close()
    path = runtime.settings.database_path
    before = path.read_bytes()
    with pytest.raises(ValueError, match="来源、版本"):
        mainline_cache.preflight(SimpleNamespace(manifest={"tables": {}}), path)
    assert path.read_bytes() == before
