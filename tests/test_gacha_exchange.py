"""Exchange transactions on owned QA inputs; no official assets or file digests."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_limited_headhunting import POOL
from test_limited_headhunting_transactions import EXPIRY, NOW, SECOND, build_runtime, clock, login

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.gacha_exchange import ExchangeCatalog, write_catalog
from terralocal.server.gamedata.gacha_exchange_sources import compile_loaded
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import REVISION, TIMED_GACHA_VOUCHER_REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def catalog_data(runtime):
    offers = [{"goodId": f"contract_{rarity}_{number}", "startTime": NOW - 86400, "endTime": EXPIRY,
               "availCount": -1, "item": {"id": char, "type": "CHAR", "count": 1},
               "price": price, "sortId": number + (5 - rarity) * 10}
              for rarity, price in ((5, 300), (4, 75))
              for number, char in enumerate(runtime.data.headhunting.pools[POOL]["up"][rarity])]
    model_offers = [{"goodId": key, "startTime": start, "availCount": cap,
                     "item": {"id": "material", "type": "MATERIAL", "count": amount},
                     "price": price, "sortId": number}
                    for number, (key, start, cap, price, amount) in enumerate([
                        ("model_material", NOW - 86400, -1, 35, 2),
                        ("limited_material", NOW - 86400, 2, 10, 1),
                        ("future_material", NOW + 100, -1, 50, 3)])]
    return {"schema_version": 1, "gamedata_hash": IDENTITY, "client_profile": runtime.protocol_profile,
            "catalog_id": "owned-exchange-qa", "provenance": "fixture://owned-explicit-exchange",
            "cycles": [{"shop": "LMTGS", "period": POOL, "poolId": POOL, "currencyId": "coin_qa",
                        "startTime": NOW - 86400, "endTime": EXPIRY, "provenance": "fixture://owned-limited",
                        "newFlag": [offers[0]["goodId"]], "goodList": offers},
                       {"shop": "EPGS", "period": "permanent", "currencyId": "EPGS_COIN",
                        "startTime": NOW - 86400, "provenance": "fixture://owned-model",
                        "newFlag": ["model_material", "future_material"], "goodList": model_offers}]}


def exchange_runtime(path, change=None):
    runtime = build_runtime(path)
    source = catalog_data(runtime)
    second = deepcopy(source["cycles"][0])
    second.update(period=SECOND, poolId=SECOND, currencyId="second_coin")
    for offer in second["goodList"]:
        offer["goodId"] = "second_" + offer["goodId"]
    second["newFlag"] = ["second_" + key for key in second["newFlag"]]
    source["cycles"].append(second)
    if change:
        change(source)
    runtime.database.close()
    (runtime.settings.data_dir / "gacha_exchange.json").write_text(json.dumps(source), encoding="utf-8")
    result = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    result.qa_accepted = runtime.qa_accepted
    with result.database.transaction() as session:
        ctx = Context(session, result.data, 1)
        ctx.change_item("coin_qa", 3000)
        ctx.change_item("EPGS_COIN", 5000)
    return result


@pytest.fixture
def exchange(tmp_path):
    runtime = exchange_runtime(tmp_path)
    yield runtime
    runtime.database.close()


def purchase(client, token, shop="LMTGS", good="contract_4_0", count=1, key="buy", **extra):
    return client.post("/shop/buy" + shop + "Good", headers={"secret": token, "seqnum": str(key)},
                       json={"goodId": good, "count": count, **extra})


def sql_rows(path):
    with sqlite3.connect(path) as db:
        names = sorted(r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'"))
        return {name: list(db.execute('SELECT * FROM "' + name + '" ORDER BY rowid')) for name in names}


def test_native_catalog_price_shape_total_capacity_and_aliases(exchange):
    token = login(exchange)
    state = exchange.sync(token)["user"]
    assert state["shop"]["LMTGS"] == state["shop"]["EPGS"] == {"info": []}
    with TestClient(create_game_app(exchange)) as client:
        limited = client.post("/shop/getLMTGSGoodList", headers={"secret": token}, json={})
        models = client.post("/shop/getEPGSGoodList", headers={"secret": token}, json={})
    assert limited.status_code == models.status_code == 200
    row = next(r for r in limited.json()["goodList"] if r["goodId"] == "contract_4_0")
    assert row["price"] == {"id": "coin_qa", "type": "LMTGS_COIN", "count": 75}
    assert row["availCount"] == -1 and row["endTime"] == EXPIRY
    assert {r["goodId"] for r in models.json()["goodList"]} == {"model_material", "limited_material"}
    assert models.json()["newFlag"] == ["model_material"]
    assert models.json()["goodList"][0]["price"] == 35
    assert "endTime" not in models.json()["goodList"][0]
    assert apply(state, limited.json()["playerDataDelta"]) == state


def test_contract_retries_duplicates_and_new_session_are_atomic(exchange):
    token = login(exchange)
    before = exchange.sync(token)["user"]
    with TestClient(create_game_app(exchange)) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: purchase(client, token, count=2), range(5)))
        assert all(r.status_code == 200 for r in results), [r.text for r in results]
        assert all(r.json() == results[0].json() for r in results)
        replay = purchase(client, login(exchange), count=2)
        conflict = purchase(client, token, count=1)
    assert replay.json() == results[0].json() and conflict.status_code == 409
    after = exchange.sync(token)["user"]
    assert apply(before, results[0].json()["playerDataDelta"]) == after
    assert after["consumable"]["coin_qa"]["1"]["count"] == 2850
    assert after["shop"]["LMTGS"] == {"info": [{"id": "contract_4_0", "count": 2}]}
    assert len(results[0].json()["items"]) == 2
    assert all("charGet" in item for item in results[0].json()["items"])
    with exchange.database.transaction(write=False) as session:
        assert session.query(m.GachaExchangePurchase).count() == 1
        assert session.get(m.LimitedContract, (1, "coin_qa")).spent == 150


def test_conversion_to_models_then_material_purchase_is_one_consistent_delta(exchange):
    token = login(exchange)
    clock(exchange, EXPIRY + 1)
    before = exchange.sync(token)["user"]
    assert before["inventory"]["EPGS_COIN"] == 23000
    with TestClient(create_game_app(exchange)) as client:
        result = purchase(client, token, "EPGS", "model_material", 3)
        listed = client.post("/shop/getEPGSGoodList", headers={"secret": token}, json={})
    assert result.status_code == listed.status_code == 200
    after = exchange.sync(token)["user"]
    assert apply(before, result.json()["playerDataDelta"]) == after
    assert after["inventory"]["EPGS_COIN"] == 22895
    assert after["inventory"]["material"] == before["inventory"].get("material", 0) + 6
    assert result.json()["items"] == [{"id": "material", "type": "MATERIAL", "count": 6}]
    assert next(r for r in listed.json()["goodList"] if r["goodId"] == "model_material")["availCount"] == -1
    clock(exchange, NOW)
    with TestClient(create_game_app(exchange)) as client:
        denied = purchase(client, token, key="rewind")
    assert denied.status_code == 400 and denied.json()["error"]["code"] == "INSUFFICIENT_ITEM"
    assert exchange.sync(token)["user"]["consumable"]["coin_qa"]["1"]["count"] == 0


def test_finite_capacity_counts_and_parallel_requests(exchange):
    token = login(exchange)
    with TestClient(create_game_app(exchange)) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda key: purchase(client, token, "EPGS", "limited_material", key=key), range(5)))
        listed = client.post("/shop/getEPGSGoodList", headers={"secret": token}, json={})
    assert sorted(r.status_code for r in results) == [200, 200, 409, 409, 409]
    assert next(r for r in listed.json()["goodList"] if r["goodId"] == "limited_material")["availCount"] == 2
    assert listed.json()["playerDataDelta"]["modified"]["shop"]["EPGS"] == {
        "info": [{"id": "limited_material", "count": 2}]}


def test_common_purchase_query_preserves_its_actual_seven_shop_contract(exchange):
    token = login(exchange)
    with TestClient(create_game_app(exchange)) as client:
        assert purchase(client, token, "EPGS", "limited_material").status_code == 200
        result = client.post("/shop/getGoodPurchaseState", headers={"secret": token}, json={
            "goodIdMap": {"LMTGS": ["contract_4_0"], "EPGS": ["limited_material", "future_material"]}})
    # Frozen ShopPurchaseState contains only seven other stores. Exchange
    # counters are supplied by their own lists and PlayerShop, not this DTO.
    assert result.status_code == 422, result.text


@pytest.mark.parametrize("case", ["wrong-shop", "future", "expired", "insufficient", "banned", "overflow", "character-batch"])
def test_invalid_purchases_do_not_change_save(exchange, case):
    token, shop, good, count = login(exchange), "LMTGS", "contract_4_0", 1
    if case == "wrong-shop":
        shop = "EPGS"
    elif case == "future":
        shop, good = "EPGS", "future_material"
    elif case == "expired":
        clock(exchange, EXPIRY + 1)
    elif case == "insufficient":
        count = 41
    elif case == "banned":
        with exchange.database.transaction() as session:
            session.get(m.PlayerProfile, 1).flags = {"featureBans": {"shop": [good]}}
    elif case == "overflow":
        count = 2_000_000_000
    else:
        count = 101
    before = exchange.sync(token)["user"]
    with TestClient(create_game_app(exchange)) as client:
        result = purchase(client, token, shop, good, count)
    assert result.status_code in {400, 403, 404, 409}, result.text
    assert exchange.sync(token)["user"] == before
    with exchange.database.transaction(write=False) as session:
        assert session.query(m.GachaExchangePurchase).count() == 0


@pytest.mark.parametrize("extra", [{"price": 1}, {"item": "material"}, {"poolId": POOL}])
def test_purchase_cannot_supply_server_owned_fields(exchange, extra):
    with TestClient(create_game_app(exchange)) as client:
        result = purchase(client, login(exchange), **extra)
    assert result.status_code == 422


def test_receipt_failure_rolls_back_currency_acquisition_and_purchase(exchange):
    token = login(exchange)
    before = exchange.sync(token)["user"]

    def fail(*args):
        raise RuntimeError("owned receipt failure")

    event.listen(m.Receipt, "before_insert", fail)
    try:
        with TestClient(create_game_app(exchange), raise_server_exceptions=False) as client:
            result = purchase(client, token)
        assert result.status_code == 500
    finally:
        event.remove(m.Receipt, "before_insert", fail)
    assert exchange.sync(token)["user"] == before
    with exchange.database.transaction(write=False) as session:
        assert session.query(m.GachaExchangePurchase).count() == 0


def test_accounts_have_independent_wallets_and_counters(exchange):
    with exchange.database.transaction() as session:
        accounts.create_account(session, exchange.data, "SecondExchange")
    token = login(exchange)
    other = login(exchange, "SecondExchange")
    with TestClient(create_game_app(exchange)) as client:
        assert purchase(client, token).status_code == 200
        assert purchase(client, other, key="other").status_code == 400
    assert exchange.sync(other)["user"]["shop"]["LMTGS"] == {"info": []}


def test_cold_restart_and_fresh_sql_restore_preserve_every_table(exchange, tmp_path):
    token = login(exchange)
    with TestClient(create_game_app(exchange)) as client:
        first = purchase(client, token)
        second = purchase(client, token, "EPGS", "model_material", 4, "models")
    assert first.status_code == second.status_code == 200
    before = exchange.sync(token)
    backup = tmp_path / "exchange-backup.sqlite3"
    exchange.database.backup(backup)
    expected = sql_rows(backup)
    assert len(expected) >= 99
    exchange.database.close()
    cold = Runtime(exchange.settings, accepted_snapshot=exchange.qa_accepted)
    try:
        assert cold.sync(token) == before
        with TestClient(create_game_app(cold)) as client:
            assert purchase(client, token).json() == first.json()
        assert sql_rows(cold.settings.database_path) == expected
    finally:
        cold.database.close()
    target = tmp_path / "fresh-recovery" / "data"
    shutil.copytree(exchange.settings.data_dir, target, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
    shutil.copyfile(backup, target / "terralocal.sqlite3")
    accepted = AcceptedDataSnapshot(target / "cache" / IDENTITY, tmp_path / "accepted" / IDENTITY, expected_hash=IDENTITY)
    restored = Runtime(Settings(data_dir=target, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
    try:
        assert restored.sync(token) == before
        assert sql_rows(restored.settings.database_path) == expected
    finally:
        restored.database.close()


@pytest.mark.parametrize("damage", ["catalog-price", "catalog-removed", "count-text", "unit-price", "late-purchase", "definition-bool",
                                   "tables-missing", "purchase-table-missing"])
def test_bad_saved_sources_rejected_read_only_before_migration(exchange, damage):
    token = login(exchange)
    with TestClient(create_game_app(exchange)) as client:
        assert purchase(client, token).status_code == 200
    exchange.database.close()
    path = exchange.settings.data_dir / "gacha_exchange.json"
    if damage.startswith("catalog"):
        value = json.loads(path.read_text("utf-8"))
        if damage == "catalog-price":
            value["cycles"][0]["goodList"][0]["price"] += 1
        else:
            value["cycles"].pop(0)
        path.write_text(json.dumps(value), encoding="utf-8")
    elif damage in {"tables-missing", "purchase-table-missing"}:
        with sqlite3.connect(exchange.settings.database_path) as db:
            db.execute("DROP TABLE gacha_exchange_purchases")
            if damage == "tables-missing":
                db.execute("DROP TABLE gacha_exchange_catalogs")
    else:
        with sqlite3.connect(exchange.settings.database_path) as db:
            if damage == "definition-bool":
                value = json.loads(db.execute("SELECT definition FROM gacha_exchange_catalogs WHERE shop_id='LMTGS'").fetchone()[0])
                value["cycle"]["goodList"][0]["price"] = True
                db.execute("UPDATE gacha_exchange_catalogs SET definition=? WHERE shop_id='LMTGS'", (json.dumps(value),))
            else:
                query = {"count-text": "count='broken'", "unit-price": "unit_price=1", "late-purchase": f"created_at={EXPIRY+1}"}[damage]
                db.execute("PRAGMA ignore_check_constraints=ON")  # Deliberately corrupt only the owned QA copy.
                db.execute("UPDATE gacha_exchange_purchases SET " + query)
    before = exchange.settings.database_path.read_bytes()
    with pytest.raises(DomainError, match="兑换"):
        Runtime(exchange.settings, accepted_snapshot=exchange.qa_accepted)
    assert exchange.settings.database_path.read_bytes() == before


def test_missing_active_catalog_is_explicit_but_closed_store_can_be_empty(tmp_path):
    runtime = build_runtime(tmp_path)
    try:
        token = login(runtime)
        with TestClient(create_game_app(runtime)) as client:
            active = client.post("/shop/getLMTGSGoodList", headers={"secret": token}, json={})
            models = client.post("/shop/getEPGSGoodList", headers={"secret": token}, json={})
            assert active.status_code == models.status_code == 503
            clock(runtime, EXPIRY + 1)
            closed = client.post("/shop/getLMTGSGoodList", headers={"secret": token}, json={})
        assert closed.status_code == 200 and closed.json()["goodList"] == []
    finally:
        runtime.database.close()


def test_0048_migration_only_adds_empty_exchange_tables(tmp_path):
    runtime = build_runtime(tmp_path)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE gacha_exchange_purchases")
        db.execute("DROP TABLE gacha_exchange_catalogs")
        db.execute("UPDATE alembic_version SET version_num=?", (TIMED_GACHA_VOUCHER_REVISION,))
    old = sql_rows(runtime.settings.database_path)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        actual = sql_rows(runtime.settings.database_path)
        assert actual.pop("gacha_exchange_catalogs") == actual.pop("gacha_exchange_purchases") == []
        assert actual.pop("alembic_version") == [(REVISION,)]
        old.pop("alembic_version")
        assert actual == old
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["pool", "coin", "window", "missing-up", "duplicate", "wallet", "model-reset", "bool-price", "item-type"])
def test_catalog_requires_exact_source_bindings(tmp_path, damage):
    runtime = build_runtime(tmp_path)
    try:
        value = catalog_data(runtime)
        first = value["cycles"][0]
        if damage == "pool":
            first["poolId"] = "unknown"
        elif damage == "coin":
            first["currencyId"] = "second_coin"
        elif damage == "window":
            first["endTime"] += 1
        elif damage == "missing-up":
            first["goodList"].pop()
        elif damage == "duplicate":
            first["goodList"].append(deepcopy(first["goodList"][0]))
        elif damage == "wallet":
            value["cycles"][1]["currencyId"] = "4006"
        elif damage == "model-reset":
            value["cycles"][1]["period"] = "month"
        elif damage == "bool-price":
            first["goodList"][0]["price"] = True
        else:
            value["cycles"][1]["goodList"][0]["item"]["type"] = "CHAR"
        with pytest.raises(ValueError):
            ExchangeCatalog.model_validate(value).validate_data(runtime.data, runtime.protocol_profile)
    finally:
        runtime.database.close()


def test_loaded_compiler_uses_explicit_prices_and_opaque_ids(tmp_path):
    runtime = build_runtime(tmp_path)
    try:
        definition = next(p for p in runtime.data.table("gacha_table")["gachaPoolClient"] if p["gachaPoolId"] == POOL)
        capture = {"poolId": POOL, "poolName": definition.get("gachaPoolName"), "source": "fixture://explicit",
                   "availCount": -1, "offers": [{"name": char, "price": price}
                    for rarity, price in ((5, 300), (4, 75)) for char in runtime.data.headhunting.pools[POOL]["up"][rarity]]}
        result = compile_loaded(runtime.data, runtime.protocol_profile, limited=[capture], epgs=None,
                                catalog_id="loaded-qa", provenance="fixture://owned")
        assert all(row.goodId.startswith("tl_" + POOL) for row in result.cycles[0].goodList)
        shadowed = SimpleNamespace(manifest=runtime.data.manifest, table=runtime.data.table,
            item=runtime.data.item, character=runtime.data.character, headhunting=runtime.data.headhunting,
            characters={**runtime.data.characters, "trap_qa": {"name": capture["offers"][0]["name"], "rarity": "TIER_1"}})
        assert compile_loaded(shadowed, runtime.protocol_profile, limited=[capture], epgs=None,
                              catalog_id="loaded-qa", provenance="fixture://owned") == result
        capture["offers"][0].pop("price")
        with pytest.raises(ValueError, match="单价"):
            compile_loaded(runtime.data, runtime.protocol_profile, limited=[capture], epgs=None,
                           catalog_id="loaded-qa", provenance="fixture://owned")
    finally:
        runtime.database.close()


def test_catalog_activation_preserves_old_files_and_rejects_admitted_change(exchange, tmp_path):
    source = exchange.gacha_exchange_catalog
    destination = tmp_path / "new-catalog-target"
    first = write_catalog(source, destination)
    first_raw = first.read_bytes()
    second = source.model_copy(update={"catalog_id": "owned-second-metadata"})
    second_saved = write_catalog(second, destination)
    assert first != second_saved and first.read_bytes() == first_raw
    assert any(path.read_bytes() == first_raw for path in (destination / "gacha-exchange-catalogs").glob("previous-*.json"))
    changed = source.model_dump()
    changed["cycles"][0]["goodList"][0]["price"] += 1
    changed = ExchangeCatalog.model_validate(changed)
    original = (exchange.settings.data_dir / "gacha_exchange.json").read_bytes()
    with pytest.raises(DomainError):
        write_catalog(changed, exchange.settings.data_dir)
    assert (exchange.settings.data_dir / "gacha_exchange.json").read_bytes() == original


def test_exchange_cli_show_and_dry_run_use_selected_accepted_reference(exchange, tmp_path, monkeypatch, capsys):
    from terralocal import cli

    monkeypatch.setattr(cli, "load_settings", lambda _: exchange.settings)
    reference = str(tmp_path / "accepted" / IDENTITY)
    monkeypatch.setattr("sys.argv", ["terralocal", "exchange", "show", "--accepted-reference", reference])
    assert cli.main() == 0
    assert len(json.loads(capsys.readouterr().out)["cycles"]) == 3
    before = sql_rows(exchange.settings.database_path)
    path = exchange.settings.data_dir / "gacha_exchange.json"
    monkeypatch.setattr("sys.argv", ["terralocal", "exchange", "import", str(path), "--dry-run", "--accepted-reference", reference])
    assert cli.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["dry_run"] and result["snapshot"] is None and not result["restart_required"]
    assert sql_rows(exchange.settings.database_path) == before
