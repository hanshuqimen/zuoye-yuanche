"""Real mailbox DTOs, cross-route atomic claims and non-destructive lifecycle saves."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_activity_checkin_transactions import AP, checkin_tables
from test_activity_login_transactions import FURNITURE, LINK, read_rows
from test_limited_headhunting_transactions import NOW, build_runtime, clock, login
from test_linkage_headhunting_transactions import FIRST, TICKET_TEN
from test_push_poll import test_poll_reports_current_mail_flags_without_claiming_rewards as check_poll
from test_status_refresh import test_restrictions_and_mail_flags_are_account_scoped as check_refresh

from terralocal.config import Settings
from terralocal.server.domain import accounts, mail
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import Context
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import ACTIVITY_COSMETIC_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def mail_runtime(tmp_path):
    runtime = build_runtime(tmp_path, change=checkin_tables)
    yield runtime
    runtime.database.close()


def seed(runtime, items=(), *, owner=1, created=NOW-60, expires=NOW+300, claimed=False):
    with runtime.database.transaction() as session:
        row = m.Mail(account_id=owner, title="Owned QA mail", body="Owned synthetic protocol test",
                     sender="TerraLocal", rewards=list(items), created_at=created, expires_at=expires,
                     read=claimed, claimed=claimed)
        session.add(row)
        session.flush()
        return row.id


def post(client, token, route, body, key="mail-seq"):
    return client.post("/mail/"+route, headers={"secret": token, "seqnum": key}, json=body)


def meta(client, token, at=NOW):
    return post(client, token, "getMetaInfoList", {"from": at})


def receive(client, token, ident, key="mail-seq", **fields):
    return post(client, token, "receiveMail", {"mailId": ident, **fields}, key)


def test_meta_result_is_list_and_current_from_does_not_hide_existing_mail(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    before_user = runtime.sync(token)["user"]
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        current, zero = meta(client, token), meta(client, token, 0)
        assert current.status_code == zero.status_code == 200
        assert current.json() == zero.json() and set(current.json()) == {"result"}
        row = next(r for r in current.json()["result"] if r["mailId"] == ident)
        assert row == {"mailId": ident, "surveyMailId": "", "state": 0,
                       "createTime": NOW-60, "hasItem": 1, "type": 0}
        result = post(client, token, "listMailBox", {"mailIdList": [ident, ident]})
        assert result.status_code == 200, result.text
        assert len(result.json()["mailList"]) == 1
        row = result.json()["mailList"][0]
        assert row["items"] == [{"id": "4001", "type": "GOLD", "count": 12}]
        assert (row["createAt"], row["expireAt"], row["receiveAt"]) == (NOW-60, NOW+300, 0)
        assert row["from"] == "TerraLocal" and row["uid"] == before_user["status"]["uid"]
        assert result.json()["surveyMailList"] == []
    assert read_rows(runtime.settings.database_path) == before


def test_concurrent_receive_relogin_retry_and_new_mail_reusing_sequence(mail_runtime):
    runtime = mail_runtime
    first = seed(runtime, [{"id": "4001", "count": 12}, {"id": "4001", "count": 12}])
    second = seed(runtime, [{"id": "4001", "count": 7}])
    token = login(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: receive(client, token, first), range(5)))
        assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies), [r.text for r in replies]
        after = runtime.sync(token)["user"]
        assert apply(before, replies[0].json()["playerDataDelta"]) == after
        assert after["status"]["gold"] == before["status"]["gold"] + 24
        assert len(replies[0].json()["items"]) == 2
        renewed = login(runtime)
        assert receive(client, renewed, first).json() == replies[0].json()
        assert receive(client, renewed, first, key="new-sequence").json()["items"] == []
        assert receive(client, renewed, second).status_code == 200
        assert runtime.sync(renewed)["user"]["status"]["gold"] == before["status"]["gold"] + 31
        result = post(client, renewed, "listMailBox", {"mailIdList": [first]})
        assert result.json()["mailList"][0]["receiveAt"] == NOW
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.NativeMailState, first)
        assert row.received_at == NOW and not row.legacy_claimed


def test_bulk_character_furniture_and_local_native_routes_share_one_claim(mail_runtime):
    runtime = mail_runtime
    first = seed(runtime, [{"id": FIRST, "type": "CHAR", "count": 1}, {"id": FURNITURE, "count": 2}])
    second = seed(runtime, [{"id": "7001", "count": 4}])
    token = login(runtime)
    before = runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        reply = post(client, token, "receiveAllMail", {"mailIdList": [first, first, second], "sysMailIdList": []})
        assert reply.status_code == 200, reply.text
        after = runtime.sync(token)["user"]
        assert apply(before, reply.json()["playerDataDelta"]) == after
        assert next(i for i in reply.json()["items"] if i["type"] == "CHAR")["charGet"]["charId"] == FIRST
        assert after["building"]["furniture"][FURNITURE]["count"] == 2
        assert after["inventory"]["7001"] == before["inventory"].get("7001", 0) + 4
        local = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "local"}, json={"mailIds": [first]})
        assert local.status_code == 200 and local.json()["rewards"] == []
        third = seed(runtime, [{"id": "4001", "count": 9}])
        local = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "local-other"}, json={"mailIds": [third]})
        assert local.status_code == 200, local.text
        assert receive(client, token, third, key="native-other").json()["items"] == []


def test_unreceived_cannot_be_removed_and_tombstone_survives_rewind(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        before = read_rows(runtime.settings.database_path)
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [ident]}).status_code == 409
        assert read_rows(runtime.settings.database_path) == before
        assert receive(client, token, ident).status_code == 200
        deleted = post(client, token, "removeAllReceivedMail", {"mailIdList": [ident]})
        assert deleted.status_code == 200, deleted.text
        assert post(client, login(runtime), "removeAllReceivedMail", {"mailIdList": [ident]}).json() == deleted.json()
        assert ident not in {r["mailId"] for r in meta(client, token).json()["result"]}
        clock(runtime, NOW-1)
        assert ident not in {r["mailId"] for r in meta(client, token).json()["result"]}
        assert receive(client, token, ident, key="rewind-receive").status_code == 409
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Mail, ident) is not None
        assert session.get(m.NativeMailState, ident).removed_at == NOW


@pytest.mark.parametrize("observer", ["meta", "status", "push"])
def test_future_mail_flags_and_observed_expiry_are_server_time_authoritative(mail_runtime, observer):
    runtime = mail_runtime
    with runtime.database.transaction() as session:
        for row in session.query(m.Mail):
            row.read = True
    ident = seed(runtime, [{"id": "4001", "count": 12}], created=NOW+1, expires=NOW+30)
    token = login(runtime)
    assert not runtime.sync(token)["user"]["pushFlags"]["hasGifts"]
    with TestClient(create_game_app(runtime)) as client:
        before = read_rows(runtime.settings.database_path)
        assert receive(client, token, ident).status_code == 409
        assert read_rows(runtime.settings.database_path) == before
        clock(runtime, NOW+1)
        assert runtime.sync(token)["user"]["pushFlags"]["hasGifts"]
        clock(runtime, NOW+30)
        if observer != "meta":
            observed = client.post("/account/syncStatus" if observer == "status" else "/account/syncPushMessage",
                headers={"secret": token}, json={"modules": 1} if observer == "status" else {})
            assert observed.status_code == 200, observed.text
            with runtime.database.transaction(write=False) as session:
                assert session.get(m.NativeMailState, ident).expired_at == NOW+30
        assert ident not in {r["mailId"] for r in meta(client, token, 0).json()["result"]}
        clock(runtime, NOW+2)
        assert ident not in {r["mailId"] for r in meta(client, token).json()["result"]}
        assert receive(client, token, ident, key="after-expiry").status_code == 409
        assert not runtime.sync(token)["user"]["pushFlags"]["hasGifts"]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.NativeMailState, ident).expired_at == NOW+30


def test_permanent_local_mail_uses_documented_finite_client_bound(mail_runtime):
    runtime = mail_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        result = post(client, token, "listMailBox", {"mailIdList": [1]})
        assert result.status_code == 200, result.text
        assert result.json()["mailList"][0]["expireAt"] == MAX_TIMESTAMP
        assert receive(client, token, 1).json()["items"] == []


def test_v002_system_category_is_bound_to_the_owned_mail_record(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    # Explicit owned fixture, not an inferred official delivery from the sender name.
    with runtime.database.transaction() as session:
        mail.record(Context(session, runtime.data, 1), session.get(m.Mail, ident), kind=mail.SYSTEM)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        item = next(r for r in meta(client, token).json()["result"] if r["mailId"] == ident)
        assert item["type"] == 1
        assert post(client, token, "listMailBox", {"sysMailIdList": [ident]}).status_code == 200
        assert receive(client, token, ident).status_code == 404
        assert receive(client, token, ident, type=1).status_code == 200


def test_local_mail_api_keeps_expired_error_and_can_receive_owned_system_category(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    expired = seed(runtime, expires=NOW-1)
    with runtime.database.transaction() as session:
        mail.record(Context(session, runtime.data, 1), session.get(m.Mail, ident), kind=mail.SYSTEM)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "system"},
                               json={"mailIds": [ident]})
        assert response.status_code == 200, response.text
        before = read_rows(runtime.settings.database_path)
        response = client.post("/local/v1/mail/claim", headers={"secret": token, "seqnum": "expired"},
                               json={"mailIds": [expired]})
        assert response.status_code == 400 and response.json()["error"]["code"] == "MAIL_EXPIRED"
        assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("route", ["receiveAllMail", "removeAllReceivedMail", "listMailBox"])
def test_empty_explicit_mail_selection_is_not_a_command_to_process_all(mail_runtime, route):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        response = post(client, token, route, {"mailIdList": []})
        assert response.status_code == 200, response.text
        if route == "listMailBox":
            assert response.json()["mailList"] == []
        elif route == "receiveAllMail":
            assert response.json()["items"] == []
    with runtime.database.transaction(write=False) as session:
        assert not session.get(m.Mail, ident).claimed


@pytest.mark.parametrize("damage", ["unknown", "wrong-type", "boolean-count", "negative", "overflow"])
def test_invalid_or_overflowing_mail_rewards_do_not_partially_credit(mail_runtime, damage):
    runtime = mail_runtime
    item = {"id": "4001", "count": 1}
    if damage == "unknown":
        item["id"] = "unknown"
    elif damage == "wrong-type":
        item["type"] = "DIAMOND"
    elif damage == "boolean-count":
        item["count"] = True
    elif damage == "negative":
        item["count"] = -1
    else:
        item["count"] = 2_000_000_000
    ident = seed(runtime, [{"id": "4001", "count": 3}, item])
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = receive(client, token, ident)
        assert response.status_code == (400 if damage == "overflow" else 503), response.text
    assert read_rows(runtime.settings.database_path) == before


def test_existing_poll_and_status_mail_contracts_with_accepted_fixture(mail_runtime):
    runtime = mail_runtime
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        check_poll(client, runtime, token)
        # Use a distinct name for the second fixture's independent account.
        with runtime.database.transaction() as session:
            session.query(m.Account).filter_by(name="Other").one().name = "PollOther"
        check_refresh(client, runtime, token)


@pytest.mark.parametrize("route,body,status", [
    ("getMetaInfoList", {}, 422), ("getMetaInfoList", {"from": True}, 422),
    ("receiveMail", {"mailId": "1"}, 422), ("receiveMail", {"mailId": False}, 422),
    ("receiveMail", {"mailId": 0}, 422), ("receiveMail", {"mailId": 1, "type": 7}, 422),
    ("receiveMail", {"mailId": 1, "type": 2}, 501),
    ("receiveAllMail", {"mailIdList": [True]}, 422), ("listMailBox", {"mailIds": [1]}, 422),
    ("listMailBox", {"surveyMailIdList": ["qa_survey"]}, 501),
    ("removeAllReceivedMail", {"surveyMailIdList": ["qa_survey"]}, 501),
])
def test_bad_or_unsupported_requests_do_not_modify_any_table(mail_runtime, route, body, status):
    runtime = mail_runtime
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = post(client, token, route, body)
        assert response.status_code == status, response.text
    assert read_rows(runtime.settings.database_path) == before


def test_mail_collection_is_explicitly_unsupported_without_invented_empty_ownership(mail_runtime):
    runtime = mail_runtime
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/mailCollection/getList", headers={"secret": token}, json={})
        assert response.status_code == 501, response.text
    assert read_rows(runtime.settings.database_path) == before


def test_foreign_or_wrong_category_and_mixed_unsupported_rewards_are_atomic(mail_runtime):
    runtime = mail_runtime
    own = seed(runtime, [{"id": "4001", "count": 12}])
    unsupported = seed(runtime, [{"id": AP, "type": "AP_SUPPLY", "count": 1}])
    with runtime.database.transaction() as session:
        other = accounts.create_account(session, runtime.data, "OtherMailDoctor").id
    foreign = seed(runtime, owner=other)
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        before = read_rows(runtime.settings.database_path)
        assert post(client, token, "receiveAllMail", {"mailIdList": [own, foreign]}).status_code == 404
        assert post(client, token, "receiveAllMail", {"sysMailIdList": [own]}).status_code == 404
        assert post(client, token, "receiveAllMail", {"mailIdList": [own, unsupported]}).status_code == 501
        assert read_rows(runtime.settings.database_path) == before


def test_mail_claim_failure_rolls_back_source_wallet_and_receipt(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    runtime.sync(token)
    before = read_rows(runtime.settings.database_path)

    def reject(mapper, connection, target):
        raise RuntimeError("mail receipt fault")

    event.listen(m.Receipt, "before_insert", reject)
    try:
        with TestClient(create_game_app(runtime)) as client, pytest.raises(RuntimeError, match="mail receipt fault"):
            receive(client, token, ident)
    finally:
        event.remove(m.Receipt, "before_insert", reject)
    assert read_rows(runtime.settings.database_path) == before


@pytest.mark.parametrize("damage", ["definition", "time", "claimed", "owner", "removed", "expired", "hash", "table", "source", "event"])
def test_mail_source_corruption_rejects_startup_before_writing(mail_runtime, damage):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, ident).status_code == 200
    runtime.database.close()
    sql = {
        "definition": "UPDATE mail_lifecycle_states SET definition='{}'",
        "time": "UPDATE mail_lifecycle_states SET received_at=1",
        "claimed": "UPDATE mails SET claimed=0 WHERE id=?",
        "owner": "UPDATE mail_lifecycle_states SET account_id=99999",
        "removed": "UPDATE mail_lifecycle_states SET removed_at=1",
        "expired": "UPDATE mail_lifecycle_states SET expired_at=1",
        "hash": "UPDATE mail_lifecycle_states SET rules_hash='wrong'",
        "table": "DROP TABLE mail_lifecycle_states",
        "source": "DELETE FROM mail_lifecycle_states",
        "event": "DELETE FROM domain_events WHERE event_type='MailReceived'",
    }[damage]
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute(sql, (ident,) if damage == "claimed" else ())
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_mail_and_activity_voucher_sources_cannot_share_one_credit(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": TICKET_TEN, "type": "LINKAGE_TKT_GACHA_10", "count": 1}])
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, ident).status_code == 200
        activity = client.post("/activity/loginOnly/getReward", headers={"secret": token, "seqnum": "activity"}, json={"activityId": LINK})
        assert activity.status_code == 200, activity.text
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("UPDATE timed_gacha_vouchers SET credited=1 WHERE item_id=?", (TICKET_TEN,))
        db.execute("UPDATE inventory_items SET count=1 WHERE item_id=?", (TICKET_TEN,))
    before = read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path) == before


def test_0052_upgrade_keeps_old_claimed_mail_without_inventing_receive_time(mail_runtime):
    runtime = mail_runtime
    ident = seed(runtime, claimed=True)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE mail_attachment_grants")
        db.execute("DROP TABLE mail_lifecycle_states")
        db.execute("UPDATE alembic_version SET version_num=?", (ACTIVITY_COSMETIC_REVISION,))
    before = read_rows(runtime.settings.database_path)
    upgraded = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        after = read_rows(runtime.settings.database_path)
        assert set(after) - set(before) == {mail.TABLE, "mail_attachment_grants"} and after[mail.TABLE] == []
        assert len(after["mail_attachment_grants"]) == 1
        assert all(after[k] == v for k, v in before.items() if k != "alembic_version")
        assert after["alembic_version"] == [(REVISION,)]
        token = login(upgraded)
        with TestClient(create_game_app(upgraded)) as client:
            result = post(client, token, "listMailBox", {"mailIdList": [ident]})
            assert result.json()["mailList"][0]["receiveAt"] == 0
            assert post(client, token, "removeAllReceivedMail", {"mailIdList": [ident]}).status_code == 200
        with upgraded.database.transaction(write=False) as session:
            row = session.get(m.NativeMailState, ident)
            assert row.legacy_claimed and row.received_at is None
    finally:
        upgraded.database.close()


def test_cold_and_fresh_directory_restore_keep_mail_claim_and_tombstone(mail_runtime, tmp_path):
    runtime = mail_runtime
    ident = seed(runtime, [{"id": "4001", "count": 12}])
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert receive(client, token, ident).status_code == 200
        assert post(client, token, "removeAllReceivedMail", {"mailIdList": [ident]}).status_code == 200
    expected_user, expected_rows = runtime.sync(token)["user"], read_rows(runtime.settings.database_path)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"] == expected_user
        assert read_rows(runtime.settings.database_path) == expected_rows
    finally:
        cold.database.close()
    restored_dir = tmp_path / "fresh-mail-restore"
    shutil.copytree(runtime.settings.data_dir, restored_dir, ignore=shutil.ignore_patterns("*.sqlite3", "*.sqlite3-*"))
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri()+"?mode=ro", uri=True) as original:
        with sqlite3.connect(restored_dir/"terralocal.sqlite3") as destination:
            original.backup(destination)
    accepted = accepted_snapshot(restored_dir/"cache"/IDENTITY, runtime.qa_accepted.reference)
    fresh = Runtime(Settings(data_dir=restored_dir, gamedata_hash=IDENTITY, tls=False), accepted_snapshot=accepted)
    try:
        assert fresh.sync(token)["user"] == expected_user
        assert read_rows(fresh.settings.database_path) == expected_rows
        with TestClient(create_game_app(fresh)) as client:
            assert ident not in {r["mailId"] for r in meta(client, token).json()["result"]}
    finally:
        fresh.database.close()
