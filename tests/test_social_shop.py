"""Authored stock, accounting and recovery; not official inventory fixtures."""

import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from conftest import miniature
from fastapi.testclient import TestClient

from terralocal.config import Settings
from terralocal.server.compatibility.profile import native_profile
from terralocal.server.domain.accounts import create_account, login
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.social_credit import period
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.social_shop import MAX_TIME, POLICY, read_catalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import REVISION, SOCIAL_CREDIT_REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000
KINDS = ["GOLD", "CARD_EXP", "MATERIAL", "TKT_RECRUIT", "TKT_INST_FIN"]


def rows(runtime):
    with closing(sqlite3.connect(runtime.database.path)) as db:
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {name: sorted(db.execute('SELECT * FROM "' + name + '"').fetchall(), key=repr) for name in names}


def clock(runtime, at):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def fund(runtime, amount=600, account=1):
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, account)
        ctx.change_item("SOCIAL_PT", amount - ctx.balance("SOCIAL_PT"))


def listing(client, token, key=None):
    return client.post("/shop/getSocialGoodList", json={},
        headers={"secret": token, **({"seqnum": key} if key else {})})


def goods(client, token):
    response = listing(client, token)
    assert response.status_code == 200, response.text
    return response.json()


def buy(client, token, good, count=1, key="buy", **extra):
    return client.post("/shop/buySocialGood", json={"goodId": good, "count": count, **extra},
                       headers={"secret": token, "seqnum": key})


@pytest.fixture
def runtime(tmp_path, request):
    tables = miniature()
    if getattr(request, "param", None) in {"guide", "roster"}:
        from guide_fixture import add_guide_tables

        add_guide_tables(tables)
        if request.param == "roster":
            from roster_mission_fixture import add_roster_tasks

            add_roster_tasks(tables)
    if getattr(request, "param", None) in {"periodic", "periodic-rewards"}:
        from periodic_fixture import mission_table, reward_mission_table

        tables["mission_table"] = (reward_mission_table() if request.param == "periodic-rewards" else mission_table())
        if request.param == "periodic-rewards":
            tables["item_table"]["items"]["ap_supply_test"] = {
                "itemId": "ap_supply_test", "itemType": "AP_SUPPLY", "name": "Authored supply"}
            tables["item_table"]["apSupplies"] = {"ap_supply_test": {"id": "ap_supply_test", "hasTs": True, "ap": 120}}
    items = tables["item_table"]["items"]
    for ident, kind in {"4004": "HGG_SHD", "4005": "LGG_SHD"}.items():
        items[ident] = {"itemId": ident, "itemType": kind, "name": ident}
    for index in range(10):
        key = "shop_item_" + str(index)
        items[key] = {"itemId": key, "itemType": KINDS[index % 5], "name": "Authored " + str(index)}
    for suffix in ("a", "b"):
        tables["character_table"]["char_shop_" + suffix] = copy.deepcopy(tables["character_table"]["char_synthetic"])
        tables["character_table"]["char_shop_" + suffix]["name"] = "Shop operator " + suffix
        tables["charword_table"]["voiceLangDict"]["char_shop_" + suffix] = copy.deepcopy(
            tables["charword_table"]["voiceLangDict"]["char_synthetic"])
        tables["charword_table"]["charDefaultTypeDict"]["char_shop_" + suffix] = "JP"
    groups = [{"id": "creditGroup1", "index": 1, "starts_at": 0, "contracts": [
        {"key": "C1", "order": 1, "character_id": "char_shop_a", "unlock_spend": 0, "price": 100},
        {"key": "C2", "order": 2, "character_id": "char_shop_a", "unlock_spend": 200, "price": 120}]},
        {"id": "creditGroup2", "index": 2, "starts_at": NOW + 172800, "contracts": [
        {"key": "C3", "order": 1, "character_id": "char_shop_b", "unlock_spend": 400, "price": 200},
        {"key": "C4", "order": 2, "character_id": "char_shop_b", "unlock_spend": 600, "price": 240}]}]
    tables["shop_client_table"] = {"creditUnlockGroup": {g["id"]: {"id": g["id"], "index": str(g["index"]),
        "startDateTime": g["starts_at"], "charDict": [{"sortId": c["order"], "charId": c["character_id"],
        "unlockNum": c["unlock_spend"]} for c in g["contracts"]]} for g in groups}}
    tables["gamedata_const"].update(useAssistSocialPt=30, useAssistSocialPtMaxCount=1,
                                    assistBeUsedSocialPt={"1": 20}, creditLimit=300)
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables.items():
        (source / (name + ".json")).write_text(json.dumps(value), "utf8")
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    value = {"schema_version": 1, "policy": POLICY, "gamedata_hash": manifest["hash"],
        "client_profile": native_profile(settings.client_profile), "provenance": ["Authored QA supply, not official"],
        "valid_from": NOW - 86400, "groups": groups, "pool": [{"key": "P" + str(index),
        "item": {"id": "shop_item_" + str(index), "type": KINDS[index % 5], "count": index + 1},
        "price": 100, "rare_discount": 0} for index in range(10)]}
    (settings.data_dir / "social_shop.json").write_text(json.dumps(value), "utf8")
    instance = Runtime(settings)
    with instance.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = "fixed", NOW
        create_account(session, instance.data, "Doctor")
    fund(instance)
    yield instance
    instance.database.close()


