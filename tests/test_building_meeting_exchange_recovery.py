"""Exchange cold recovery, additive migration and rejection before startup writes."""
import copy
import json
import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import make_runtime
from test_building_meeting_board import owned, put
from test_building_meeting_exchange import at, complete, reward, start
from test_building_meeting_save import full, history, node, post
from test_social_shop import rows

from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_MEETING_BOARD_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


@pytest.mark.parametrize('phase', ['active', 'due', 'paid'])
def test_exchange_and_next_board_survive_cold_and_a_new_local_sql_copy(room, tmp_path, phase):
    complete(room, gifts=True)
    assert start(room).status_code == 200
    extra = owned(room, 'next-unconsumed-clue')
    assert put(room, extra.id, 'next-board-clue').status_code == 200
    if phase != 'active':
        at(room, history(room).exchange.records[0].ends_at)
    if phase == 'paid':
        assert reward(room).status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    assert node(expected)['board'] == {'AUTH_A': extra.id}
    assert len(node(expected)['ownStock']) == 1 and node(expected)['receiveStock'] == []
    runtime, accepted = room.runtime, room.runtime._natural_reference
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=accepted)
    try:
        assert cold.sync(room.token)['user'] == expected and rows(cold) == frozen
        target = tmp_path / ('new-exchange-sql-' + phase)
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


def legacy(runtime):
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        # A real 0079 save cannot contain the later receive-credit baseline or
        # reward receipts created by the current fixture's received-clue claim.
        assert db.execute('SELECT count(*) FROM building_clue_transfers').fetchone()[0] == 0
        db.execute('DELETE FROM domain_events WHERE id IN (SELECT event_id FROM building_clue_receive_rewards '
            'UNION SELECT event_id FROM building_clue_receive_baselines)')
        db.execute('DELETE FROM building_clue_receive_rewards')
        db.execute('DELETE FROM building_clue_receive_baselines')
        db.execute('DROP TABLE building_meeting_exchange_claims')
        db.execute('DROP TABLE building_meeting_exchanges')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_BOARD_REVISION,))
    return rows(runtime)


def test_0079_migration_keeps_all_old_rows_and_adds_two_empty_exchange_tables(room):
    complete(room, gifts=True)
    before = legacy(room.runtime)
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        after = rows(cold)
        new = {'building_meeting_exchanges', 'building_meeting_exchange_claims'}
        assert set(after) - set(before) == new and all(after[key] == [] for key in new)
        assert after['alembic_version'] == [(REVISION,)]
        assert all(after[key] == value for key, value in before.items() if key != 'alembic_version')
    finally:
        cold.database.close()


