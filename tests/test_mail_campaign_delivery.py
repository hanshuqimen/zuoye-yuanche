"""Owned schedules exercise actual mailbox delivery; official facts stay separate."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin_transactions import checkin_tables
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login, pull
from test_linkage_headhunting_transactions import PAIR_POOL, TICKET_SINGLE
from test_native_mail import meta, post, receive, seed

from terralocal.config import Settings
from terralocal.server.domain import accounts, mail
from terralocal.server.domain.context import Context
from terralocal.server.domain.mail_campaigns import EVENT, TABLE
from terralocal.server.gamedata import mail_campaigns
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAIL_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

DAILY, NEWS, AP_ITEM = "owned-daily", "owned-news", "qa_immediate_ap"
SOURCES = (
    {"id": DAILY, "url": "fixture://owned-mail-daily", "first": NOW+20, "count": 3,
     "interval": 20, "expires": NOW+90, "cohort": "local-before-each-send",
     "title": "Owned daily voucher", "pool": PAIR_POOL,
     "rewards": [(TICKET_SINGLE, "LINKAGE_TKT_GACHA", TICKET_SINGLE, 1)]},
    {"id": NEWS, "url": "fixture://owned-mail-news", "first": NOW+15, "count": 1,
     "interval": 0, "expires": NOW+80, "cohort": "announced-before-send",
     "title": "Owned newsletter", "pool": None, "rewards": [("4001", "GOLD", "Owned gold", 7)]},
)


def tables(tables, rules):
    checkin_tables(tables, rules)
    tables["display_meta_table"]["mailSenderData"] = {
        "senderDict": {"rhodes_island": {"senderId": "rhodes_island", "senderName": "Owned sender"}}}
    tables["item_table"]["items"]["4001"]["name"] = "Owned gold"
    tables["item_table"]["items"][AP_ITEM] = {"itemId": AP_ITEM, "itemType": "AP_ITEM", "name": "Owned instant AP"}


@pytest.fixture
def campaign_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(mail_campaigns, "SOURCES", deepcopy(SOURCES))
    runtime = build_runtime(tmp_path, change=tables)
    with runtime.database.transaction() as session:
        for message in session.query(m.Mail):
            message.read = True
    yield runtime
    runtime.database.close()


def delivered(runtime, owner=1, source=None):
    with runtime.database.transaction(write=False) as session:
        return {r.slot: r.mail_id for r in session.query(m.MailCampaignDelivery).filter_by(account_id=owner)
                if source is None or r.source_id == source}


@pytest.mark.parametrize("observer", ["sync", "meta", "push", "status"])
def test_due_delivery_uses_real_game_observer_and_does_not_credit_before_receipt(campaign_runtime, observer):
    runtime, token = campaign_runtime, login(campaign_runtime)
    clock(runtime, NOW+14)
    before_user = runtime.sync(token)["user"]
    assert not delivered(runtime) and not before_user["pushFlags"]["hasGifts"]
    clock(runtime, NOW+20)
    with TestClient(create_game_app(runtime)) as client:
        if observer == "sync":
            reply = client.post("/account/syncData", headers={"secret": token}, json={})
        elif observer == "meta":
            reply = meta(client, token)
        else:
            reply = client.post("/account/syncPushMessage" if observer == "push" else "/account/syncStatus",
                headers={"secret": token}, json={"modules": 1} if observer == "status" else {})
        assert reply.status_code == 200, reply.text
        after_user = runtime.sync(token)["user"]
        assert len(delivered(runtime, source=DAILY)) == len(delivered(runtime, source=NEWS)) == 1
        assert after_user["pushFlags"]["hasGifts"]
        assert after_user["status"]["gold"] == before_user["status"]["gold"]
        assert after_user["inventory"].get(TICKET_SINGLE, 0) == 0
        ident = delivered(runtime, source=DAILY)[1]
        row = post(client, token, "listMailBox", {"mailIdList": [ident]}).json()["mailList"][0]
        assert (row["createAt"], row["expireAt"], row["receiveAt"]) == (NOW+20, NOW+90, 0)
        assert row["from"] == "rhodes_island" and row["items"][0]["count"] == 1


def test_delivery_is_not_triggered_by_startup_or_management_context(campaign_runtime):
    runtime = campaign_runtime
    clock(runtime, NOW+20)
    with runtime.database.transaction() as session:
        assert not mail.reconcile(Context(session, runtime.data, 1))
    before = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path) == before
        assert not delivered(cold)
    finally:
        cold.database.close()


def test_offline_catchup_new_account_eligibility_and_account_isolation(campaign_runtime):
    runtime = campaign_runtime
    clock(runtime, NOW+30)
    with runtime.database.transaction() as session:
        late = accounts.create_account(session, runtime.data, "LateMailDoctor").id
    credential = login(runtime, "LateMailDoctor")
    clock(runtime, NOW+60)
    runtime.sync(credential)
    assert set(delivered(runtime, late, DAILY)) == {2, 3}
    assert not delivered(runtime, late, NEWS)
    assert not delivered(runtime, source=DAILY)
    runtime.sync(login(runtime))
    assert set(delivered(runtime, source=DAILY)) == {1, 2, 3}
    assert set(delivered(runtime, source=NEWS)) == {1}


def test_account_created_exactly_at_broadcast_is_not_in_before_send_cohort(campaign_runtime):
    runtime = campaign_runtime
    clock(runtime, NOW+20)
    with runtime.database.transaction() as session:
        owner = accounts.create_account(session, runtime.data, "BoundaryMailDoctor").id
    runtime.sync(login(runtime, "BoundaryMailDoctor"))
    assert not delivered(runtime, owner, DAILY)
    clock(runtime, NOW+40)
    runtime.sync(login(runtime, "BoundaryMailDoctor"))
    assert set(delivered(runtime, owner, DAILY)) == {2}


def test_concurrent_observation_claim_and_natural_coupon_payment_are_once_only(campaign_runtime):
    runtime, token = campaign_runtime, login(campaign_runtime)
    clock(runtime, NOW+20)
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: meta(client, token), range(5)))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        assert len(delivered(runtime, source=DAILY)) == 1
        ident = delivered(runtime, source=DAILY)[1]
        before = runtime.sync(token)["user"]
        claimed = receive(client, token, ident)
        assert claimed.status_code == 200, claimed.text
        after = runtime.sync(token)["user"]
        assert apply(before, claimed.json()["playerDataDelta"]) == after
        assert after["consumable"][TICKET_SINGLE]["1"]["count"] == 1
        renewed = login(runtime)
        assert receive(client, renewed, ident).json() == claimed.json()
        assert receive(client, renewed, ident, key="another").json()["items"] == []
        paid = pull(client, renewed, key="natural-mail-coupon", pool=PAIR_POOL, mode=4, itemId=TICKET_SINGLE)
        assert paid.status_code == 200, paid.text
        final = runtime.sync(renewed)["user"]
        assert final["consumable"][TICKET_SINGLE]["1"]["count"] == 0
        assert final["status"]["diamondShard"] == before["status"]["diamondShard"]
        assert final["inventory"].get("7003", 0) == before["inventory"].get("7003", 0)
        assert len(delivered(runtime, source=DAILY)) == 1
        with runtime.database.transaction(write=False) as session:
            source = session.get(m.TimedGachaVoucher, (1, TICKET_SINGLE))
            assert source.credited == source.spent == 1


def test_newsletter_reward_credits_only_on_receive_and_keeps_exact_amount(campaign_runtime):
    runtime, token = campaign_runtime, login(campaign_runtime)
    before = runtime.sync(token)["user"]["status"]["gold"]
    clock(runtime, NOW+15)
    with TestClient(create_game_app(runtime)) as client:
        assert meta(client, token).status_code == 200
        ident = delivered(runtime, source=NEWS)[1]
        assert receive(client, token, ident).status_code == 200
        assert runtime.sync(token)["user"]["status"]["gold"] == before+7


def test_deleted_or_observed_expired_mail_is_not_redelivered_after_rewind(campaign_runtime):
    runtime, token = campaign_runtime, login(campaign_runtime)
    clock(runtime, NOW+60)
    with TestClient(create_game_app(runtime)) as client:
        assert meta(client, token).status_code == 200
        ids = delivered(runtime, source=DAILY)
        assert receive(client, token, ids[1]).status_code == 200
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [ids[1]]}).status_code == 200
        clock(runtime, NOW+90)
        assert not ({r["mailId"] for r in meta(client, token).json()["result"]} & set(ids.values()))
        clock(runtime, NOW+61)
        assert not ({r["mailId"] for r in meta(client, login(runtime)).json()["result"]} & set(ids.values()))
        assert delivered(runtime, source=DAILY) == ids


def test_first_login_after_deadline_does_not_create_expired_campaign_mail(campaign_runtime):
    runtime = campaign_runtime
    clock(runtime, NOW+90)
    runtime.sync(login(runtime))
    assert not delivered(runtime)


@pytest.mark.parametrize("route", ["native", "local"])
def test_clock_before_recorded_offline_delivery_refuses_claim_atomically(campaign_runtime, route):
    runtime, token = campaign_runtime, login(campaign_runtime)
    clock(runtime, NOW+60)
    runtime.sync(token)
    ident = delivered(runtime, source=DAILY)[1]
    clock(runtime, NOW+59)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        if route == "native":
            reply = receive(client, token, ident)
        else:
            reply = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "before-delivery"},
                                json={"mailIds": [ident]})
        assert reply.status_code == 409, reply.text
        assert reply.json()["error"]["code"] == "MAIL_CLOCK_BEFORE_DELIVERY"
    assert read_rows(runtime.settings.database_path) == before


def test_unsupported_instant_ap_does_not_credit_inventory_or_commit_due_delivery(campaign_runtime):
    runtime, token = campaign_runtime, login(campaign_runtime)
    ident = seed(runtime, [{"id": "4001", "count": 99}, {"id": AP_ITEM, "type": "AP_ITEM", "count": 1}])
    clock(runtime, NOW+20)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, ident).status_code == 501
    assert read_rows(runtime.settings.database_path) == before
    assert not delivered(runtime)


@pytest.mark.parametrize("damage", ["definition", "hash", "data", "time", "cohort", "slot", "source",
    "envelope", "native", "delivery", "event", "table", "duplicate_event"])
def test_damaged_delivery_refuses_startup_without_repairing_or_crediting(campaign_runtime, damage):
    runtime = campaign_runtime
    clock(runtime, NOW+20)
    runtime.sync(login(runtime))
    runtime.database.close()
    sql = {
        "definition": f"UPDATE {TABLE} SET definition='{{}}'",
        "hash": f"UPDATE {TABLE} SET rules_hash='wrong'",
        "data": f"UPDATE {TABLE} SET gamedata_hash='wrong'",
        "time": f"UPDATE {TABLE} SET delivered_at={NOW+1}",
        "cohort": f"UPDATE {TABLE} SET account_created_at=account_created_at-1",
        "slot": f"UPDATE {TABLE} SET slot=3 WHERE source_id='{DAILY}'",
        "source": f"UPDATE {TABLE} SET source_id='unknown' WHERE source_id='{DAILY}'",
        "envelope": f"UPDATE mails SET title='changed' WHERE id IN (SELECT mail_id FROM {TABLE})",
        "native": f"DELETE FROM mail_lifecycle_states WHERE mail_id IN (SELECT mail_id FROM {TABLE})",
        "delivery": f"DELETE FROM {TABLE}",
        "event": f"DELETE FROM domain_events WHERE event_type='{EVENT}'",
        "table": f"DROP TABLE {TABLE}",
        "duplicate_event": f"INSERT INTO domain_events SELECT 'qa-duplicate',account_id,event_type,payload,occurred_at "
                           f"FROM domain_events WHERE event_type='{EVENT}' LIMIT 1",
    }[damage]
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(sql)
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_0053_upgrade_only_adds_empty_delivery_table(campaign_runtime):
    runtime = campaign_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE mail_attachment_grants")
        db.execute(f"DROP TABLE {TABLE}")
        db.execute("UPDATE alembic_version SET version_num=?", (MAIL_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(upgraded.settings.database_path)
        assert set(after)-set(before) == {TABLE, "mail_attachment_grants"} and not after[TABLE]
        assert not after["mail_attachment_grants"]
        assert after["alembic_version"] == [(REVISION,)]
        assert all(after[key] == value for key, value in before.items() if key != "alembic_version")
    finally:
        upgraded.database.close()


def test_delivery_claim_and_pending_slots_survive_cold_and_fresh_runtime_restore(campaign_runtime, tmp_path):
    runtime, token = campaign_runtime, login(campaign_runtime)
    clock(runtime, NOW+20)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        ident = delivered(runtime, source=DAILY)[1]
        assert receive(client, token, ident).status_code == 200
    before = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path) == before
        target = tmp_path / "fresh" / "data"
        shutil.copytree(runtime.settings.data_dir, target, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
        with sqlite3.connect(runtime.settings.database_path) as original, sqlite3.connect(target / "terralocal.sqlite3") as copy:
            original.backup(copy)
        snapshot = accepted_snapshot(target / "cache" / IDENTITY, tmp_path / "accepted" / IDENTITY)
        restored = Runtime(Settings(data_dir=target, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=snapshot)
        try:
            assert read_rows(restored.settings.database_path) == before
            clock(restored, NOW+60)
            restored.sync(token)
            assert set(delivered(restored, source=DAILY)) == {1, 2, 3}
            with restored.database.transaction(write=False) as session:
                assert session.get(m.Mail, ident).claimed
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["count", "interval", "expiry", "name", "type", "pool", "voucher", "sender"])
def test_compiler_rejects_mismatched_fact_or_reference(campaign_runtime, damage):
    data = campaign_runtime.data
    source = deepcopy(SOURCES[0])
    if damage == "count":
        source["count"] = True
    elif damage == "interval":
        source["interval"] = 0
    elif damage == "expiry":
        source["expires"] = NOW+40
    elif damage == "name":
        source["rewards"][0] = (TICKET_SINGLE, "LINKAGE_TKT_GACHA", "wrong", 1)
    elif damage == "type":
        source["rewards"][0] = (TICKET_SINGLE, "LINKAGE_TKT_GACHA_10", TICKET_SINGLE, 1)
    elif damage == "pool":
        source["pool"] = "unknown"
    elif damage == "voucher":
        source["expires"] = NOW+4*86400
    else:
        data.table("display_meta_table")["mailSenderData"]["senderDict"].pop("rhodes_island")
    with pytest.raises(ValueError):
        mail_campaigns.catalog(data, sources=[source])
