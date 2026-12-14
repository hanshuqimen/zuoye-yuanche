"""Native mail instances, fixed-cohort delivery and conserved AP supply use."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin_transactions import AP, sign
from test_activity_checkin_transactions import claim as checkin_claim
from test_activity_login_transactions import read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login
from test_mail_collection import admin_client, archive_item, gm
from test_mail_instant_ap import ap_tables
from test_native_mail import post, receive, seed

from terralocal.config import Settings
from terralocal.server.domain import accounts, mail, mail_attachments, mail_supplies
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import mail_campaigns, mail_supply_sources
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAIL_COLLECTION_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

FIRST, SECOND, UNKNOWN = "qa_mail_supply_one", "qa_mail_supply_two", "qa_mail_supply_unknown"
EXPIRY = NOW+8*86400
SOURCES = tuple({"archive_id": key, "item_id": AP, "name": "Owned timed supply", "ap": 120,
    "scheduled_at": NOW+at, "cohort_before": NOW+40, "mail_expires_at": NOW+at+7*86400,
    "supply_expires_at": EXPIRY+index*86400, "announcement": "fixture://owned-holiday",
    "expiry_article": "fixture://owned-source-specific-expiry"}
    for index, (key, at) in enumerate(((FIRST, 20), (SECOND, 40))))


def tables(tables, rules):
    ap_tables(tables, rules)
    entries = {}
    for source in SOURCES:
        row = archive_item(source["archive_id"], AP, "AP_SUPPLY")
        row["displayReceiveTs"] = source["scheduled_at"]
        entries[source["archive_id"]] = row
    entries[UNKNOWN] = archive_item(UNKNOWN, AP, "AP_SUPPLY")
    tables["display_meta_table"]["mailSenderData"] = {
        "senderDict": {"rhodes_island": {"senderId": "rhodes_island", "senderName": "Owned sender"}}}
    tables["display_meta_table"]["mailArchiveData"] = {
        "constData": {"funcOpenTs": NOW-100}, "mailArchiveInfoDict": entries}


@pytest.fixture
def supply_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(mail_supply_sources, "SOURCES", deepcopy(SOURCES))
    monkeypatch.setattr(mail_campaigns, "SOURCES", ())
    runtime = build_runtime(tmp_path, change=tables)
    yield runtime
    runtime.database.close()


def collection(client, token):
    return client.post("/mailCollection/getList", headers={"secret": token}, json={})


def use(client, token, instance, *, count=1, item=AP, key="mail-use"):
    return client.post("/user/useItem", headers={"secret": token, "seqnum": key},
        json={"itemId": item, "instId": instance, "cnt": count})


def activate(runtime, at=NOW+20, name="LimitedDoctor"):
    token = login(runtime, name)
    clock(runtime, at)
    runtime.sync(token)
    with runtime.database.transaction(write=False) as session:
        links = session.query(m.MailCollectionLink).filter_by(account_id=session.query(m.Account).filter_by(name=name).one().id)
        return token, {r.collection_id: r.mail_id for r in links}


def take(runtime, token, ident):
    with TestClient(create_game_app(runtime)) as client:
        response = receive(client, token, ident)
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        return session.query(m.MailSupplyGrant).filter_by(mail_id=ident).one().consumable_id


def test_native_receipt_creates_instance_without_immediate_ap_and_uses_original_archive_id(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        assert collection(client, token).json() == {"unlockIdList": [], "extraData": []}
        assert post(client, token, "listMailBox", {"mailIdList": [ids[FIRST]]}).json()["mailList"][0]["collectionId"] == FIRST
        response = receive(client, token, ids[FIRST])
        assert response.status_code == 200, response.text
        after = runtime.sync(token)["user"]
        assert apply(before, response.json()["playerDataDelta"]) == after
        assert after["status"]["ap"] == before["status"]["ap"] and AP not in after["inventory"]
        assert collection(client, token).json() == {"unlockIdList": [FIRST], "extraData": []}
        assert receive(client, login(runtime), ids[FIRST]).json() == response.json()
        assert receive(client, token, ids[FIRST], key="another-native-seq").json()["items"] == []
    with runtime.database.transaction(write=False) as session:
        source = session.query(m.MailSupplyGrant).one()
        lot = session.get(m.Consumable, source.consumable_id)
        assert (source.credited, source.spent, source.expired, lot.count, lot.expires_at) == (1, 0, 0, 1, EXPIRY)
        assert session.get(m.MailAttachmentGrant, ids[FIRST]).ap_amount == 0
        assert after["consumable"][AP] == {str(lot.id): {"ts": EXPIRY, "count": 1}}


def test_fixed_activity_cutoff_includes_late_creation_and_excludes_exact_cutoff(supply_runtime):
    runtime = supply_runtime
    clock(runtime, NOW+30)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "LateEligible")
    late, ids = activate(runtime, NOW+40, "LateEligible")
    assert set(ids) == {FIRST, SECOND}
    clock(runtime, NOW+40)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "AtCutoff")
    excluded, empty = activate(runtime, NOW+41, "AtCutoff")
    assert empty == {}
    with TestClient(create_game_app(runtime)) as client:
        assert take(runtime, late, ids[FIRST]) > 0
        assert collection(client, excluded).json() == {"unlockIdList": [], "extraData": []}


def test_two_mail_sources_and_activity_same_item_keep_all_instances(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime, NOW+40)
    first, second = take(runtime, token, ids[FIRST]), take(runtime, token, ids[SECOND])
    sign(runtime, token, 1)
    with TestClient(create_game_app(runtime)) as client:
        assert checkin_claim(client, token, 1).status_code == 200
        before = runtime.sync(token)["user"]
        lots = before["consumable"][AP]
        assert len(lots) == 3 and lots[str(first)]["ts"] == EXPIRY and lots[str(second)]["ts"] == EXPIRY+86400
        activity = next(int(k) for k in lots if int(k) not in {first, second})
        assert lots[str(activity)]["count"] == 2 and lots[str(activity)]["ts"] == NOW+4*86400
        for index, instance in enumerate((first, activity, second)):
            response = use(client, token, instance, key=f"source-{index}")
            assert response.status_code == 200, response.text
            after = runtime.sync(token)["user"]
            assert after["status"]["ap"] == before["status"]["ap"]+120
            assert apply(before, response.json()["playerDataDelta"]) == after
            before = after


def test_use_preserves_future_anchor_and_cannot_spend_before_receipt(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime)
    instance = take(runtime, token, ids[FIRST])
    clock(runtime, NOW+19)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        rejected = use(client, token, instance)
        assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "MAIL_SUPPLY_BEFORE_RECEIPT"
        assert read_rows(runtime.settings.database_path) == before
        clock(runtime, NOW+21)
        with runtime.database.transaction() as session:
            state = session.get(m.SanityState, 1)
            state.current, state.last_recovery_at = 20, NOW+600
        response = use(client, token, instance)
        assert response.status_code == 200, response.text
        assert use(client, login(runtime), instance).json() == response.json()
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.SanityState, 1).current == 140 and session.get(m.SanityState, 1).last_recovery_at == NOW+600
        assert session.get(m.MailSupplyGrant, (ids[FIRST], AP)).spent == 1


def test_expiry_deletion_and_rewind_keep_collection_without_reviving_supply(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime, NOW+40)
    first, second = take(runtime, token, ids[FIRST]), take(runtime, token, ids[SECOND])
    with TestClient(create_game_app(runtime)) as client:
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": list(ids.values())}).status_code == 200
        clock(runtime, EXPIRY)
        assert use(client, token, first, key="last-second").status_code == 200
        clock(runtime, EXPIRY+86401)
        assert runtime.sync(token)["user"]["consumable"][AP][str(second)]["count"] == 0
        clock(runtime, NOW+41)
        assert use(client, token, second, key="rewound-expiry").status_code == 409
        assert collection(client, token).json() == {"unlockIdList": sorted([FIRST, SECOND]), "extraData": []}
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.MailSupplyGrant, (ids[SECOND], AP)).expired == 1


@pytest.mark.parametrize("typed", [False, True])
def test_same_item_or_same_content_without_source_is_501_and_batch_rolls_back(supply_runtime, typed):
    runtime = supply_runtime
    token, ids = activate(runtime)
    reward = {"id": AP, "count": 1, **({"type": "AP_SUPPLY"} if typed else {})}
    unlinked = seed(runtime, [reward])
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, unlinked).status_code == 501
        assert read_rows(runtime.settings.database_path) == before
        assert post(client, token, "receiveAllMail", {"mailIdList": [ids[FIRST], unlinked]}, key="atomic-mail-supply").status_code == 501
    assert read_rows(runtime.settings.database_path) == before


def test_gm_preparation_has_fixed_drug_expiry_and_suppresses_second_natural_envelope(supply_runtime):
    runtime = supply_runtime
    token = login(runtime)
    clock(runtime, NOW+21)
    with admin_client(runtime) as admin:
        response = gm(admin, ident=FIRST, lifetime=31*86400)
        assert response.status_code == 200, response.text
        key = response.json()["collectionMail"]["mailId"]
        entries = {r["id"]: r for r in admin.get("/api/mail-collections").json()["entries"]}
        assert entries[FIRST]["availableNow"] and not entries[SECOND]["availableNow"]
        assert entries[FIRST]["attachmentExpiresAt"] == EXPIRY
    runtime.sync(token)
    instance = take(runtime, token, key)
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.MailCampaignDelivery).count() == 0
        assert session.get(m.Mail, key).expires_at == EXPIRY+1 and session.get(m.Consumable, instance).expires_at == EXPIRY
    with admin_client(runtime) as admin:
        state = admin.get("/api/session")
        assert state.status_code == 200
        assert admin.get("/api/accounts/1").json()["mailSupplies"][0]["instId"] == instance


@pytest.mark.parametrize("at,status", [(NOW+19, 409), (EXPIRY+1, 409)])
def test_gm_does_not_prepare_supply_before_release_or_after_deadline(supply_runtime, at, status):
    runtime = supply_runtime
    clock(runtime, at)
    before = read_rows(runtime.settings.database_path)
    with admin_client(runtime) as admin:
        assert gm(admin, ident=FIRST).status_code == status
    assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("instance", [2**31, 2**63, 10**40])
def test_native_instance_integer_range_rejects_before_sql(supply_runtime, instance):
    runtime = supply_runtime
    token = login(runtime)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert use(client, token, instance).status_code == 422
    assert read_rows(runtime.settings.database_path) == before


def test_concurrent_distinct_sequences_cannot_use_one_dose_twice(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime)
    instance = take(runtime, token, ids[FIRST])
    with TestClient(create_game_app(runtime)) as client, ThreadPoolExecutor(max_workers=3) as workers:
        responses = list(workers.map(lambda n: use(client, token, instance, key=f"concurrent-{n}"), range(5)))
    assert sorted(r.status_code for r in responses) == [200, 400, 400, 400, 400]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.MailSupplyGrant, (ids[FIRST], AP)).spent == 1


def test_foreign_instance_and_overflow_do_not_change_any_tables(supply_runtime):
    runtime = supply_runtime
    token, ids = activate(runtime)
    instance = take(runtime, token, ids[FIRST])
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "ForeignSupply")
    foreign = login(runtime, "ForeignSupply")
    runtime.sync(foreign)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        assert use(client, foreign, instance).status_code == 404
        assert read_rows(runtime.settings.database_path) == before
        with runtime.database.transaction() as session:
            session.get(m.SanityState, 1).current = 2_000_000_000
        before = read_rows(runtime.settings.database_path)
        assert use(client, token, instance).status_code == 400
    assert read_rows(runtime.settings.database_path) == before


def test_generic_gain_of_timed_supply_requires_explicit_source(supply_runtime):
    runtime = supply_runtime
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(DomainError, match="期限"):
        with runtime.database.transaction() as session:
            Context(session, runtime.data, 1).change_item(AP, 1)
    assert read_rows(runtime.settings.database_path) == before


def test_unmatched_archive_expiry_is_not_enabled_by_shared_item_type(supply_runtime):
    runtime = supply_runtime
    clock(runtime, NOW+21)
    before = read_rows(runtime.settings.database_path)
    with admin_client(runtime) as admin:
        assert gm(admin, ident=UNKNOWN).status_code == 501
    assert read_rows(runtime.settings.database_path) == before


def test_empty_mail_supply_table_with_wrong_columns_refuses_startup(supply_runtime):
    runtime = supply_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE mail_supply_grants")
        db.execute("CREATE TABLE mail_supply_grants (mail_id INTEGER)")
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_0056_upgrade_preserves_old_unknown_claim_without_inventing_instances(supply_runtime):
    runtime = supply_runtime
    key = seed(runtime, [{"id": AP, "type": "AP_SUPPLY", "count": 1}])
    with runtime.database.transaction() as session:
        row = session.get(m.Mail, key)
        row.claimed, row.read = True, True
        mail.record(Context(session, runtime.data, 1), row)
        binding = mail_attachments.legacy_definition({name: getattr(row, name) for name in mail_attachments.FIELDS})
        from terralocal.server.gamedata.repository import fingerprint

        session.add(m.MailAttachmentGrant(mail_id=key, account_id=1, policy=mail_attachments.LEGACY, legacy=True,
            rules_hash=fingerprint(binding), definition=binding, ap_amount=0))
        session.add(m.InventoryItem(account_id=1, item_id=AP, count=7))
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE mail_supply_grants")
        db.execute("UPDATE alembic_version SET version_num=?", (MAIL_COLLECTION_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(upgraded.settings.database_path)
        assert set(after)-set(before) == {mail_supplies.TABLE} and after[mail_supplies.TABLE] == []
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert after["alembic_version"] == [(REVISION,)]
    finally:
        upgraded.database.close()


@pytest.mark.parametrize("damage", ["table", "row", "grant-event", "used-event", "expiry-event", "definition",
    "rules-hash", "data", "owner", "instance", "item", "expiry", "credited", "spent", "granted-at", "duplicate-grant", "bad-ap"])
def test_corrupt_saved_supply_is_rejected_before_any_startup_mutation(supply_runtime, damage):
    runtime = supply_runtime
    token, ids = activate(runtime)
    instance = take(runtime, token, ids[FIRST])
    with TestClient(create_game_app(runtime)) as client:
        assert use(client, token, instance).status_code == 200
    if damage == "expiry-event":
        clock(runtime, EXPIRY+1)
        runtime.sync(token)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        statements = {
            "table": "DROP TABLE mail_supply_grants", "row": "DELETE FROM mail_supply_grants",
            "grant-event": "DELETE FROM domain_events WHERE event_type='MailSupplyGranted'",
            "used-event": "DELETE FROM domain_events WHERE event_type='MailSupplyUsed'",
            "expiry-event": "DELETE FROM domain_events WHERE event_type='MailSupplyExpired'",
            "definition": "UPDATE mail_supply_grants SET definition='{}'", "rules-hash": "UPDATE mail_supply_grants SET rules_hash='wrong'",
            "data": "UPDATE mail_supply_grants SET gamedata_hash='wrong'", "owner": "UPDATE mail_supply_grants SET account_id=99999",
            "instance": "UPDATE mail_supply_grants SET consumable_id=99999", "item": f"UPDATE consumables SET item_id='4001' WHERE id={instance}",
            "expiry": f"UPDATE consumables SET expires_at=expires_at+1 WHERE id={instance}",
            "credited": "UPDATE mail_supply_grants SET credited=2", "spent": "UPDATE mail_supply_grants SET spent=0",
            "granted-at": "UPDATE mail_supply_grants SET granted_at=granted_at+1",
            "duplicate-grant": "INSERT INTO domain_events SELECT 'duplicate-mail-supply',account_id,event_type,payload,occurred_at FROM domain_events WHERE event_type='MailSupplyGranted' LIMIT 1",
            "bad-ap": "UPDATE domain_events SET payload=json_set(payload,'$.ap',1) WHERE event_type='MailSupplyUsed'",
        }
        db.execute(statements[damage])
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_cold_and_fresh_runtime_restore_keep_consumed_and_deleted_mail_history(supply_runtime, tmp_path):
    runtime = supply_runtime
    token, ids = activate(runtime)
    instance = take(runtime, token, ids[FIRST])
    with TestClient(create_game_app(runtime)) as client:
        assert use(client, token, instance).status_code == 200
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [ids[FIRST]]}).status_code == 200
    view = runtime.sync(token)["user"]
    before = read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path) == before and cold.sync(token)["user"] == view
        fresh = tmp_path/"fresh"/"data"
        shutil.copytree(runtime.settings.data_dir, fresh, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
        with sqlite3.connect(runtime.settings.database_path) as source, sqlite3.connect(fresh/"terralocal.sqlite3") as destination:
            source.backup(destination)
        accepted = accepted_snapshot(fresh/"cache"/IDENTITY, tmp_path/"accepted"/IDENTITY)
        restored = Runtime(Settings(data_dir=fresh, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
        try:
            assert read_rows(restored.settings.database_path) == before and restored.sync(token)["user"] == view
            with TestClient(create_game_app(restored)) as client:
                assert collection(client, token).json() == {"unlockIdList": [FIRST], "extraData": []}
        finally:
            restored.database.close()
    finally:
        cold.database.close()