def test_second_exchange_table_creation_failure_rolls_back_both_tables_and_the_stamp(room, monkeypatch):
    complete(room)
    before = legacy(room.runtime)

    def fail(*args, **kwargs):
        raise RuntimeError('Original exchange migration rollback QA')
    monkeypatch.setattr(m.BuildingMeetingExchangeClaim.__table__, 'create', fail)
    with pytest.raises(RuntimeError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


def revise_event(db, event_type, changes, *, occurred_at=None):
    value = json.loads(db.execute('SELECT payload FROM domain_events WHERE event_type=?', (event_type,)).fetchone()[0])
    value.update(changes)
    db.execute('UPDATE domain_events SET payload=? WHERE event_type=?', (json.dumps(value), event_type))
    if occurred_at is not None:
        db.execute('UPDATE domain_events SET occurred_at=? WHERE event_type=?', (occurred_at, event_type))


@pytest.mark.parametrize('damage', ['mapping', 'claim-cut', 'board-cut', 'deadline', 'owner', 'room', 'source',
    'sequence', 'event-value', 'missing-event', 'orphan-event', 'reward-amount', 'reward-early', 'reward-owner',
    'orphan-reward', 'version', 'missing-exchange-table', 'missing-reward-table'])
def test_bad_exchange_history_is_rejected_before_startup_migration_or_any_other_write(room, damage):
    complete(room)
    assert start(room).status_code == 200
    record = history(room).exchange.records[0]
    at(room, record.ends_at)
    assert reward(room).status_code == 200
    room.runtime.database.close()
    with sqlite3.connect(room.runtime.database.path) as db:
        if damage == 'mapping':
            value = {kind: ident for kind, ident in zip(record.clues, reversed(list(record.clues.values())), strict=True)}
            db.execute('UPDATE building_meeting_exchanges SET clues=?', (json.dumps(value),))
            revise_event(db, exchange.STARTED, {'clues': value})
        elif damage in {'claim-cut', 'board-cut'}:
            column = damage.replace('-', '_')
            db.execute('UPDATE building_meeting_exchanges SET ' + column + '=1')
            revise_event(db, exchange.STARTED, {column: 1})
        elif damage == 'deadline':
            value = record.ends_at + 1
            db.execute('UPDATE building_meeting_exchanges SET ends_at=?', (value,))
            revise_event(db, exchange.STARTED, {'ends_at': value})
        elif damage == 'owner':
            db.execute("UPDATE building_meeting_exchanges SET owner_uid='10000000'")
            revise_event(db, exchange.STARTED, {'owner_uid': '10000000'})
        elif damage == 'room':
            db.execute("UPDATE building_meeting_exchanges SET room_version_id='unowned-room'")
            revise_event(db, exchange.STARTED, {'room_version_id': 'unowned-room'})
        elif damage == 'source':
            db.execute("UPDATE building_meeting_exchanges SET source_identity='unmatched-source'")
            revise_event(db, exchange.STARTED, {'source_identity': 'unmatched-source'})
        elif damage == 'sequence':
            db.execute('UPDATE building_meeting_exchanges SET sequence=2')
            revise_event(db, exchange.STARTED, {'sequence': 2})
        elif damage == 'event-value':
            revise_event(db, exchange.STARTED, {'value': True})
        elif damage == 'missing-event':
            db.execute('DELETE FROM domain_events WHERE event_type=?', (exchange.REWARDED,))
        elif damage == 'orphan-event':
            db.execute('INSERT INTO domain_events VALUES (?,?,?,?,?)',
                ('00000000-0000-4000-8000-000000000001', 1, exchange.REWARDED, '{}', record.ends_at))
        elif damage == 'reward-amount':
            db.execute('UPDATE building_meeting_exchange_claims SET amount=400')
            revise_event(db, exchange.REWARDED, {'amount': 400})
        elif damage == 'reward-early':
            db.execute('UPDATE building_meeting_exchange_claims SET claimed_at=?', (record.started_at,))
            revise_event(db, exchange.REWARDED, {'claimed_at': record.started_at}, occurred_at=record.started_at)
        elif damage == 'reward-owner':
            db.execute('UPDATE building_meeting_exchange_claims SET account_id=999999')
        elif damage == 'orphan-reward':
            db.execute('DELETE FROM building_meeting_exchanges')
        elif damage == 'version':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_BOARD_REVISION,))
        else:
            db.execute('DROP TABLE ' + ('building_meeting_exchanges' if damage == 'missing-exchange-table'
                else 'building_meeting_exchange_claims'))
    before = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


def test_changed_exchange_event_is_not_hidden_by_a_prior_history_read(room):
    complete(room)
    assert start(room).status_code == 200
    before = rows(room.runtime)
    with room.runtime.database.transaction() as session:
        ctx = Context(session, room.runtime.data, 1)
        state = meeting.history(ctx)
        event = session.get(m.DomainEvent, state.exchange.records[0].event_id)
        payload = copy.deepcopy(event.payload)
        payload['credit_amount'] += 1
        event.payload = payload
        with pytest.raises(DomainError):
            meeting.history(ctx)
        session.rollback()
    assert rows(room.runtime) == before


def test_rewound_clock_cannot_claim_or_change_the_next_board(room):
    complete(room)
    assert start(room).status_code == 200
    extra = owned(room, 'next-round-a')
    at(room, history(room).exchange.records[0].ends_at)
    assert reward(room).status_code == 200
    at(room, history(room).at - 1)
    full(room)
    frozen = rows(room.runtime)
    assert put(room, extra.id, 'rewound-put').status_code == 409
    assert post(room, '/building/takeClueFromBoard', {'type': 'AUTH_A'}).status_code == 409
    assert reward(room, 'rewound-reward').status_code == 409 and rows(room.runtime) == frozen
