"""Board migration, cold recovery and refusal of inconsistent permanent history."""
import copy
import json
import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import make_runtime
from test_building_meeting_board import owned, put, take
from test_building_meeting_save import full, history, node
from test_social_shop import rows

from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_MEETING_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def test_two_types_and_two_stock_origins_survive_cold_and_a_new_local_sql_copy(room, tmp_path):
    first = owned(room)
    second = owned(room, 'gift-b', origin='GIFT', record='AUTH_B1')
    assert put(room, first.id).status_code == 200 and put(room, second.id, 'put-b').status_code == 200
    assert take(room).status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    assert node(expected)['board'] == {'AUTH_B': second.id}
    runtime, accepted = room.runtime, room.runtime._natural_reference
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=accepted)
    try:
        assert cold.sync(room.token)['user'] == expected and rows(cold) == frozen
        target = tmp_path / 'new-board-sql'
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
        db.execute('DROP TABLE building_clue_board_changes')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_REVISION,))
    return rows(runtime)


def test_0078_additive_migration_preserves_all_existing_sources_and_claims(room):
    owned(room)
    before = legacy(room.runtime)
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(before) == {'building_clue_board_changes'}
        assert after['building_clue_board_changes'] == [] and after['alembic_version'] == [(REVISION,)]
        assert all(after[key] == value for key, value in before.items() if key != 'alembic_version')
    finally:
        cold.database.close()


def test_board_table_creation_failure_does_not_advance_version_or_modify_old_rows(room, monkeypatch):
    owned(room)
    before = legacy(room.runtime)

    def fail(*args, **kwargs):
        raise RuntimeError('Original board migration rollback QA')
    monkeypatch.setattr(m.BuildingClueBoardChange.__table__, 'create', fail)
    with pytest.raises(RuntimeError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


@pytest.mark.parametrize('damage', ['type', 'unclaimed', 'sequence', 'room', 'event-value', 'event-time',
    'invalid-transition', 'missing-event', 'orphan-event', 'version', 'missing-table'])
def test_bad_board_history_is_rejected_before_migration_or_any_other_write(room, damage):
    item = owned(room)
    assert put(room, item.id).status_code == 200
    room.runtime.database.close()
    with sqlite3.connect(room.runtime.database.path) as db:
        if damage == 'type':
            db.execute("UPDATE building_clue_board_changes SET clue_type='AUTH_B'")
        elif damage == 'unclaimed':
            db.execute("UPDATE building_clue_board_changes SET clue_id='not-claimed'")
        elif damage == 'sequence':
            db.execute('UPDATE building_clue_board_changes SET sequence=2')
        elif damage == 'room':
            db.execute("UPDATE building_clue_board_changes SET room_version_id='unowned-room'")
        elif damage == 'event-value':
            value = json.loads(db.execute('SELECT payload FROM domain_events WHERE event_type=?', (board.EVENT,)).fetchone()[0])
            value['value'] = True
            db.execute('UPDATE domain_events SET payload=? WHERE event_type=?', (json.dumps(value), board.EVENT))
        elif damage == 'event-time':
            db.execute('UPDATE building_clue_board_changes SET changed_at=?', (item.created_at - 1,))
            db.execute('UPDATE domain_events SET occurred_at=? WHERE event_type=?', (item.created_at - 1, board.EVENT))
        elif damage == 'invalid-transition':
            value = json.loads(db.execute('SELECT payload FROM domain_events WHERE event_type=?', (board.EVENT,)).fetchone()[0])
            value['action'] = 'TAKE'
            db.execute("UPDATE building_clue_board_changes SET action='TAKE'")
            db.execute('UPDATE domain_events SET payload=? WHERE event_type=?', (json.dumps(value), board.EVENT))
        elif damage == 'missing-event':
            db.execute('DELETE FROM domain_events WHERE event_type=?', (board.EVENT,))
        elif damage == 'orphan-event':
            db.execute('INSERT INTO domain_events VALUES (?,?,?,?,?)',
                ('00000000-0000-4000-8000-000000000001', 1, board.EVENT, '{}', item.created_at))
        elif damage == 'version':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_REVISION,))
        else:
            db.execute('DROP TABLE building_clue_board_changes')
    before = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == before


def test_an_event_changed_after_validation_is_not_hidden_by_an_old_context(room):
    item = owned(room)
    assert put(room, item.id).status_code == 200
    frozen = rows(room.runtime)
    with room.runtime.database.transaction() as session:
        ctx = Context(session, room.runtime.data, 1)
        current = meeting.history(ctx)
        event = session.get(m.DomainEvent, current.board.changes[0].event_id)
        value = copy.deepcopy(event.payload)
        value['clue_type'] = 'AUTH_B'
        event.payload = value
        with pytest.raises(DomainError):
            meeting.history(ctx)
        session.rollback()
    assert rows(room.runtime) == frozen and len(history(room).board.changes) == 1
