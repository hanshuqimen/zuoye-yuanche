"""Visit save migration, archive identity, cold recovery and startup refusal."""
import copy
import json
import shutil
import sqlite3

import pytest
from test_building_meeting_exchange import complete, start
from test_building_meeting_save import full
from test_building_visits import count, visit, visitor_rows
from test_building_visits import house as visits_house
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_visits as visits
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_MEETING_EXCHANGE_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

house = visits_house


def active(house):
    complete(house.host)
    assert start(house.host).status_code == 200 and visit(house).status_code == 200


def erase_account(runtime, account_id):
    # A complete save has RESTRICT references. Remove only this QA account's
    # owned rows in dependency order, retaining cross-account visit history.
    # Foreign keys stay enabled; SET NULL is exercised by the final account delete.
    with runtime.database.transaction() as session:
        for table in reversed(m.Base.metadata.sorted_tables):
            if table.name != 'building_visits' and 'account_id' in table.c:
                session.execute(table.delete().where(table.c.account_id == account_id))
        session.delete(session.get(m.Account, account_id))


def test_real_visit_and_both_users_survive_cold_and_a_new_local_sql_copy(house, tmp_path):
    active(house)
    expected = {key: full(getattr(house, key)) for key in ('host', 'guest')}
    frozen = rows(house.runtime)
    runtime, accepted = house.runtime, house.runtime._natural_reference
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=accepted)
    try:
        for key, user in expected.items():
            assert cold.sync(getattr(house, key).token)['user'] == user
        assert rows(cold) == frozen
        target = tmp_path / 'new-visit-sql'
        target.mkdir()
        shutil.copytree(cold.data.directory, target / 'cache' / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        copied = AcceptedDataSnapshot(target / 'cache' / cold.settings.gamedata_hash,
            accepted.reference, expected_hash=cold.settings.gamedata_hash)
        local = Runtime(cold.settings.model_copy(update={'data_dir': target}), accepted_snapshot=copied)
        try:
            for key, user in expected.items():
                assert local.sync(getattr(house, key).token)['user'] == user
            assert rows(local) == frozen
        finally:
            local.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize('removed', ['host', 'guest'])
def test_deleted_accounts_do_not_erase_the_visit_or_reopen_participation_credit(house, removed):
    active(house)
    before = copy.deepcopy(visitor_rows(house))
    erase_account(house.runtime, 1 if removed == 'host' else house.guest_id)
    with house.runtime.database.transaction(write=False) as session:
        row = session.query(m.BuildingVisit).one()
        assert row.definition == before[0]
        assert getattr(row, 'host_account_id' if removed == 'host' else 'account_id') is None
        peer_id = house.guest_id if removed == 'host' else 1
        assert len(visits.history(Context(session, house.runtime.data, peer_id), incoming=True)) == 1
    if removed == 'host':
        assert visit(house, 'deleted-host').status_code == 404
    else:
        assert count(house) == 1
    peer = house.guest if removed == 'host' else house.host
    expected, frozen = full(peer), rows(house.runtime)
    house.runtime.database.close()
    cold = Runtime(house.runtime.settings, accepted_snapshot=house.runtime._natural_reference)
    try:
        assert cold.sync(peer.token)['user'] == expected and rows(cold) == frozen
    finally:
        cold.database.close()


def test_uid_allocator_reserves_archived_visitors_instead_of_reusing_their_identity(house, monkeypatch):
    active(house)
    old = house.guest_uid
    erase_account(house.runtime, house.guest_id)
    new = next(str(value) for value in range(10_000_010, 10_000_100) if str(value) not in {old, house.host_uid})
    candidates = iter([int(old) - 10_000_000, int(new) - 10_000_000])
    monkeypatch.setattr(accounts.secrets, 'randbelow', lambda stop: next(candidates))
    frozen = rows(house.runtime)
    with house.runtime.database.transaction(write=False) as session:
        assert accounts._new_uid(session) == new
    assert rows(house.runtime) == frozen


def legacy(runtime):
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        db.execute('DROP TABLE building_visits')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_EXCHANGE_REVISION,))
    return rows(runtime)


