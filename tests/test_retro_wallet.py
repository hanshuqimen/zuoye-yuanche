"""Archive transactions on new synthetic saves; no client or official saves."""

import copy
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from test_retro_stage_catalog import RETRO_ID, tables

from terralocal.config import Settings
from terralocal.server.domain import accounts, retro
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.persistence.migrations import RETRO_REVISION, SQUAD_TEMPLATE_REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import BackupService, recover_backup
from terralocal.server.services.runtime import Runtime

CN = timezone(timedelta(hours=8))
AT = int(datetime(2026, 12, 6, 12, tzinfo=CN).timestamp())
MONDAY = int(datetime(2026, 12, 7, 4, tzinfo=CN).timestamp())
IDS = (RETRO_ID,) + tuple(f"synthetic_archive_{i}" for i in range(2, 9))


def fixture_tables():
    data = tables()
    const = data["gamedata_const"]
    const.update(maxPlayerLevel=120, playerApMap=[20] * 120, playerExpMap=[100] * 119)
    for i, ident in enumerate(IDS[1:], 2):
        activity = f"synthetic_activity_{i}"
        data["activity_table"]["basicInfo"][activity] = {}
        row = copy.deepcopy(data["retro_table"]["retroActList"][RETRO_ID])
        row.update(retroId=ident, linkedActId=[activity], index=i)
        data["retro_table"]["retroActList"][ident] = row
    return data


