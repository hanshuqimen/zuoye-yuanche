"""Owned archive definitions, explicit source links and actual receipt transactions."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login
from test_mail_campaign_delivery import DAILY, SOURCES
from test_mail_instant_ap import BURGER, ap_tables
from test_native_mail import post, receive, seed

from terralocal.admin.app import create_admin_app
from terralocal.config import Settings
from terralocal.server.domain import mail_collection
from terralocal.server.gamedata import mail_campaigns
from terralocal.server.gamedata import mail_collection as collection_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAIL_ATTACHMENT_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NORMAL, GOLD, WELCOME, BLOCKED = "qa_archive_food", "qa_archive_gold", "qa_archive_welcome", "qa_archive_supply"


def archive_item(ident, item, kind, *, mode="NORMAL"):
    return {"id": ident, "type": mode, "sortId": 1, "displayReceiveTs": NOW-300 if mode == "NORMAL" else 0,
        "year": 2026 if mode == "BIRTHDAY" else 0, "dateDelta": 2 if mode == "OPEN_SERVER" else -1,
        "senderId": "rhodes_island", "title": "Owned archive "+ident, "content": "Owned synthetic archive content",
        "rewardList": [{"id": item, "type": kind, "count": 1}]}


def collection_tables(tables, rules):
    ap_tables(tables, rules)
    tables["item_table"]["items"]["4001"]["name"] = "Owned gold"
    tables["display_meta_table"]["mailSenderData"] = {
        "senderDict": {"rhodes_island": {"senderId": "rhodes_island", "senderName": "Owned sender"}}}
    rows = {NORMAL: archive_item(NORMAL, BURGER, "AP_ITEM"),
        GOLD: archive_item(GOLD, "4001", "GOLD"),
        WELCOME: archive_item(WELCOME, "ap_item_amiya", "AP_ITEM", mode="OPEN_SERVER"),
        BLOCKED: archive_item(BLOCKED, "qa_timed_ap", "AP_SUPPLY", mode="BIRTHDAY")}
    tables["display_meta_table"]["mailArchiveData"] = {"constData": {"funcOpenTs": NOW-100}, "mailArchiveInfoDict": rows}


@pytest.fixture
def collection_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(mail_campaigns, "SOURCES", deepcopy(SOURCES))
    monkeypatch.setattr(collection_data, "STAMPED_CAMPAIGNS", {DAILY})
    monkeypatch.setattr(mail_collection, "STAMPED_CAMPAIGNS", {DAILY})
    runtime = build_runtime(tmp_path, change=collection_tables)
    yield runtime
    runtime.database.close()


def listing(client, token, body=None):
    return client.post("/mailCollection/getList", headers={"secret": token}, json={} if body is None else body)


def admin_client(runtime):
    return TestClient(create_admin_app(runtime), base_url="http://127.0.0.1:8080")


def gm(client, *, ident=NORMAL, lifetime=3600, owner=1):
    csrf = client.get("/api/session").json()["csrf"]
    return client.post("/api/gm", headers={"x-csrf-token": csrf}, json={
        "accountId": owner, "action": "send-collection-mail", "id": ident, "value": lifetime})


def sent(runtime, ident=NORMAL, owner=1):
    with runtime.database.transaction(write=False) as session:
        return session.query(m.MailCollectionLink).filter_by(account_id=owner, collection_id=ident).one().mail_id


def test_imported_empty_owned_set_is_two_lists_and_readonly(collection_runtime):
    runtime, token = collection_runtime, login(collection_runtime)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = listing(client, token)
        assert response.status_code == 200 and response.json() == {"unlockIdList": [], "extraData": []}
    assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("ident,ap", [(NORMAL, 200), (GOLD, 0), (WELCOME, 100)])
def test_gm_static_source_only_unlocks_when_received_and_exposes_stamp(collection_runtime, ident, ap):
    runtime, token = collection_runtime, login(collection_runtime)
    with admin_client(runtime) as admin:
        response = gm(admin, ident=ident)
        assert response.status_code == 200, response.text
        key = response.json()["collectionMail"]["mailId"]
        csrf = admin.get("/api/session").json()["csrf"]
        logs = admin.get("/api/logs").json()["audit"]
        assert logs[0]["action"] == "send-collection-mail" and logs[0]["detail"]["outcome"]["mailId"] == key
        assert admin.get("/api/mail-collections").json()["entries"]
        duplicate = admin.post("/api/gm", headers={"x-csrf-token": csrf}, json={
            "accountId": 1, "action": "send-collection-mail", "id": ident, "value": 3600})
        assert duplicate.status_code == 409
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, token).json() == {"unlockIdList": [], "extraData": []}
        envelope = post(client, token, "listMailBox", {"mailIdList": [key]}).json()["mailList"][0]
        assert envelope["collectionId"] == ident
        before = runtime.sync(token)["user"]
        reply = receive(client, token, key)
        assert reply.status_code == 200, reply.text
        after = runtime.sync(token)["user"]
        assert apply(before, reply.json()["playerDataDelta"]) == after
        assert after["status"]["ap"] == before["status"]["ap"] + ap
        assert listing(client, token).json() == {"unlockIdList": [ident], "extraData": []}
        assert receive(client, login(runtime), key).json() == reply.json()
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.MailCollectionUnlock, (1, ident))
        assert row.mail_id == key and row.unlocked_at == NOW


def test_same_body_and_reward_without_explicit_source_does_not_unlock(collection_runtime):
    runtime, token = collection_runtime, login(collection_runtime)
    definition = runtime.data.mail_collections["entries"][NORMAL]["data"]
    key = seed(runtime, definition["rewardList"])
    with runtime.database.transaction() as session:
        row = session.get(m.Mail, key)
        row.title, row.body, row.sender = definition["title"], definition["content"], definition["senderId"]
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
        assert listing(client, token).json() == {"unlockIdList": [], "extraData": []}
        assert post(client, token, "listMailBox", {"mailIdList": [key]}).json()["mailList"][0]["collectionId"] == ""


def test_deleted_expired_mail_keeps_collection_and_rewind_does_not_repay(collection_runtime):
    runtime, token = collection_runtime, login(collection_runtime)
    with admin_client(runtime) as admin:
        assert gm(admin).status_code == 200
    key = sent(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
        ap = runtime.sync(token)["user"]["status"]["ap"]
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [key]}).status_code == 200
        clock(runtime, NOW+3601)
        assert listing(client, token).json()["unlockIdList"] == [NORMAL]
        clock(runtime, NOW+1)
        assert listing(client, login(runtime)).json()["unlockIdList"] == [NORMAL]
        assert runtime.sync(token)["user"]["status"]["ap"] == ap


@pytest.mark.parametrize("case,status", [("unknown", 404), ("blocked", 501), ("zero", 400),
    ("long", 400), ("closed", 409), ("missing-id", 422)])
def test_invalid_gm_source_does_not_write_mail_or_audit(collection_runtime, case, status):
    runtime = collection_runtime
    if case == "closed":
        clock(runtime, NOW-101)
    with admin_client(runtime) as client:
        csrf = client.get("/api/session").json()["csrf"]
        body = {"accountId": 1, "action": "send-collection-mail", "id": NORMAL, "value": 3600}
        if case == "unknown":
            body["id"] = "unknown"
        elif case == "blocked":
            body["id"] = BLOCKED
        elif case == "zero":
            body["value"] = 0
        elif case == "long":
            body["value"] = 32*86400
        elif case == "missing-id":
            body.pop("id")
        before = read_rows(runtime.settings.database_path)
        result = client.post("/api/gm", headers={"x-csrf-token": csrf}, json=body)
        assert result.status_code == status, result.text
        assert read_rows(runtime.settings.database_path) == before


def test_collection_auth_body_and_feature_time_are_not_client_controlled(collection_runtime):
    runtime = collection_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert client.post("/mailCollection/getList", json={}).status_code == 401
        before = read_rows(runtime.settings.database_path)
        assert listing(client, token, {"unlockIdList": [NORMAL]}).status_code == 422
        assert read_rows(runtime.settings.database_path) == before
        clock(runtime, NOW-101)
        assert listing(client, token).status_code == 409


def test_account_isolation_and_atomic_failed_batch_keep_unlock_and_ap_unchanged(collection_runtime):
    runtime, token = collection_runtime, login(collection_runtime)
    with admin_client(runtime) as admin:
        assert gm(admin).status_code == 200
        other = admin.post("/api/accounts", headers={"x-csrf-token": admin.get("/api/session").json()["csrf"]},
            json={"name": "CollectionOther"})
        assert other.status_code == 200, other.text
    key = sent(runtime)
    unsupported = seed(runtime, [{"id": "qa_timed_ap", "type": "AP_SUPPLY", "count": 1}])
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert post(client, token, "receiveAllMail", {"mailIdList": [key, unsupported]}).status_code == 501
        assert read_rows(runtime.settings.database_path) == before
        assert receive(client, token, key).status_code == 200
        assert listing(client, login(runtime, "CollectionOther")).json() == {"unlockIdList": [], "extraData": []}


def test_concurrent_gm_prepare_is_once_only(collection_runtime):
    runtime = collection_runtime
    with admin_client(runtime) as client:
        csrf = client.get("/api/session").json()["csrf"]
        def prepare(_):
            return client.post("/api/gm", headers={"x-csrf-token": csrf}, json={
                "accountId": 1, "action": "send-collection-mail", "id": NORMAL, "value": 3600})
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(prepare, range(5)))
        assert sorted(r.status_code for r in replies) == [200, 409, 409, 409, 409]
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MailCollectionLink).count() == 1 and session.query(m.MailCollectionUnlock).count() == 0


def test_natural_campaign_stamp_uses_list_extra_data_and_no_second_reward(collection_runtime):
    runtime, token = collection_runtime, login(collection_runtime)
    clock(runtime, NOW+20)
    with TestClient(create_game_app(runtime)) as client:
        assert listing(client, token).json() == {"unlockIdList": [], "extraData": []}
        with runtime.database.transaction(write=False) as session:
            link = session.query(m.MailCollectionLink).filter_by(source_id=DAILY).one()
            key, ident = link.mail_id, link.collection_id
        assert post(client, token, "listMailBox", {"mailIdList": [key]}).json()["mailList"][0]["collectionId"] == ident
        assert receive(client, token, key).status_code == 200
        before = read_rows(runtime.settings.database_path)
        response = listing(client, token)
        assert response.status_code == 200 and set(response.json()) == {"unlockIdList", "extraData"}
        assert response.json()["unlockIdList"] == [ident]
        extra = response.json()["extraData"]
        assert len(extra) == 1 and extra[0]["id"] == ident and extra[0]["type"] == 0
        assert extra[0]["displayReceiveTs"] == NOW+20 and extra[0]["senderId"] == "rhodes_island"
        assert extra[0]["rewardList"] == runtime.data.mail_campaigns[DAILY]["rewards"]
        assert read_rows(runtime.settings.database_path) == before


def test_0055_upgrade_adds_empty_tables_then_backfills_only_proven_received_campaign(collection_runtime, monkeypatch):
    runtime, token = collection_runtime, login(collection_runtime)
    clock(runtime, NOW+20)
    with monkeypatch.context() as patch:
        patch.setattr(collection_data, "STAMPED_CAMPAIGNS", set())
        patch.setattr(mail_collection, "STAMPED_CAMPAIGNS", set())
        runtime.sync(token)
        with runtime.database.transaction(write=False) as session:
            delivery = session.query(m.MailCampaignDelivery).filter_by(source_id=DAILY).one()
            key = delivery.mail_id
        with TestClient(create_game_app(runtime)) as client:
            assert receive(client, token, key).status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        for name in ("mail_collection_unlocks", "mail_collection_links"):
            db.execute("DROP TABLE "+name)
        db.execute("UPDATE alembic_version SET version_num=?", (MAIL_ATTACHMENT_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(upgraded.settings.database_path)
        assert set(after)-set(before) == mail_collection.TABLES
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert all(not after[k] for k in mail_collection.TABLES) and after["alembic_version"] == [(REVISION,)]
        protected = {k: v for k, v in after.items() if k not in mail_collection.TABLES | {"domain_events", "player_profiles"}}
        with TestClient(create_game_app(upgraded)) as client:
            response = listing(client, token)
            assert len(response.json()["unlockIdList"]) == len(response.json()["extraData"]) == 1
        final = read_rows(upgraded.settings.database_path)
        assert all(final[k] == v for k, v in protected.items())
    finally:
        upgraded.database.close()


@pytest.mark.parametrize("damage", ["links-table", "unlocks-table", "link", "unlock", "link-hash", "unlock-hash",
    "definition", "data", "origin", "owner", "link-time", "unlock-time", "link-event", "unlock-event", "duplicate-event"])
def test_corrupt_collection_source_refuses_startup_without_repair(collection_runtime, damage):
    runtime, token = collection_runtime, login(collection_runtime)
    with admin_client(runtime) as client:
        assert gm(client).status_code == 200
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, sent(runtime)).status_code == 200
    runtime.database.close()
    statement = {
        "links-table": "DROP TABLE mail_collection_links", "unlocks-table": "DROP TABLE mail_collection_unlocks",
        "link": "DELETE FROM mail_collection_links", "unlock": "DELETE FROM mail_collection_unlocks",
        "link-hash": "UPDATE mail_collection_links SET rules_hash='wrong'",
        "unlock-hash": "UPDATE mail_collection_unlocks SET link_hash='wrong'",
        "definition": "UPDATE mail_collection_links SET definition='{}'", "data": "UPDATE mail_collection_links SET gamedata_hash='wrong'",
        "origin": "UPDATE mail_collection_links SET origin='CAMPAIGN'", "owner": "UPDATE mail_collection_links SET account_id=99999",
        "link-time": "UPDATE mail_collection_links SET linked_at=1", "unlock-time": "UPDATE mail_collection_unlocks SET unlocked_at=1",
        "link-event": f"DELETE FROM domain_events WHERE event_type='{mail_collection.LINKED}'",
        "unlock-event": f"DELETE FROM domain_events WHERE event_type='{mail_collection.UNLOCKED}'",
        "duplicate-event": f"INSERT INTO domain_events SELECT 'collection-duplicate',account_id,event_type,payload,occurred_at "
                           f"FROM domain_events WHERE event_type='{mail_collection.UNLOCKED}' LIMIT 1",
    }[damage]
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(statement)
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_cold_and_fresh_runtime_restore_keep_collection_independent_of_mail_removal(collection_runtime, tmp_path):
    runtime, token = collection_runtime, login(collection_runtime)
    with admin_client(runtime) as client:
        assert gm(client).status_code == 200
    key = sent(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, key).status_code == 200
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [key]}).status_code == 200
    expected = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path) == expected
        target = tmp_path/"restored"/"data"
        shutil.copytree(runtime.settings.data_dir, target, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
        with sqlite3.connect(runtime.settings.database_path) as original, sqlite3.connect(target/"terralocal.sqlite3") as copy:
            original.backup(copy)
        accepted = accepted_snapshot(target/"cache"/IDENTITY, tmp_path/"accepted"/IDENTITY)
        restored = Runtime(Settings(data_dir=target, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
        try:
            assert read_rows(restored.settings.database_path) == expected
            with TestClient(create_game_app(restored)) as client:
                assert listing(client, token).json() == {"unlockIdList": [NORMAL], "extraData": []}
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["identity", "kind", "date", "sender", "count", "reference", "shape"])
def test_archive_catalog_requires_matching_fields_and_references(collection_runtime, damage):
    data = collection_runtime.data
    table = data.table("display_meta_table")["mailArchiveData"]
    row = table["mailArchiveInfoDict"][NORMAL]
    if damage == "identity":
        row["id"] = "wrong"
    elif damage == "kind":
        row["type"] = "unknown"
    elif damage == "date":
        row["displayReceiveTs"] = True
    elif damage == "sender":
        row["senderId"] = "unknown"
    elif damage == "count":
        row["rewardList"][0]["count"] = True
    elif damage == "reference":
        row["rewardList"][0]["type"] = "GOLD"
    else:
        table["constData"]["unknown"] = 1
    with pytest.raises(ValueError):
        collection_data.catalog(data)


def test_empty_source_table_with_wrong_columns_is_not_accepted_as_unused(collection_runtime):
    runtime = collection_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE mail_collection_links")
        db.execute("CREATE TABLE mail_collection_links (mail_id INTEGER)")
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_admin_collection_requires_local_host_session_and_csrf(collection_runtime):
    runtime = collection_runtime
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_admin_app(runtime)) as external:
        assert external.get("/api/session").status_code == 403
    with admin_client(runtime) as local:
        assert local.get("/api/mail-collections").status_code == 401
        response = local.get("/api/session")
        assert response.status_code == 200 and response.json()["authenticated"] is True
        assert local.post("/api/gm", json={"accountId": 1, "action": "send-collection-mail",
            "id": NORMAL, "value": 3600}).status_code == 403
        assert len(local.get("/api/mail-collections").json()["entries"]) == 4
    assert read_rows(runtime.settings.database_path) == before
