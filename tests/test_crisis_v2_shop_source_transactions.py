"""New goods keep old purchases, then promote only a successful new debit."""

import copy
import json
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from test_crisis_v2_coin_missions import balances
from test_crisis_v2_native_shop import LIST, credit, prepare, send
from test_crisis_v2_persistence import rows
from test_crisis_v2_shop_sources import document

from terralocal.server.domain import crisis_v2_native_shop as shop
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.backups import _check_compatibility, _configuration_hashes
from terralocal.server.services.runtime import Runtime

FILE = "crisis_v2_shop_sources.json"


def test_old_progress_tier_keeps_its_position_when_a_new_offer_promotes_the_ledger(tmp_path):
    runtime, token = prepare(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            original = send(client, token, "old-first-tier", good="operator").raise_for_status().json()
        old = saved_ledger(runtime)
        extend(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        assert saved_ledger(runtime) == old
        with TestClient(create_game_app(runtime)) as client:
            send(client, token, "new-offer", good="extra").raise_for_status()
            assert saved_ledger(runtime)["result"]["purchases"] == {"operator": 1, "extra": 1}
            second = send(client, token, "second-tier", good="operator").raise_for_status().json()
            assert second["items"] == [{"id": "shop-token", "type": "MATERIAL", "count": 1}]
            send(client, token, "third-tier", good="operator").raise_for_status()
            assert send(client, token, "old-first-tier", good="operator").json() == original
            listing = send(client, token, "completed-list", path=LIST).raise_for_status().json()
            assert "operator" not in {row["goodId"] for row in listing["permanent"]}
        promoted = saved_ledger(runtime)
        assert promoted["result"]["purchases"] == {"operator": 3, "extra": 1}
        assert promoted["result"]["spent"] == 10
        runtime.database.close()
        runtime = Runtime(settings)
        assert saved_ledger(runtime) == promoted
        with TestClient(create_game_app(runtime)) as client:
            assert send(client, token, "old-first-tier", good="operator").json() == original
    finally:
        runtime.database.close()


def saved_ledger(runtime):
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.Receipt, (1, shop.LEDGER))
        return {column.name: copy.deepcopy(getattr(row, column.name)) for column in row.__table__.columns}


def extend(runtime):
    value = document(runtime.data, runtime.settings.client_profile, runtime.crisis_v2_native_shop)
    (runtime.settings.data_dir / FILE).write_text(json.dumps(value), "utf8")
    return value


def test_old_purchase_survives_addition_read_and_retry_then_new_purchase_promotes_once(tmp_path):
    runtime, token = prepare(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            original = send(client, token, "old-intent").raise_for_status().json()
        old_catalog = runtime.crisis_v2_native_shop.fingerprint
        old_ledger = saved_ledger(runtime)
        metadata = _configuration_hashes(runtime)
        expected = rows(runtime.database.path)
        extend(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        assert rows(runtime.database.path) == expected
        _check_compatibility(runtime, metadata)
        with pytest.raises(ValueError):
            _check_compatibility(runtime, metadata | {"crisis_v2_native_shop_hash": "f" * 64})
        with TestClient(create_game_app(runtime)) as client:
            listing = send(client, token, "new-list", path=LIST).raise_for_status().json()
            assert next(row for row in listing["permanent"] if row["goodId"] == "materials")["availCount"] == 2
            assert next(row for row in listing["permanent"] if row["goodId"] == "extra")["availCount"] == 2
            assert saved_ledger(runtime) == old_ledger
            assert send(client, token, "old-intent").json() == original
            before = balances(runtime)
            first = send(client, token, "extra-intent", good="extra").raise_for_status().json()
            assert balances(runtime)["shop"] == before["shop"] - 1
            assert balances(runtime)["material"] == before["material"] + 1
            promoted = saved_ledger(runtime)
            assert promoted["request_hash"] != old_catalog
            assert promoted["request_hash"] == promoted["result"]["catalog_hash"] == runtime.crisis_v2_native_shop.fingerprint
            assert promoted["result"]["purchases"] == {"materials": 1, "extra": 1}
            assert send(client, token, "extra-intent", good="extra").json() == first
        runtime.database.close()
        runtime = Runtime(settings)
        assert saved_ledger(runtime) == promoted
        with TestClient(create_game_app(runtime)) as client:
            assert send(client, token, "old-intent").json() == original
            assert send(client, token, "extra-intent", good="extra").json() == first
    finally:
        runtime.database.close()


def test_failed_new_debit_does_not_promote_the_old_binding_or_change_any_table(tmp_path, monkeypatch):
    runtime, token = prepare(tmp_path)
    settings = runtime.settings
    try:
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            send(client, token, "old").raise_for_status()
        old = saved_ledger(runtime)
        extend(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        emit = Context.emit

        def failed_emit(ctx, event, **values):
            if event == "CrisisV2ShopPurchased":
                raise DomainError("QA_SHOP_SOURCE_FAILURE", "owned failure after catalog promotion", 409)
            return emit(ctx, event, **values)

        monkeypatch.setattr(Context, "emit", failed_emit)
        unchanged = rows(runtime.database.path)
        with TestClient(create_game_app(runtime)) as client:
            rejected = send(client, token, "failed-extra", good="extra")
            assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "QA_SHOP_SOURCE_FAILURE"
        assert rows(runtime.database.path) == unchanged and saved_ledger(runtime) == old
        monkeypatch.setattr(Context, "emit", emit)
        with TestClient(create_game_app(runtime)) as client:
            send(client, token, "successful-extra", good="extra").raise_for_status()
        assert saved_ledger(runtime)["result"]["spent"] == 3
    finally:
        runtime.database.close()


@pytest.mark.parametrize("problem", ["missing", "changed-price", "changed-intro"])
def test_used_addition_cannot_disappear_or_change_before_writable_startup(tmp_path, problem):
    runtime, token = prepare(tmp_path / "original")
    settings = runtime.settings
    try:
        extend(runtime)
        runtime.database.close()
        runtime = Runtime(settings)
        with TestClient(create_game_app(runtime)) as client:
            credit(client, token)
            send(client, token, "extra-used", good="extra").raise_for_status()
    finally:
        runtime.database.close()
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    for path in settings.data_dir.iterdir():
        if path.name.startswith(("terralocal.sqlite3", ".save-owner.")) or problem == "missing" and path.name == FILE:
            continue
        shutil.copytree(path, candidate / path.name) if path.is_dir() else shutil.copy2(path, candidate / path.name)
    with sqlite3.connect(settings.database_path) as source, sqlite3.connect(candidate / "terralocal.sqlite3") as target:
        source.backup(target)
    if problem != "missing":
        path = candidate / FILE
        value = json.loads(path.read_text("utf8"))
        if problem == "changed-price":
            value["batches"][0]["permanent"][0]["price"] += 1
        else:
            value["batches"][0]["introduced_at"]["extra"] += 1
        path.write_text(json.dumps(value), "utf8")
    before = rows(candidate / "terralocal.sqlite3")
    alternate = settings.model_copy(update={"data_dir": candidate})
    with pytest.raises(ValueError):
        Runtime(alternate)
    assert rows(candidate / "terralocal.sqlite3") == before