def create_runtime(path, *, preset="Vanilla"):
    source = path / "source"
    source.mkdir()
    for name, value in fixture_tables().items():
        (source / f"{name}.json").write_text(json.dumps(value), encoding="utf8")
    manifest = import_data(source, path / "data/cache")
    settings = Settings(data_dir=path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    rt = Runtime(settings)
    with rt.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", AT
        accounts.create_account(session, rt.data, "ArchiveDoctor", preset)
        auth = accounts.login(session, settings, name="ArchiveDoctor")
    rt.sync(auth["secret"])
    return rt, auth["secret"]


@pytest.fixture
def wallet(tmp_path):
    rt, secret = create_runtime(tmp_path)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client
    rt.database.close()


def user(rt, owner=1):
    with rt.database.transaction(write=False) as session:
        return SyncDataAssembler(Context(session, rt.data, owner)).assemble()


def rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return {row[0]: db.execute('SELECT * FROM "' + row[0] + '" ORDER BY rowid').fetchall()
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}


def post(rt, client, secret, ident, key, expected=200):
    before = user(rt)
    held = rows(rt.database.path) if expected != 200 else None
    response = client.post("/retro/unlockRetroBlock", json={"retroId": ident},
                           headers={"secret": secret, "seqnum": key})
    assert response.status_code == expected, response.text
    if expected == 200:
        assert apply(before, response.json()["playerDataDelta"]) == user(rt)
    else:
        assert rows(rt.database.path) == held
    return response


def relogin(rt):
    with rt.database.transaction() as session:
        auth = accounts.login(session, rt.settings, name="ArchiveDoctor")
    return auth["secret"]


def set_time(rt, at):
    with rt.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def test_bound_initial_state_has_real_balance_and_pending_week(wallet):
    rt, secret, _ = wallet
    value = user(rt)["retro"]
    assert value == {"coin": 2, "supplement": True,
                     "block": {ident: {"locked": True, "open": False} for ident in IDS},
                     "trail": {}, "rewardPerm": []}
    assert rt.sync(secret)["user"] == user(rt)
    with rt.database.transaction(write=False) as session:
        account = session.get(m.RetroAccount, 1)
        assert account.gamedata_hash == rt.data.manifest["hash"] and account.last_login_binding
        assert [(e.kind, e.amount, e.balance_after) for e in session.query(m.RetroCoinEvent)] == [("INITIAL", 2, 2)]
    retro.preflight(rt.data, rt.database.path)


@pytest.mark.parametrize("preset", ["Vanilla", "Progressed", "Sandbox"])
def test_each_preset_gets_finite_independent_archive_wallet(tmp_path, preset):
    rt, _ = create_runtime(tmp_path, preset=preset)
    try:
        assert user(rt)["retro"]["coin"] == 2 and all(v["locked"] for v in user(rt)["retro"]["block"].values())
        retro.preflight(rt.data, rt.database.path)
    finally:
        rt.database.close()


def test_exact_opaque_id_retries_delta_and_conflict_are_atomic(wallet):
    rt, secret, client = wallet
    first = post(rt, client, secret, RETRO_ID, "one").json()
    assert first["result"] == 0
    assert user(rt)["retro"]["coin"] == 1
    assert user(rt)["retro"]["block"][RETRO_ID] == {"locked": False, "open": False}
    assert post(rt, client, secret, RETRO_ID, "one").json() == first
    post(rt, client, secret, RETRO_ID, "semantic-retry")
    assert user(rt)["retro"]["coin"] == 1
    post(rt, client, secret, IDS[1], "one", 409)
    with rt.database.transaction(write=False) as session:
        assert session.query(m.RetroCoinEvent).filter_by(kind="UNLOCK").count() == 1
        assert not session.query(m.StageProgress).count()
    retro.preflight(rt.data, rt.database.path)


@pytest.mark.parametrize("payload", [{"retroId": ""}, {"retroId": 1}, {"retroId": "x" * 257},
                                      {"retroId": RETRO_ID, "coin": 99}])
def test_bad_requests_cannot_write_wallet(wallet, payload):
    rt, secret, client = wallet
    held = rows(rt.database.path)
    reply = client.post("/retro/unlockRetroBlock", json=payload, headers={"secret": secret, "seqnum": "bad"})
    assert reply.status_code == 422 and rows(rt.database.path) == held


def test_unknown_not_open_and_insufficient_do_not_charge(wallet):
    rt, secret, client = wallet
    post(rt, client, secret, "not-in-table", "unknown", 404)
    start = rt.data.retro.activity(RETRO_ID)["startTime"]
    set_time(rt, start - 1)
    post(rt, client, secret, RETRO_ID, "closed", 409)
    set_time(rt, AT)
    post(rt, client, secret, IDS[0], "paid-one")
    post(rt, client, secret, IDS[1], "paid-two")
    post(rt, client, secret, IDS[2], "no-money", 409)
    assert user(rt)["retro"]["coin"] == 0


def test_same_login_reads_do_not_claim_but_new_login_claims_once(wallet):
    rt, secret, client = wallet
    post(rt, client, secret, RETRO_ID, "unlock")
    assert rt.sync(secret)["user"]["retro"]["coin"] == 1
    secret2 = relogin(rt)
    state = rt.sync(secret2)["user"]["retro"]
    assert state["coin"] == 2 and state["supplement"] is False
    assert rt.sync(secret)["user"]["retro"] == state
    post(rt, client, secret2, IDS[1], "another")
    assert rt.sync(relogin(rt))["user"]["retro"]["coin"] == 1
    with rt.database.transaction(write=False) as session:
        week = session.query(m.RetroWeek).one()
        assert (week.granted, week.claim_level, week.cap) == (1, 1, 2)
        assert session.query(m.RetroCoinEvent).filter_by(kind="WEEKLY").count() == 1
    retro.preflight(rt.data, rt.database.path)


def test_stale_login_cannot_consume_latest_login_opportunity(wallet):
    rt, secret, client = wallet
    post(rt, client, secret, IDS[0], "a")
    post(rt, client, secret, IDS[1], "b")
    new_secret = relogin(rt)
    assert rt.sync(secret)["user"]["retro"]["coin"] == 0
    assert rt.sync(new_secret)["user"]["retro"]["coin"] == 2
    assert user(rt)["retro"]["supplement"] is False


def test_failure_after_unlock_flush_rolls_back_coin_block_journal_and_receipt(wallet):
    rt, secret, client = wallet
    held = rows(rt.database.path)
    def fail(ctx):
        retro.unlock(ctx, RETRO_ID)
        raise DomainError("SYNTHETIC_FAILURE", "Synthetic post-flush rollback", 503)
    with pytest.raises(DomainError, match="Synthetic"):
        rt.mutate(secret, None, "rollback-key", "retro-unlock", {"retroId": RETRO_ID}, fail)
    assert rows(rt.database.path) == held
    post(rt, client, secret, RETRO_ID, "rollback-key")


def test_full_wallet_preserves_opportunity_and_login_id_reuse_is_detected(wallet):
    rt, secret, client = wallet
    secret2 = relogin(rt)
    assert rt.sync(secret2)["user"]["retro"]["supplement"] is True
    post(rt, client, secret2, IDS[0], "pay")
    # Own expired-session cleanup can reuse SQLite IDs; the private binding
    # must distinguish a later token rather than relying on increasing IDs.
    with rt.database.transaction() as session:
        session.query(m.LocalSession).delete()
    secret3 = relogin(rt)
    assert rt.sync(secret3)["user"]["retro"]["coin"] == 2
    assert user(rt)["retro"]["supplement"] is False
    retro.preflight(rt.data, rt.database.path)


def test_monday_boundary_and_successful_calendar_refresh(wallet):
    rt, secret, client = wallet
    for index in (0, 1):
        post(rt, client, secret, IDS[index], f"initial-{index}")
    secret = relogin(rt)
    rt.sync(secret)
    for index in (2, 3):
        post(rt, client, secret, IDS[index], f"weekly-{index}")
    set_time(rt, MONDAY - 1)
    secret = relogin(rt)
    assert rt.sync(secret)["user"]["retro"]["coin"] == 0
    set_time(rt, MONDAY)
    before = user(rt)
    small = client.post("/account/syncStatus", json={"modules": 4}, headers={"secret": secret})
    assert small.status_code == 200 and user(rt)["retro"]["coin"] == 0
    before = user(rt)
    reply = client.post("/account/syncStatus", json={"modules": 3207}, headers={"secret": secret})
    assert reply.status_code == 200 and apply(before, reply.json()["playerDataDelta"]) == user(rt)
    assert user(rt)["retro"]["coin"] == 2 and user(rt)["retro"]["supplement"] is False
    assert client.post("/account/syncStatus", json={"modules": 3207}, headers={"secret": secret}).status_code == 200
    with rt.database.transaction(write=False) as session:
        assert session.query(m.RetroWeek).count() == 2
        assert session.query(m.RetroCoinEvent).filter_by(kind="WEEKLY").count() == 2
    retro.preflight(rt.data, rt.database.path)


def test_failed_calendar_module_validation_cannot_grant_weekly_coins(wallet):
    rt, secret, client = wallet
    post(rt, client, secret, IDS[0], "a")
    post(rt, client, secret, IDS[1], "b")
    set_time(rt, MONDAY)
    with rt.database.transaction() as session:
        profile = session.get(m.PlayerProfile, 1)
        profile.flags = {**profile.flags, "medals": {"synthetic": 1}}
    held = rows(rt.database.path)
    reply = client.post("/account/syncStatus", json={"modules": 3207}, headers={"secret": secret})
    assert reply.status_code == 501 and rows(rt.database.path) == held
    with rt.database.transaction() as session:
        profile = session.get(m.PlayerProfile, 1)
        profile.flags = {key: value for key, value in profile.flags.items() if key != "medals"}
    assert client.post("/account/syncStatus", json={"modules": 3207}, headers={"secret": secret}).status_code == 200
    assert user(rt)["retro"]["coin"] == 2


def test_skipped_weeks_do_not_accumulate_and_rewind_does_not_reclaim(wallet):
    rt, secret, client = wallet
    post(rt, client, secret, IDS[0], "one")
    post(rt, client, secret, IDS[1], "two")
    secret = relogin(rt)
    rt.sync(secret)
    post(rt, client, secret, IDS[2], "three")
    post(rt, client, secret, IDS[3], "four")
    later = MONDAY + 28 * 86400
    set_time(rt, later)
    assert rt.sync(relogin(rt))["user"]["retro"]["coin"] == 2
    set_time(rt, AT)
    secret = relogin(rt)
    assert rt.sync(secret)["user"]["retro"]["supplement"] is False
    post(rt, client, secret, IDS[4], "spend-while-rewound")
    assert rt.sync(secret)["user"]["retro"]["coin"] == 1
    set_time(rt, later)
    assert rt.sync(secret)["user"]["retro"]["coin"] == 1
    with rt.database.transaction(write=False) as session:
        assert session.query(m.RetroWeek).count() == 2
        assert session.query(m.RetroCoinEvent).filter_by(kind="WEEKLY").count() == 2
    retro.preflight(rt.data, rt.database.path)


@pytest.mark.parametrize(("level", "expected"), [(59, 2), (60, 3)])
def test_actual_claim_uses_level_cap_and_freezes_its_basis(wallet, level, expected):
    rt, secret, client = wallet
    post(rt, client, secret, IDS[0], "a")
    post(rt, client, secret, IDS[1], "b")
    with rt.database.transaction() as session:
        session.get(m.PlayerProfile, 1).level = level
    assert rt.sync(relogin(rt))["user"]["retro"]["coin"] == expected
    with rt.database.transaction(write=False) as session:
        week = session.query(m.RetroWeek).one()
        assert (week.claim_level, week.cap, week.granted) == (level, expected, expected)
    with rt.database.transaction() as session:
        session.get(m.PlayerProfile, 1).level = 120
    retro.preflight(rt.data, rt.database.path)


def test_concurrent_semantic_retries_and_competing_purchases(wallet):
    rt, secret, client = wallet
    def send(pair):
        key, ident = pair
        return client.post("/retro/unlockRetroBlock", json={"retroId": ident},
                           headers={"secret": secret, "seqnum": key}).status_code
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(send, [("same-a", IDS[0]), ("same-b", IDS[0])])) == [200, 200]
        assert sorted(pool.map(send, [("race-a", IDS[1]), ("race-b", IDS[2])])) == [200, 409]
    assert user(rt)["retro"]["coin"] == 0
    with rt.database.transaction(write=False) as session:
        assert session.query(m.RetroCoinEvent).filter_by(kind="UNLOCK").count() == 2
    retro.preflight(rt.data, rt.database.path)