def test_native_stock_fields_and_stable_reopening(runtime, client, token):
    first = goods(client, token)
    assert len(first["goodList"]) == 10 and first["creditGroup"] == "creditGroup1"
    assert first["costSocialPoint"] == 0 and first["charPurchase"] == {"char_shop_a": 0, "char_shop_b": 0}
    assert first["goodList"][0]["item"] == {"id": "char_shop_a", "type": "CHAR", "count": 1}
    assert 3 <= sum(r["discount"] > 0 for r in first["goodList"]) <= 7
    assert {r["goodId"] for r in first["goodList"]} == {r["goodId"] for r in goods(client, token)["goodList"]}
    assert len({r["goodId"] for r in first["goodList"]}) == 10
    for row in first["goodList"]:
        assert set(row) == {"goodId", "displayName", "item", "price", "originPrice", "discount", "availCount", "slotItem"}
        assert row["slotItem"] is None and row["availCount"] == 1
        assert row["price"] == row["originPrice"] * (1 - row["discount"])
    with runtime.database.transaction(write=False) as session:
        assert len(session.query(m.SocialShopDay).all()) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_each_material_type_cost_delta_inventory_and_exact_retry(runtime, client, token, kind):
    offer = next(r for r in goods(client, token)["goodList"] if r["item"]["type"] == kind)
    before = runtime.sync(token)["user"]
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        wallet, inventory = ctx.balance("SOCIAL_PT"), ctx.balance(offer["item"]["id"])
    response = buy(client, token, offer["goodId"])
    assert response.status_code == 200, response.text
    assert response.json()["items"] == [offer["item"]]
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert buy(client, token, offer["goodId"]).json() == response.json()
    assert buy(client, token, offer["goodId"], key="different").status_code == 409
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        assert ctx.balance("SOCIAL_PT") == wallet - offer["price"]
        assert ctx.balance(offer["item"]["id"]) == inventory + offer["item"]["count"]
    assert goods(client, token)["costSocialPoint"] == offer["price"]
    assert runtime.sync(token)["user"]["shop"]["SOCIAL"] == {"info": [{"id": offer["goodId"], "count": 1}]}


def test_contract_uses_normal_acquisition_and_unlock_waits_for_next_day(runtime, client, token):
    first = goods(client, token)["goodList"]
    response = buy(client, token, first[0]["goodId"], key="contract-1")
    assert response.status_code == 200 and response.json()["items"][0]["charGet"]["isNew"]
    normal = next(r for r in first[1:] if r["price"] == 100)
    assert buy(client, token, normal["goodId"], key="ordinary").status_code == 200
    assert goods(client, token)["goodList"][0]["goodId"] == first[0]["goodId"]
    clock(runtime, NOW + 86400)
    second = goods(client, token)
    assert second["costSocialPoint"] == 200 and second["charPurchase"]["char_shop_a"] == 1
    assert second["goodList"][0]["goodId"] != first[0]["goodId"]
    response = buy(client, token, second["goodList"][0]["goodId"], key="contract-2")
    assert response.status_code == 200
    assert not response.json()["items"][0]["charGet"]["isNew"]
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Operator).filter_by(account_id=1, char_id="char_shop_a").one().potential == 0
        assert Context(session, runtime.data, 1).balance("token") == 1


def test_unsold_contract_carries_but_ordinary_stock_expires_and_failed_refresh_rolls_back(runtime, client, token):
    initial = goods(client, token)["goodList"]
    clock(runtime, NOW + 86400)
    before = rows(runtime)
    assert buy(client, token, initial[1]["goodId"], key="stale").status_code == 409
    assert rows(runtime) == before
    today = goods(client, token)["goodList"]
    assert today[0] == initial[0] and not ({r["goodId"] for r in today[1:]} & {r["goodId"] for r in initial[1:]})
    assert buy(client, token, today[0]["goodId"]).status_code == 200
    assert goods(client, token)["charPurchase"]["char_shop_a"] == 1


