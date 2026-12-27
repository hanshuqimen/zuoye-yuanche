"""Source-bound recycling survives restart; invalid histories fail before writes."""
import sqlite3
import uuid

import pytest
from natural_building_fixture import command
from test_building_clue_gifts import send_clue, setup, state
from test_building_clue_recycle import reclaim
from test_friend_clue_projection import own, rooms
from test_friend_relations import full, post
from test_friend_relations import world as friend_world
from test_social_shop import rows

from terralocal.server.domain import building_clue_recycle as recycle
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_MEETING_COLLECTION_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

world = friend_world


def retired(world):
    rooms(world, world.host)
    item = own(world, world.host, 'persisted-retirement')
    assert reclaim(world.host, item.id, 'persist').status_code == 200
    return item


def test_full_user_all_tables_and_cached_response_survive_cold_runtime(world):
    item = retired(world)
    response = reclaim(world.host, item.id, 'persist').json()
    expected, frozen = full(world.host), rows(world.runtime)
    runtime = world.runtime
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(world.host.token)['user'] == expected and rows(cold) == frozen
        saved = command(cold, meeting.history)
        assert saved.recycled_ids == {item.id} and saved.stock.own == ()
        from fastapi.testclient import TestClient

        from terralocal.server.main import create_game_app

        with TestClient(create_game_app(cold)) as client:
            result = client.post('/building/deleteOwnClue', json={'clueId': item.id},
                headers={'secret': world.host.token, 'idempotency-key': 'persist'})
            assert result.json() == response and rows(cold) == frozen
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['amount', 'catalog', 'owner', 'claim-cut', 'board-cut', 'exchange-cut',
    'timestamp', 'event-payload', 'orphan-event', 'orphan-row', 'missing-table', 'wrong-stamp'])
def test_corrupt_recycle_sources_are_refused_before_startup_changes_any_table(world, damage):
    retired(world)
    runtime, saved = world.runtime, state(world.host)
    with runtime.database.transaction() as session:
        row = session.query(m.BuildingClueRecycle).one()
        event = session.get(m.DomainEvent, row.event_id)
        if damage in {'amount', 'catalog', 'owner', 'claim-cut', 'board-cut', 'exchange-cut', 'timestamp'}:
            field, value = {'amount': ('amount', row.amount + 1), 'catalog': ('catalog_hash', 'wrong'),
                'owner': ('owner_uid', world.guest.uid), 'claim-cut': ('claim_cut', row.claim_cut + 1),
                'board-cut': ('board_cut', row.board_cut + 1), 'exchange-cut': ('exchange_cut', row.exchange_cut + 1),
                'timestamp': ('recycled_at', row.recycled_at - 1)}[damage]
            setattr(row, field, value)
            event.payload = recycle.payload(saved, row)
            event.occurred_at = row.recycled_at
        elif damage == 'event-payload':
            event.payload = {'value': 1}
        elif damage == 'orphan-event':
            session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=world.host.id,
                event_type=recycle.EVENT, occurred_at=row.recycled_at, payload=event.payload))
        elif damage == 'orphan-row':
            session.delete(row)
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        if damage == 'missing-table':
            db.execute('DROP TABLE building_clue_recycles')
        elif damage == 'wrong-stamp':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_COLLECTION_REVISION,))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def old_save(world):
    world.runtime.database.close()
    with sqlite3.connect(world.runtime.database.path) as db:
        db.execute('DROP TABLE building_clue_recycles')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MEETING_COLLECTION_REVISION,))
    return rows(world.runtime)


def test_0084_upgrade_adds_one_empty_table_preserving_all_old_rows_and_clues(world):
    rooms(world, world.host)
    item = own(world, world.host, 'old-own')
    frozen = old_save(world)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(frozen) == {'building_clue_recycles'}
        assert after['building_clue_recycles'] == [] and after['alembic_version'] == [(REVISION,)]
        assert all(after[name] == value for name, value in frozen.items() if name != 'alembic_version')
        assert command(cold, meeting.history).stock.own[0].id == item.id
    finally:
        cold.database.close()


def test_failed_0084_recycle_ddl_rolls_back_all_rows_and_version(world, monkeypatch):
    frozen = old_save(world)
    def fail(*args, **kwargs):
        raise RuntimeError('Injected own clue recycling DDL failure')
    monkeypatch.setattr(m.BuildingClueRecycle.__table__, 'create', fail)
    with pytest.raises(RuntimeError, match='Injected own clue recycling DDL failure'):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert rows(world.runtime) == frozen


def test_live_command_refuses_a_downgraded_stamp_without_adding_incompatible_facts(world):
    rooms(world, world.host)
    item = own(world, world.host, 'not-migrated')
    with world.runtime.database.transaction() as session:
        session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?',
            (BUILDING_MEETING_COLLECTION_REVISION,))
    frozen = rows(world.runtime)
    assert reclaim(world.host, item.id, 'wrong-live-stamp').status_code == 503
    assert rows(world.runtime) == frozen


@pytest.mark.parametrize('retirement', ['gift', 'exchange'])
def test_rebound_event_cannot_make_one_source_both_recycled_and_otherwise_consumed(world, retirement):
    setup(world)
    first = own(world, world.host, 'other-consumption', 'AUTH_A1')
    if retirement == 'gift':
        assert send_clue(world.host, world.guest, first.id, 'send').status_code == 200
    else:
        other = own(world, world.host, 'other-type', 'AUTH_B1')
        for item in (first, other):
            assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'put-' + item.id).status_code == 200
        assert post(world.host, '/building/startInfoShare', key='start').status_code == 200
    extra = own(world, world.host, 'real-recycle')
    assert reclaim(world.host, extra.id, 'recycle-extra').status_code == 200
    saved = state(world.host)
    with world.runtime.database.transaction() as session:
        row = session.query(m.BuildingClueRecycle).one()
        row.clue_id = first.id
        session.get(m.DomainEvent, row.event_id).payload = recycle.payload(saved, row)
    world.runtime.database.close()
    frozen = rows(world.runtime)
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert rows(world.runtime) == frozen