def test_account_isolation_and_uid_mismatch(wallet):
    rt, secret, client = wallet
    with rt.database.transaction() as session:
        other = accounts.create_account(session, rt.data, "OtherArchiveDoctor")
        other_uid = other.uid
    post(rt, client, secret, RETRO_ID, "owned")
    assert user(rt, other.id)["retro"]["coin"] == 2
    assert user(rt, other.id)["retro"]["block"][RETRO_ID]["locked"] is True
    held = rows(rt.database.path)
    reply = client.post("/retro/unlockRetroBlock", json={"retroId": IDS[1]},
                        headers={"secret": secret, "uid": other_uid, "seqnum": "mismatch"})
    assert reply.status_code == 401 and rows(rt.database.path) == held


def test_restart_exact_receipt_and_real_backup_restore(wallet, tmp_path):
    rt, secret, client = wallet
    saved_reply = post(rt, client, secret, RETRO_ID, "paid").json()
    rt.sync(relogin(rt))
    expected = rows(rt.database.path)
    service = BackupService(rt)
    saved = service.create()
    copied = tmp_path / "restored-copy.sqlite3"
    recover_backup(rt.settings, saved["name"], copied)
    assert rows(copied) == expected and len(expected) == 89
    rt.database.close()
    restarted = Runtime(rt.settings)
    try:
        assert rows(restarted.database.path) == expected
        assert restarted.mutate(secret, None, "paid", "retro-unlock", {"retroId": RETRO_ID},
                                lambda ctx: retro.unlock(ctx, RETRO_ID)) == saved_reply
    finally:
        restarted.database.close()


