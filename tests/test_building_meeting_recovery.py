"""Additive migrations, source preflight, cold reads and numeric UID admission."""
import json
import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import clue, make_runtime, offer
from natural_building_fixture import command
from test_building_meeting_save import full, node, post
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain.building_meeting_inventory import Clue, ClueCharacter
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_HIRE_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def test_new_accounts_use_unique_decimal_uids_without_changing_existing_identity(room):
    previous = command(room.runtime, lambda ctx: ctx.session.get(m.Account, 1).uid)
    with room.runtime.database.transaction() as session:
        created = [accounts.create_account(session, room.runtime.data, 'Numeric-' + str(index)) for index in range(3)]
        assert len({value.uid for value in created}) == 3
        assert all(value.uid.isascii() and value.uid.isdecimal() and 10_000_000 <= int(value.uid) <= 2**31 - 1
                   for value in created)
        for value in created:
            assert accounts.login(session, room.runtime.settings, uid=value.uid)['uid'] == value.uid
    assert command(room.runtime, lambda ctx: ctx.session.get(m.Account, 1).uid) == previous


def test_uid_allocation_retries_collisions_and_reports_exhaustion_without_writes(room, monkeypatch):
    current = command(room.runtime, lambda ctx: ctx.session.get(m.Account, 1).uid)
    number = int(current) - 10_000_000
    other = 17 if number != 17 else 18
    values = iter([number, other])
    monkeypatch.setattr(accounts.secrets, 'randbelow', lambda maximum: next(values))
    frozen = rows(room.runtime)
    with room.runtime.database.transaction() as session:
        assert accounts._new_uid(session) == str(10_000_000 + other)
    assert rows(room.runtime) == frozen
    monkeypatch.setattr(accounts.secrets, 'randbelow', lambda maximum: number)
    with room.runtime.database.transaction() as session, pytest.raises(DomainError) as failure:
        accounts._new_uid(session)
    assert failure.value.code == 'UID_ALLOCATION_FAILED' and rows(room.runtime) == frozen


@pytest.mark.parametrize('value', [None, True, 123, '', '0', '-1', '2147483648', 'a' * 24, '１２３'])
def test_unrepresentable_uid_never_gets_a_guessed_alias(value):
    with pytest.raises(DomainError) as failure:
        meeting.numeric_uid(value)
    assert failure.value.code == 'BUILDING_MEETING_UID_UNREPRESENTABLE'


def test_legacy_hex_uid_keeps_login_and_base_progress_but_is_not_silently_renumbered(tmp_path, monkeypatch):
    legacy = 'a' * 24
    with monkeypatch.context() as patch:
        patch.setattr(accounts, '_new_uid', lambda session: legacy)
        runtime = make_runtime(tmp_path)
    try:
        before = runtime.sync(runtime._test_token)['user']
        assert before['status']['uid'] == legacy
        rules, identity = meeting.source(runtime.data)
        at = command(runtime, lambda ctx: ctx.now)
        item = Clue(rules, identity, 'explicit-legacy-qa', 'AUTH_A2', 'DAILY', 'original-legacy-source',
            123, '0000', 'Original legacy QA', (), at)
        frozen = rows(runtime)
        with pytest.raises(DomainError) as failure:
            offer(runtime, item)
        assert failure.value.code == 'BUILDING_MEETING_UID_UNREPRESENTABLE' and rows(runtime) == frozen
        assert runtime.sync(runtime._test_token)['user'] == before
    finally:
        runtime.database.close()


def test_self_source_requires_the_owners_uid_and_actual_producer_snapshot(room):
    bad = [clue(room.runtime, uid=123), clue(room.runtime, chars=(ClueCharacter('not-owned', 1, 0),))]
    frozen = rows(room.runtime)
    for item in bad:
        with pytest.raises(DomainError):
            offer(room.runtime, item)
        assert rows(room.runtime) == frozen


def test_full_own_stock_keeps_daily_source_and_received_gifts_use_their_own_pool(room):
    source = room.runtime.building_meeting_rules
    for index in range(source.inventory_limit):
        offer(room.runtime, clue(room.runtime, 'search-' + str(index), origin='SEARCH'))
        command(room.runtime, lambda ctx: meeting.claim_self(ctx, 'search'))
    offer(room.runtime, clue(room.runtime, 'pending-daily'), clue(room.runtime, 'gift', origin='GIFT'))
    full(room)
    frozen = rows(room.runtime)
    assert post(room, '/building/getDailyClue').status_code == 409 and rows(room.runtime) == frozen
    assert node(full(room))['dailyReward']['id'] == 'pending-daily'
    assert post(room, '/building/receiveClueToStock', {'clues': ['gift']}).status_code == 200
    saved = node(full(room))
    assert len(saved['ownStock']) == source.inventory_limit and len(saved['receiveStock']) == 1