def test_parallel_purchases_and_idempotency_conflict(runtime, client, token):
    offers = goods(client, token)["goodList"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda i: buy(client, token, offers[1]["goodId"], key="parallel-" + str(i)), range(4)))
    assert sorted(r.status_code for r in replies) == [200, 409, 409, 409]
    with ThreadPoolExecutor(max_workers=4) as pool:
        repeated = list(pool.map(lambda _: buy(client, token, offers[2]["goodId"], key="same-key"), range(4)))
    assert all(r.status_code == 200 and r.json() == repeated[0].json() for r in repeated)
    assert buy(client, token, offers[3]["goodId"], key="same-key").status_code == 409
    with runtime.database.transaction(write=False) as session:
        assert len(session.query(m.SocialShopPurchase).all()) == 2


@pytest.mark.parametrize("count,status", [(0, 422), (-1, 422), (True, 422), (2, 409)])
def test_count_cannot_buy_multiple_stocks(runtime, client, token, count, status):
    offer = goods(client, token)["goodList"][1]
    before = rows(runtime)
    assert buy(client, token, offer["goodId"], count=count).status_code == status
    assert rows(runtime) == before


def test_forged_price_cross_account_and_insufficient_credit_roll_back(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    before = rows(runtime)
    assert buy(client, token, offer["goodId"], price=0).status_code == 422 and rows(runtime) == before
    with runtime.database.transaction() as session:
        create_account(session, runtime.data, "Other")
        other = login(session, runtime.settings, name="Other")["secret"]
    before = rows(runtime)
    assert buy(client, other, offer["goodId"]).status_code == 409 and rows(runtime) == before
    fund(runtime, 0)
    before = rows(runtime)
    response = buy(client, token, offer["goodId"], key="empty-wallet")
    assert response.status_code == 400 and response.json()["error"]["code"] == "INSUFFICIENT_ITEM"
    assert rows(runtime) == before


def test_award_failure_rolls_back_wallet_stock_spend_calendar_and_receipt(runtime, client, token, monkeypatch):
    offer = goods(client, token)["goodList"][1]
    original = Context.rewards

    def broken(ctx, entries, multiplier=1):
        original(ctx, entries, multiplier)
        raise DomainError("AUTHORED_SHOP_FAULT", "Fault after award", 503)

    before = rows(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(Context, "rewards", broken)
        response = buy(client, token, offer["goodId"], key="fault")
    assert response.status_code == 503 and rows(runtime) == before
    assert buy(client, token, offer["goodId"], key="fault").status_code == 200


def test_04_boundary_rewind_new_group_and_maximum_day(runtime, client, token):
    initial = goods(client, token)["goodList"]
    boundary = ((NOW + 14400) // 86400 + 1) * 86400 - 14400
    clock(runtime, boundary - 1)
    assert goods(client, token)["goodList"] == initial
    clock(runtime, boundary)
    assert goods(client, token)["goodList"][1]["goodId"] != initial[1]["goodId"]
    clock(runtime, boundary - 1)
    before = rows(runtime)
    assert listing(client, token).status_code == 409 and rows(runtime) == before
    clock(runtime, NOW + 172800)
    assert goods(client, token)["creditGroup"] == "creditGroup2"
    clock(runtime, MAX_TIME)
    assert len(goods(client, token)["goodList"]) == 10


def test_refresh_reports_capacity_and_full_delta_clears_previous_day_counts(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    before = runtime.sync(token)["user"]
    response = client.post("/shop/getGoodPurchaseState", json={"goodIdMap": {"SOCIAL": [offer["goodId"]]}},
                           headers={"secret": token})
    assert response.status_code == 200 and response.json()["result"][offer["goodId"]] == 1
    clock(runtime, NOW + 86400)
    response = listing(client, token)
    assert response.status_code == 200
    after = runtime.sync(token)["user"]
    # Other calendar modules have independent refresh contracts; check complete
    # before/after at this fixed timestamp, and stale shop baseline convergence.
    assert apply(before, response.json()["playerDataDelta"])["shop"] == after["shop"]
    assert after["shop"]["SOCIAL"] == {"info": []}
    state = client.post("/shop/getGoodPurchaseState", json={"goodIdMap": {"SOCIAL": [offer["goodId"]]}},
                        headers={"secret": token})
    assert state.status_code == 200 and state.json()["result"][offer["goodId"]] == 0


@pytest.mark.parametrize("change", ["day", "purchase", "spent", "counter", "identity", "missing-source", "missing-purchase", "partial-tables"])
def test_bad_history_is_refused_read_only_before_startup(runtime, client, token, change):
    offer = goods(client, token)["goodList"][1]
    assert buy(client, token, offer["goodId"]).status_code == 200
    with runtime.database.transaction() as session:
        if change == "day":
            row = session.get(m.SocialShopDay, (1, period(NOW)))
            value = copy.deepcopy(row.definition)
            value["goods"][1]["price"] += 1
            row.definition, row.definition_hash = value, fingerprint(value)
        elif change == "purchase":
            row = session.get(m.SocialShopPurchase, (1, offer["goodId"]))
            row.amount += 1
        elif change == "spent":
            session.get(m.SocialShopAccount, 1).spent += 1
        elif change == "counter":
            session.get(m.ShopState, (1, "SOCIAL", offer["goodId"], period(NOW))).bought = 0
        elif change == "identity":
            session.get(m.SocialShopAccount, 1).uid = "another-owner"
        elif change == "missing-purchase":
            session.delete(session.get(m.SocialShopPurchase, (1, offer["goodId"])))
    if change == "missing-source":
        (runtime.settings.data_dir / "social_shop.json").rename(runtime.settings.data_dir / "preserved-social-source.json")
    elif change == "partial-tables":
        with closing(sqlite3.connect(runtime.database.path)) as db:
            db.execute("DROP TABLE social_shop_days")
            db.commit()
    before = rows(runtime)
    runtime.database.close()
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_cold_replay_retains_purchase_daily_stock_and_all_business_rows(runtime, client, token):
    first = goods(client, token)
    response = buy(client, token, first["goodList"][1]["goodId"])
    assert response.status_code == 200
    before, view = rows(runtime), runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before and cold.sync(token)["user"] == view
        with TestClient(create_game_app(cold)) as viewer:
            assert buy(viewer, token, first["goodList"][1]["goodId"]).json() == response.json()
            assert goods(viewer, token)["goodList"] == first["goodList"]
    finally:
        cold.database.close()


def test_additive_migration_keeps_0060_rows_and_missing_credit_tables_are_not_recreated(runtime):
    with closing(sqlite3.connect(runtime.database.path)) as db:
        for name in ("social_shop_accounts", "social_shop_days", "social_shop_purchases"):
            db.execute('DROP TABLE "' + name + '"')
        db.execute("UPDATE alembic_version SET version_num=?", (SOCIAL_CREDIT_REVISION,))
        db.commit()
    before = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        after = rows(cold)
        assert after["alembic_version"] == [(REVISION,)]
        assert all(after[k] == value for k, value in before.items() if k != "alembic_version")
        assert set(after) - set(before) == {"social_shop_accounts", "social_shop_days", "social_shop_purchases"}
    finally:
        cold.database.close()


@pytest.mark.parametrize("change", ["reference", "group", "profile", "rounding", "duplicate", "rare"])
def test_catalog_rejects_wrong_version_refs_prices_and_unproven_discounts(runtime, tmp_path, change):
    value = runtime.data.social_shop_catalog.model_dump()
    if change == "reference":
        value["pool"][0]["item"]["id"] = "missing"
    elif change == "group":
        value["groups"][0]["contracts"][0]["unlock_spend"] = 1
    elif change == "profile":
        value["client_profile"] = "another-profile"
    elif change == "rounding":
        value["pool"][0]["price"] = 101
    elif change == "duplicate":
        value["pool"][1]["key"] = value["pool"][0]["key"]
    else:
        value["pool"][0]["rare_discount"] = 99
    path = tmp_path / "candidate.json"
    path.write_text(json.dumps(value), "utf8")
    with pytest.raises((ValueError, DomainError)):
        read_catalog(path, runtime.data, runtime.protocol_profile)


def test_without_catalog_is_explicitly_unavailable(runtime, client, token):
    runtime.data.social_shop_catalog = None
    before = rows(runtime)
    assert listing(client, token).status_code == 503 and rows(runtime) == before


def test_full_authored_contract_sequence_and_thresholds(runtime, client, token):
    for index, expected in enumerate(("C1", "C2", "C3", "C4")):
        clock(runtime, NOW + index * 86400)
        fund(runtime, 600)
        stock = goods(client, token)
        contract = stock["goodList"][0]
        assert contract["goodId"].endswith("_" + expected)
        assert buy(client, token, contract["goodId"], key=expected).status_code == 200
        if index < 3:
            ordinary = next(r for r in stock["goodList"][1:] if r["price"] == 100)
            assert buy(client, token, ordinary["goodId"], key="spend-" + str(index)).status_code == 200
    clock(runtime, NOW + 4 * 86400)
    final = goods(client, token)
    assert len(final["goodList"]) == 10 and all(r["item"]["type"] != "CHAR" for r in final["goodList"])
    assert final["charPurchase"] == {"char_shop_a": 2, "char_shop_b": 2}


def test_declared_0061_cannot_silently_recreate_missing_credit_sources(runtime):
    with closing(sqlite3.connect(runtime.database.path)) as db:
        for name in ("social_credit_claims", "social_credit_rollovers", "social_credit_battles", "social_credit_accounts"):
            db.execute('DROP TABLE "' + name + '"')
        db.commit()
    before = rows(runtime)
    runtime.database.close()
    with pytest.raises(ValueError, match="信用版本已声明"):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_legacy_credit_purchases_without_spending_source_are_not_inferred(runtime):
    with runtime.database.transaction() as session:
        session.add(m.ShopState(account_id=1, shop_id="SOCIAL", offer_id="unknown-legacy", period="permanent", bought=1))
    before = rows(runtime)
    runtime.database.close()
    with pytest.raises(ValueError, match="缺少账号来源"):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_missing_declared_shop_tables_are_not_recreated(runtime):
    with closing(sqlite3.connect(runtime.database.path)) as db:
        for name in ("social_shop_days", "social_shop_purchases", "social_shop_accounts"):
            db.execute('DROP TABLE "' + name + '"')
        db.commit()
    before = rows(runtime)
    runtime.database.close()
    with pytest.raises(ValueError, match="版本声明缺少来源表"):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_deleted_account_id_reuse_cannot_reuse_old_stock(runtime, client, token):
    original = goods(client, token)["goodList"][0]["goodId"]
    with runtime.database.transaction() as session:
        previous_uid = session.get(m.Account, 1).uid
        session.delete(session.get(m.Account, 1))
    with runtime.database.transaction() as session:
        replacement = create_account(session, runtime.data, "Replacement")
        assert replacement.id == 1 and replacement.uid != previous_uid
        new_token = login(session, runtime.settings, name="Replacement")["secret"]
    before = rows(runtime)
    assert buy(client, new_token, original).status_code == 409 and rows(runtime) == before
    assert goods(client, new_token)["goodList"][0]["goodId"] != original


def test_account_scoped_retry_after_new_login_cannot_charge_twice(runtime, client, token):
    offer = goods(client, token)["goodList"][1]
    body = {"goodId": offer["goodId"], "count": 1}
    first = client.post("/shop/buySocialGood", json=body,
                        headers={"secret": token, "idempotency-key": "account-purchase"})
    assert first.status_code == 200
    with runtime.database.transaction() as session:
        next_token = login(session, runtime.settings, name="Doctor")["secret"]
    before = rows(runtime)
    repeated = client.post("/shop/buySocialGood", json=body,
                           headers={"secret": next_token, "idempotency-key": "account-purchase"})
    assert repeated.status_code == 200 and repeated.json() == first.json() and rows(runtime) == before


def test_backup_metadata_binds_credit_catalog_without_file_hashes(runtime):
    from terralocal.server.services.backups import _check_compatibility, _configuration_hashes

    configured = _configuration_hashes(runtime)
    assert configured["social_shop_catalog_hash"] == runtime.data.social_shop_catalog.hash
    _check_compatibility(runtime, configured)
    with pytest.raises(ValueError, match="不同的商店目录"):
        _check_compatibility(runtime, {**configured, "social_shop_catalog_hash": "0" * 64})


def test_restore_candidate_checks_credit_history_before_active_replacement(runtime, client, token, monkeypatch):
    from terralocal.server.services import backups

    goods(client, token)
    service = backups.BackupService(runtime)
    snapshot_path = service.directory / "manual-20261218T000000.000000Z.sqlite3"
    runtime.database.backup(snapshot_path)
    with closing(sqlite3.connect(snapshot_path)) as db:
        db.execute("UPDATE social_shop_accounts SET spent=1")
        db.commit()
    snapshot = SimpleNamespace(path=snapshot_path, info=backups._configuration_hashes(runtime))
    # Scope is candidate business validation, not file-integrity or full backup
    # verification. Do not execute the product's file digest under user policy.
    monkeypatch.setattr(backups, "_read_snapshot", lambda *args, **kwargs: snapshot)
    monkeypatch.setattr(backups, "_check_copied_database", lambda *args: None)
    monkeypatch.setattr(backups, "_sha256", lambda *args: pytest.fail("File SHA must not run"))
    before = rows(runtime)
    with pytest.raises(ValueError, match="信用累计消费"):
        service.restore(snapshot_path.name)
    assert rows(runtime) == before