@pytest.mark.parametrize("fault", ["balance", "binding", "missing_week", "missing_unlock", "wrong_cap", "open_bit"])
def test_readonly_preflight_rejects_corrupt_ledgers_without_modifying_copy(wallet, tmp_path, fault):
    rt, secret, client = wallet
    post(rt, client, secret, IDS[0], "unlock")
    rt.sync(relogin(rt))
    target = tmp_path / f"invalid-{fault}.sqlite3"
    rt.database.backup(target)
    with closing(sqlite3.connect(target)) as db:
        if fault == "balance":
            db.execute("UPDATE retro_accounts SET coin=coin+1")
        elif fault == "binding":
            db.execute("UPDATE retro_accounts SET rules_hash=?", ("0" * 64,))
        elif fault == "missing_week":
            db.execute("DELETE FROM retro_weeks")
        elif fault == "missing_unlock":
            db.execute("DELETE FROM retro_coin_events WHERE kind='UNLOCK'")
        elif fault == "wrong_cap":
            db.execute("UPDATE retro_weeks SET cap=3 WHERE claimed_at IS NOT NULL")
        elif fault == "open_bit":
            db.execute("UPDATE retro_blocks SET opened=2")
        db.commit()
    held = target.read_bytes()
    with pytest.raises(ValueError):
        retro.preflight(rt.data, target)
    assert target.read_bytes() == held


