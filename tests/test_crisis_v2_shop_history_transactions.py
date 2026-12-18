"""Historical transactions retain old stock, receipts and failure atomicity."""

import copy
import json
import shutil
import sqlite3

import pytest
from crisis_v2_qa import set_time
from fastapi.testclient import TestClient
from test_crisis_v2_native_shop import LIST, credit, send
from test_crisis_v2_persistence import rows
from test_crisis_v2_shop_history import document, later_base
from test_crisis_v2_shop_source_transactions import saved_ledger

from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.services.backups import _check_compatibility, _configuration_hashes
from terralocal.server.services.runtime import Runtime

FILE = "crisis_v2_shop_history.json"


def install(runtime):
    value = document(runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop)
    (runtime.settings.data_dir / FILE).write_text(json.dumps(value), "utf8")


def test_old_purchase_stays_bound_until_a_new_past_purchase_and_preserves_delta_and_retry(tmp_path):
    runtime, token = later_base(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            old_response = send(client, token, "old-materials").raise_for_status().json()
        old_ledger = saved_ledger(runtime)
        old_metadata = _configuration_hashes(runtime)
        install(runtime)
        expected = rows(runtime.database.path)
        runtime.database.close()
        runtime = Runtime(settings)
        assert rows(runtime.database.path) == expected and saved_ledger(runtime) == old_ledger
        _check_compatibility(runtime, old_metadata)
        set_time(runtime, 1201)
        with TestClient(create_game_app(runtime)) as client:
            listing = send(client, token, "historical-list", path=LIST).raise_for_status().json()
            assert next(row for row in listing["permanent"] if row["goodId"] == "materials")["availCount"] == 2
            assert saved_ledger(runtime) == old_ledger
            assert send(client, token, "old-materials").json() == old_response
            before = runtime.sync(token)["user"]
            first = send(client, token, "past-chair", good="chair").raise_for_status().json()
            from terralocal.server.protocol.delta import apply

            assert apply(before, first["playerDataDelta"]) == runtime.sync(token)["user"]
            assert send(client, token, "past-chair", good="chair").json() == first
        current = saved_ledger(runtime)
        assert current["request_hash"] != old_ledger["request_hash"]
        assert current["result"]["purchases"] == {"materials": 1, "chair": 1}
        assert current["result"]["spent"] == 6
        expected = rows(runtime.database.path)
        runtime.database.close()
        runtime = Runtime(settings)
        assert rows(runtime.database.path) == expected and saved_ledger(runtime) == current
        with TestClient(create_game_app(runtime)) as client:
            assert send(client, token, "old-materials").json() == old_response
            assert send(client, token, "past-chair", good="chair").json() == first
    finally:
        runtime.database.close()


def test_first_purchase_before_the_old_base_time_survives_preflight_and_cold_start(tmp_path):
    runtime, token = later_base(tmp_path)
    settings = runtime.settings
    try:
        install(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        set_time(runtime, 1201)
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            first = send(client, token, "new-past", good="chair").raise_for_status().json()
        assert saved_ledger(runtime)["created_at"] == 1201 < runtime.crisis_v2_native_shop.valid_from
        expected = rows(runtime.database.path)
        runtime.database.close()
        runtime = Runtime(settings)
        assert rows(runtime.database.path) == expected
        with TestClient(create_game_app(runtime)) as client:
            assert send(client, token, "new-past", good="chair").json() == first
    finally:
        runtime.database.close()


def test_hidden_history_offer_and_post_grant_failure_both_roll_back_all_tables(tmp_path, monkeypatch):
    runtime, token = later_base(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            send(client, token, "old-materials").raise_for_status()
        old = saved_ledger(runtime)
        install(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        with TestClient(create_game_app(runtime)) as client:
            set_time(runtime, 1050)
            before = rows(runtime.database.path)
            assert send(client, token, "hidden", good="chair").status_code == 404
            assert rows(runtime.database.path) == before and saved_ledger(runtime) == old
            set_time(runtime, 1201)
            emit = Context.emit

            def fail(ctx, event, **values):
                if event == "CrisisV2ShopPurchased":
                    raise DomainError("QA_HISTORY_FAILURE", "Owned post-grant fault", 409)
                return emit(ctx, event, **values)

            monkeypatch.setattr(Context, "emit", fail)
            before = rows(runtime.database.path)
            rejected = send(client, token, "failed", good="chair")
            assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "QA_HISTORY_FAILURE"
            assert rows(runtime.database.path) == before and saved_ledger(runtime) == old
    finally:
        runtime.database.close()


@pytest.mark.parametrize("damage", ["missing", "date", "source"])
def test_used_history_cannot_disappear_or_change_before_writable_startup(tmp_path, damage):
    runtime, token = later_base(tmp_path / "original")
    settings = runtime.settings
    try:
        install(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        set_time(runtime, 1201)
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            send(client, token, "past-used", good="chair").raise_for_status()
    finally:
        runtime.database.close()
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    for path in settings.data_dir.iterdir():
        if path.name.startswith(("terralocal.sqlite3", ".save-owner.")) or damage == "missing" and path.name == FILE:
            continue
        shutil.copytree(path, candidate / path.name) if path.is_dir() else shutil.copy2(path, candidate / path.name)
    with sqlite3.connect(settings.database_path) as source, sqlite3.connect(candidate / "terralocal.sqlite3") as target:
        source.backup(target)
    if damage != "missing":
        path = candidate / FILE
        value = copy.deepcopy(json.loads(path.read_bytes()))
        if damage == "date":
            value["availability"]["introduced_at"]["chair"] += 1
        else:
            value["source"] += " changed"
        path.write_text(json.dumps(value), "utf8")
    expected = rows(candidate / "terralocal.sqlite3")
    with pytest.raises(ValueError):
        Runtime(settings.model_copy(update={"data_dir": candidate}))
    assert rows(candidate / "terralocal.sqlite3") == expected
