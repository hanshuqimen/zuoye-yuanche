"""Actual attachment transactions on owned AP facts, including honest old claims."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin_transactions import checkin_tables
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login
from test_native_mail import post, receive, seed

from terralocal.config import Settings
from terralocal.server.domain import accounts, mail
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mail_attachments import EVENT, LEGACY, POLICY, TABLE
from terralocal.server.gamedata.instant_ap import SOURCES, catalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAIL_CAMPAIGN_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

BURGER, CHOCOLATE = "ap_item_CaH_200", "ap_item_SEC_60"
RESERVED, UNKNOWN = "ap_item_cast3", "qa_unmatched_instant_ap"


def ap_tables(tables, rules):
    checkin_tables(tables, rules)
    for ident, name, _ in SOURCES:
        tables["item_table"]["items"][ident] = {"itemId": ident, "name": name, "itemType": "AP_ITEM",
            "usage": "得到后会直接使用"}
    for ident in (RESERVED, UNKNOWN):
        tables["item_table"]["items"][ident] = {"itemId": ident, "name": ident, "itemType": "AP_ITEM"}


@pytest.fixture
def ap_runtime(tmp_path):
    runtime = build_runtime(tmp_path, change=ap_tables)
    yield runtime
    runtime.database.close()


def attachment(runtime, ident):
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.MailAttachmentGrant, ident)
        return {key: getattr(row, key) for key in ("legacy", "policy", "granted_at", "ap_amount", "ap_before", "ap_after")}


@pytest.mark.parametrize("ident,name,amount", SOURCES)
def test_each_matched_food_restores_immediately_without_inventory_or_consumable(ap_runtime, ident, name, amount):
    runtime, token = ap_runtime, login(ap_runtime)
    key = seed(runtime, [{"id": ident, "type": "AP_ITEM", "count": 2}])
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        reply = receive(client, token, key)
        assert reply.status_code == 200, reply.text
        assert reply.json()["items"] == [{"id": ident, "type": "AP_ITEM", "count": 2}]
        after = runtime.sync(token)["user"]
        assert apply(before, reply.json()["playerDataDelta"]) == after
        assert after["status"]["ap"] == before["status"]["ap"] + 2*amount
        assert ident not in after["inventory"] and ident not in after.get("consumable", {})
    assert attachment(runtime, key) == {"legacy": False, "policy": POLICY, "granted_at": NOW,
        "ap_amount": 2*amount, "ap_before": before["status"]["ap"], "ap_after": after["status"]["ap"]}
    with runtime.database.transaction(write=False) as session:
        events = [r for r in session.query(m.DomainEvent).filter_by(event_type=EVENT)]
        assert len(events) == 1 and events[0].payload["ap"] == 2*amount
        assert session.get(m.InventoryItem, (1, ident)) is None


@pytest.mark.parametrize("route", ["native", "local"])
def test_mixed_duplicate_food_entries_use_one_conserved_grant_and_cross_route_retry(ap_runtime, route):
    runtime, token = ap_runtime, login(ap_runtime)
    key = seed(runtime, [{"id": BURGER, "count": 1}, {"id": BURGER, "count": 2},
                         {"id": CHOCOLATE, "count": 1}, {"id": "4001", "count": 17}])
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        if route == "native":
            result = post(client, token, "receiveAllMail", {"mailIdList": [key, key]})
        else:
            result = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "local-food"}, json={"mailIds": [key]})
        assert result.status_code == 200, result.text
        after = runtime.sync(token)["user"]
        assert after["status"]["ap"] == before["status"]["ap"] + 660
        assert after["status"]["gold"] == before["status"]["gold"] + 17
        assert receive(client, login(runtime), key, key="food-again").json()["items"] == []
        assert runtime.sync(token)["user"]["status"]["ap"] == after["status"]["ap"]
    assert attachment(runtime, key)["ap_amount"] == 660


def test_concurrent_receive_and_same_receipt_relogin_do_not_restore_twice(ap_runtime):
    runtime, token = ap_runtime, login(ap_runtime)
    key = seed(runtime, [{"id": BURGER, "count": 1}])
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=3) as workers:
            results = list(workers.map(lambda _: receive(client, token, key), range(5)))
        assert all(r.status_code == 200 and r.json() == results[0].json() for r in results)
        assert receive(client, login(runtime), key).json() == results[0].json()
    assert runtime.sync(token)["user"]["status"]["ap"] == before["status"]["ap"] + 200


@pytest.mark.parametrize("failure", ["reserved", "unknown", "overflow", "huge-count", "foreign"])
def test_bad_batch_rolls_back_ap_currency_native_state_source_and_receipt(ap_runtime, failure):
    runtime, token = ap_runtime, login(ap_runtime)
    first = seed(runtime, [{"id": BURGER, "count": 1}, {"id": "4001", "count": 99}])
    second = None
    expected = 501
    if failure in {"reserved", "unknown"}:
        second = seed(runtime, [{"id": RESERVED if failure == "reserved" else UNKNOWN, "count": 1}])
    elif failure == "overflow":
        with runtime.database.transaction() as session:
            session.get(m.SanityState, 1).current = 2_000_000_000 - 100
        expected = 400
    elif failure == "huge-count":
        second = seed(runtime, [{"id": BURGER, "count": 2_000_000_000}])
        expected = 400
    else:
        with runtime.database.transaction() as session:
            owner = accounts.create_account(session, runtime.data, "FoodOtherDoctor").id
        second = seed(runtime, [{"id": BURGER, "count": 1}], owner=owner)
        expected = 404
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        reply = post(client, token, "receiveAllMail", {"mailIdList": [first]+([second] if second else [])})
        assert reply.status_code == expected, reply.text
    assert read_rows(runtime.settings.database_path) == before


def test_clock_rewind_preserves_future_sanity_recovery_anchor(ap_runtime):
    runtime, token = ap_runtime, login(ap_runtime)
    with runtime.database.transaction() as session:
        sanity = session.get(m.SanityState, 1)
        sanity.current, sanity.last_recovery_at = 0, NOW+600
    key = seed(runtime, [{"id": CHOCOLATE, "count": 1}])
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
    with runtime.database.transaction(write=False) as session:
        sanity = session.get(m.SanityState, 1)
        assert sanity.current == 60 and sanity.last_recovery_at == NOW+600
    clock(runtime, NOW+300)
    assert runtime.sync(token)["user"]["status"]["ap"] == 60


def old_claim_runtime(runtime, ident=BURGER):
    key = seed(runtime, [{"id": ident, "count": 1}], claimed=True)
    with runtime.database.transaction() as session:
        session.add(m.InventoryItem(account_id=1, item_id=ident, count=1))
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(f"DROP TABLE {TABLE}")
        db.execute("UPDATE alembic_version SET version_num=?", (MAIL_CAMPAIGN_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    return key, before, upgraded


def test_0054_upgrade_marks_old_claim_unknown_without_recovery_or_inventory_repair(ap_runtime):
    key, before, upgraded = old_claim_runtime(ap_runtime)
    try:
        after = read_rows(upgraded.settings.database_path)
        assert set(after)-set(before) == {TABLE} and after["alembic_version"] == [(REVISION,)]
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert attachment(upgraded, key) == {"legacy": True, "policy": LEGACY, "granted_at": None,
            "ap_amount": 0, "ap_before": None, "ap_after": None}
        with upgraded.database.transaction(write=False) as session:
            view = next(r for r in mail.inspect_mail(Context(session, upgraded.data, 1)) if r["id"] == key)
            assert view["legacyAttachmentResultUnknown"] and view["restoredAp"] is None
        with TestClient(create_game_app(upgraded)) as client:
            assert receive(client, login(upgraded), key).json()["items"] == []
        with upgraded.database.transaction(write=False) as session:
            assert session.get(m.InventoryItem, (1, BURGER)).count == 1
            assert not list(session.query(m.DomainEvent).filter_by(event_type=EVENT))
    finally:
        upgraded.database.close()


def test_deleting_legacy_marker_cannot_reclassify_old_mail_again(ap_runtime):
    _, _, upgraded = old_claim_runtime(ap_runtime)
    upgraded.database.close()
    with sqlite3.connect(upgraded.settings.database_path) as db:
        db.execute(f"DELETE FROM {TABLE}")
    before = read_rows(upgraded.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(upgraded.settings, accepted_snapshot=ap_runtime.qa_accepted)
    assert read_rows(upgraded.settings.database_path) == before


@pytest.mark.parametrize("damage", ["table", "source", "definition", "hash", "data", "policy", "legacy",
    "amount", "before", "after", "time", "owner", "event", "event-time", "duplicate-event"])
def test_corrupt_attachment_source_refuses_startup_before_any_write(ap_runtime, damage):
    runtime, token = ap_runtime, login(ap_runtime)
    key = seed(runtime, [{"id": BURGER, "count": 1}])
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
    runtime.database.close()
    statement = {
        "table": f"DROP TABLE {TABLE}", "source": f"DELETE FROM {TABLE}",
        "definition": f"UPDATE {TABLE} SET definition='{{}}'", "hash": f"UPDATE {TABLE} SET rules_hash='wrong'",
        "data": f"UPDATE {TABLE} SET gamedata_hash='wrong'", "policy": f"UPDATE {TABLE} SET policy='wrong'",
        "legacy": f"UPDATE {TABLE} SET legacy=1", "amount": f"UPDATE {TABLE} SET ap_amount=ap_amount+1",
        "before": f"UPDATE {TABLE} SET ap_before=ap_before+1", "after": f"UPDATE {TABLE} SET ap_after=ap_after+1",
        "time": f"UPDATE {TABLE} SET granted_at=granted_at-1", "owner": f"UPDATE {TABLE} SET account_id=99999",
        "event": f"DELETE FROM domain_events WHERE event_type='{EVENT}'",
        "event-time": f"UPDATE domain_events SET occurred_at=occurred_at+1 WHERE event_type='{EVENT}'",
        "duplicate-event": f"INSERT INTO domain_events SELECT 'duplicate-food',account_id,event_type,payload,occurred_at "
                           f"FROM domain_events WHERE event_type='{EVENT}' LIMIT 1",
    }[damage]
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(statement)
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_cold_and_full_local_sql_restore_keep_instant_recovery_and_receipt(ap_runtime, tmp_path):
    runtime, token = ap_runtime, login(ap_runtime)
    key = seed(runtime, [{"id": CHOCOLATE, "count": 1}])
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
    expected = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path) == expected
        target = tmp_path / "fresh" / "data"
        shutil.copytree(runtime.settings.data_dir, target, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
        with sqlite3.connect(runtime.settings.database_path) as original, sqlite3.connect(target / "terralocal.sqlite3") as copy:
            original.backup(copy)
        accepted = accepted_snapshot(target / "cache" / IDENTITY, tmp_path / "accepted" / IDENTITY)
        restored = Runtime(Settings(data_dir=target, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
        try:
            assert read_rows(restored.settings.database_path) == expected
            with TestClient(create_game_app(restored)) as client:
                assert receive(client, token, key, key="post-restore").json()["items"] == []
            with restored.database.transaction(write=False) as session:
                assert session.get(m.MailAttachmentGrant, key).ap_amount == 60
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["name", "type", "usage"])
def test_compiler_requires_exact_item_and_immediate_use_semantics(ap_runtime, damage):
    row = ap_runtime.data.table("item_table")["items"][BURGER]
    row[{"name": "name", "type": "itemType", "usage": "usage"}[damage]] = "wrong"
    with pytest.raises(ValueError):
        catalog(ap_runtime.data)


def test_unreleased_and_unknown_rows_do_not_become_supported_from_type_alone(ap_runtime):
    rules = catalog(ap_runtime.data)
    assert len(rules) == 9 and RESERVED not in rules and UNKNOWN not in rules


@pytest.mark.parametrize("operation", ["change", "rewards"])
def test_generic_gain_requires_declared_source_instead_of_creating_ap_inventory(ap_runtime, operation):
    runtime = ap_runtime
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(DomainError) as failure:
        with runtime.database.transaction() as session:
            ctx = Context(session, runtime.data, 1)
            if operation == "change":
                ctx.change_item(BURGER, 1)
            else:
                ctx.rewards([{"id": "4001", "count": 13}, {"id": BURGER, "count": 1}])
    assert failure.value.code == "IMMEDIATE_AP_SOURCE_REQUIRED"
    assert read_rows(runtime.settings.database_path) == before