@pytest.mark.parametrize("fault", ["orphan_wallet", "missing_parent", "incomplete_children", "orphan_child"])
def test_preflight_rejects_orphan_or_partial_legacy_archive_state(wallet, tmp_path, fault):
    rt, _, _ = wallet
    target = tmp_path / f"orphan-{fault}.sqlite3"
    rt.database.backup(target)
    with closing(sqlite3.connect(target)) as db:
        if fault == "orphan_wallet":
            db.execute("DELETE FROM accounts")
        elif fault == "missing_parent":
            db.execute("DROP TABLE retro_accounts")
            db.execute("DELETE FROM accounts")
        elif fault == "incomplete_children":
            db.execute("DROP TABLE retro_weeks")
        else:
            db.execute("UPDATE retro_blocks SET account_id=100")
        db.execute("UPDATE alembic_version SET version_num=?", (SQUAD_TEMPLATE_REVISION,))
        db.commit()
    held = target.read_bytes()
    with pytest.raises(ValueError):
        retro.preflight(rt.data, target)
    assert target.read_bytes() == held


@pytest.mark.parametrize("entry", ["online", "output"])
def test_corrupt_archive_cannot_replace_a_running_save(wallet, tmp_path, entry):
    rt, secret, client = wallet
    service = BackupService(rt)
    saved = service.create()
    path = service.directory / saved["name"]
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE retro_accounts SET coin=coin+1")
        db.commit()
    metadata = path.with_suffix(".json")
    info = json.loads(metadata.read_bytes())
    info["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    metadata.write_text(json.dumps(info), encoding="utf8")
    held = rows(rt.database.path)
    output = tmp_path / "must-not-activate.sqlite3"
    with pytest.raises(ValueError, match="归档"):
        if entry == "online":
            service.restore(saved["name"])
        else:
            recover_backup(rt.settings, saved["name"], output)
    assert rows(rt.database.path) == held and not output.exists()
    assert not list(service.directory.glob("before-restore-*"))
    post(rt, client, secret, RETRO_ID, "still-usable")


def test_existing_unbound_or_disabled_archive_data_is_never_seeded(runtime, tmp_path):
    separate = tmp_path / "separate-archive"
    separate.mkdir()
    rt, _ = create_runtime(separate)
    try:
        target = tmp_path / "legacy-unbound.sqlite3"
        runtime.database.backup(target)
        held = target.read_bytes()
        with pytest.raises(ValueError, match="已有账号缺少归档"):
            retro.preflight(rt.data, target)
        assert target.read_bytes() == held
        own = tmp_path / "archive-data-required.sqlite3"
        rt.database.backup(own)
        held = own.read_bytes()
        with pytest.raises(ValueError, match="不能移除归档"):
            retro.preflight(runtime.data, own)
        assert own.read_bytes() == held
    finally:
        rt.database.close()


def test_additive_0042_upgrade_preserves_all_old_rows(runtime, tmp_path):
    target = tmp_path / "owned-0042.sqlite3"
    runtime.database.backup(target)
    with closing(sqlite3.connect(target)) as db:
        for table in ("retro_coin_events", "retro_weeks", "retro_blocks", "retro_accounts"):
            db.execute('DROP TABLE "' + table + '"')
        db.execute("UPDATE alembic_version SET version_num=?", (SQUAD_TEMPLATE_REVISION,))
        db.commit()
    old = rows(target)
    assert len(old) == 85
    database = Database(target)
    try:
        database.initialize()
    finally:
        database.close()
    after = rows(target)
    assert len(after) == 89 and after["alembic_version"] == [(RETRO_REVISION,)]
    assert all(after[key] == value for key, value in old.items() if key != "alembic_version")