def test_0080_additive_migration_preserves_every_old_row_and_creates_an_empty_visit_ledger(house):
    before = legacy(house.runtime)
    cold = Runtime(house.runtime.settings, accepted_snapshot=house.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(before) == {'building_visits'} and after['building_visits'] == []
        assert after['alembic_version'] == [(REVISION,)]
        assert all(after[key] == value for key, value in before.items() if key != 'alembic_version')
    finally:
        cold.database.close()


def test_visit_table_creation_failure_keeps_the_old_stamp_and_every_table_unchanged(house, monkeypatch):
    before = legacy(house.runtime)

    def fail(*args, **kwargs):
        raise RuntimeError('Original visit migration rollback QA')
    monkeypatch.setattr(m.BuildingVisit.__table__, 'create', fail)
    with pytest.raises(RuntimeError):
        Runtime(house.runtime.settings, accepted_snapshot=house.runtime._natural_reference)
    assert rows(house.runtime) == before


@pytest.mark.parametrize('damage', ['amount', 'reward-key', 'sequence', 'timestamp', 'exchange-copy',
    'identity', 'guest-link', 'host-link', 'visitor-uid', 'event', 'orphan-event', 'version', 'missing-table'])
def test_bad_visit_history_is_refused_before_migration_or_any_startup_write(house, damage):
    active(house)
    runtime = house.runtime
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        definition, event_id = db.execute('SELECT definition,event_id FROM building_visits').fetchone()
        definition = json.loads(definition)
        if damage == 'amount':
            definition['amount'] += 1
            db.execute('UPDATE building_visits SET amount=?', (definition['amount'],))
        elif damage == 'reward-key':
            definition['rewarded_exchange_id'] = None
            db.execute('UPDATE building_visits SET rewarded_exchange_id=NULL')
        elif damage == 'sequence':
            definition['sequence'] = 2
            db.execute('UPDATE building_visits SET sequence=2')
        elif damage == 'timestamp':
            definition['visited_at'] -= 1
            db.execute('UPDATE building_visits SET visited_at=?', (definition['visited_at'],))
            db.execute('UPDATE domain_events SET occurred_at=? WHERE id=?', (definition['visited_at'], event_id))
        elif damage == 'exchange-copy':
            values = definition['source']['exchange']['clues']
            for key in values:
                values[key] = 'different-valid-looking-' + key
        elif damage == 'identity':
            definition['source']['source_identity'] = 'different-source'
        elif damage == 'guest-link':
            db.execute('UPDATE building_visits SET account_id=NULL')
        elif damage == 'host-link':
            db.execute('UPDATE building_visits SET host_account_id=NULL')
        elif damage == 'visitor-uid':
            db.execute("UPDATE building_visits SET visitor_uid='different-visitor'")
        elif damage == 'event':
            db.execute('DELETE FROM domain_events WHERE id=?', (event_id,))
        elif damage == 'orphan-event':
            db.execute('INSERT INTO domain_events VALUES (?,?,?,?,?)',
                ('00000000-0000-4000-8000-000000000001', house.guest_id, visits.EVENT, '{}', definition['visited_at']))
        elif damage == 'version':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_EXCHANGE_REVISION,))
        else:
            db.execute('DROP TABLE building_visits')
        if damage not in {'event', 'missing-table'}:
            db.execute('UPDATE building_visits SET definition=?', (json.dumps(definition),))
            db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(visits.payload(definition)), event_id))
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == before


def test_history_rechecks_a_changed_event_in_the_same_context(house):
    active(house)
    frozen = rows(house.runtime)
    with house.runtime.database.transaction() as session:
        ctx = Context(session, house.runtime.data, house.guest_id)
        visits.history(ctx)
        row = session.query(m.BuildingVisit).one()
        event = session.get(m.DomainEvent, row.event_id)
        event.payload = {**copy.deepcopy(event.payload), 'value': True}
        with pytest.raises(DomainError):
            visits.history(ctx)
        session.rollback()
    assert rows(house.runtime) == frozen