def test_cold_start_and_a_new_local_sql_copy_preserve_sources_claims_and_full_user(room, tmp_path):
    offer(room.runtime, clue(room.runtime), clue(room.runtime, 'search-pending', origin='SEARCH'),
        clue(room.runtime, 'gift', origin='GIFT'))
    assert post(room, '/building/getDailyClue', key='persist-daily').status_code == 200
    assert post(room, '/building/receiveClueToStock', {'clues': ['gift']}, key='persist-gift').status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    original, accepted = room.runtime, room.runtime._natural_reference
    original.database.close()
    cold = Runtime(original.settings, accepted_snapshot=accepted)
    try:
        assert cold.sync(room.token)['user'] == expected and rows(cold) == frozen
        target = tmp_path / 'new-local-sql'
        target.mkdir()
        shutil.copytree(cold.data.directory, target / 'cache' / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        copied = AcceptedDataSnapshot(target / 'cache' / cold.settings.gamedata_hash,
            accepted.reference, expected_hash=cold.settings.gamedata_hash)
        local = Runtime(cold.settings.model_copy(update={'data_dir': target}), accepted_snapshot=copied)
        try:
            assert local.sync(room.token)['user'] == expected and rows(local) == frozen
        finally:
            local.database.close()
    finally:
        cold.database.close()


def legacy_schema(runtime):
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        db.execute('DROP TABLE building_clue_claims')
        db.execute('DROP TABLE building_clue_grants')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_HIRE_REVISION,))
    return rows(runtime)


def test_0077_migration_adds_only_empty_clue_tables_and_keeps_every_old_row(room):
    before = legacy_schema(room.runtime)
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(before) == {'building_clue_grants', 'building_clue_claims'}
        assert after['building_clue_grants'] == after['building_clue_claims'] == []
        assert after['alembic_version'] == [(REVISION,)]
        assert all(after[key] == value for key, value in before.items() if key != 'alembic_version')
    finally:
        cold.database.close()


def test_new_table_failure_rolls_back_the_entire_migration(room, monkeypatch):
    before = legacy_schema(room.runtime)

    def fail(*args, **kwargs):
        raise RuntimeError('Original meeting migration rollback QA')
    monkeypatch.setattr(m.BuildingClueClaim.__table__, 'create', fail)
    with pytest.raises(RuntimeError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


@pytest.mark.parametrize('damage', ['definition', 'source', 'sequence', 'room', 'grant-event',
    'claim-pool', 'claim-event', 'orphan-event', 'version', 'missing-table'])
def test_bad_saved_sources_are_refused_before_migration_or_other_writes(room, damage):
    offer(room.runtime, clue(room.runtime), clue(room.runtime, 'gift', origin='GIFT'))
    assert post(room, '/building/receiveClueToStock', {'clues': ['gift']}).status_code == 200
    room.runtime.database.close()
    with sqlite3.connect(room.runtime.database.path) as db:
        if damage == 'definition':
            value = json.loads(db.execute("SELECT definition FROM building_clue_grants WHERE clue_id='daily-a'").fetchone()[0])
            value['uid'] = True
            db.execute("UPDATE building_clue_grants SET definition=? WHERE clue_id='daily-a'", (json.dumps(value),))
        elif damage == 'source':
            db.execute("UPDATE building_clue_grants SET source_identity='another-source'")
        elif damage == 'sequence':
            db.execute("UPDATE building_clue_grants SET sequence=5 WHERE clue_id='daily-a'")
        elif damage == 'room':
            db.execute("UPDATE building_clue_grants SET room_version_id='unowned-room'")
        elif damage == 'grant-event':
            db.execute("DELETE FROM domain_events WHERE event_type=?", (meeting.GRANTED,))
        elif damage == 'claim-pool':
            db.execute("UPDATE building_clue_claims SET pool='OWN'")
        elif damage == 'claim-event':
            db.execute("UPDATE domain_events SET payload='{}' WHERE event_type=?", (meeting.CLAIMED,))
        elif damage == 'orphan-event':
            db.execute('INSERT INTO domain_events VALUES (?,?,?,?,?)',
                ('00000000-0000-4000-8000-000000000001', 1, meeting.CLAIMED, '{}', 1))
        elif damage == 'version':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_HIRE_REVISION,))
        else:
            db.execute('DROP TABLE building_clue_claims')
    before = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


def test_a_saved_source_cannot_be_loaded_without_its_matching_catalog(room):
    offer(room.runtime, clue(room.runtime))
    before = rows(room.runtime)
    with pytest.raises(ValueError):
        meeting.preflight(SimpleNamespace(building_meeting_rules=None), room.runtime.database.path)
    assert rows(room.runtime) == before
