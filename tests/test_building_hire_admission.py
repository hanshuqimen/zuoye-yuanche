"""Reject malformed office graphs before any cold-start migration or write."""
import copy
import sqlite3
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hire_save_fixture import make_runtime
from natural_building_fixture import command
from test_building_hire_save import clock, full, post
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_hire as hiring
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_POWER_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def saved(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
        assert post(office, '/gacha/syncNormalGacha', {}, 'init').status_code == 200
        clock(office, 30)
        full(office)
        for key in ('one', 'two'):
            assert post(office, '/gacha/refreshTags', {'slotId': 0}, key).status_code == 200
        full(office)
        yield office
    runtime.database.close()


@pytest.mark.parametrize('damage', ['old-stamp', 'missing-event', 'orphan-event', 'seed-bool', 'duplicate-tags',
    'wrong-account', 'wrong-rule', 'initial-count', 'cursor-phase', 'duplicate-reference'])
def test_bad_office_graph_is_rejected_before_any_cold_write(saved, damage):
    runtime = saved.runtime
    with runtime.database.transaction() as session:
        events = sorted(session.query(m.DomainEvent).filter_by(account_id=1, event_type=hiring.EVENT).all(), key=lambda row: row.id)
        first = events[0]
        if damage == 'old-stamp':
            session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (BUILDING_POWER_REVISION,))
        elif damage == 'missing-event':
            session.delete(first)
        elif damage == 'orphan-event':
            session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=1, event_type=hiring.EVENT,
                payload=copy.deepcopy(first.payload), occurred_at=first.occurred_at))
        elif damage == 'wrong-account':
            other = accounts.create_account(session, runtime.data, 'Other office QA')
            first.account_id = other.id
        elif damage in {'seed-bool', 'duplicate-tags', 'wrong-rule'}:
            value = copy.deepcopy(first.payload)
            if damage == 'seed-bool':
                value['seed'] = True
            elif damage == 'duplicate-tags':
                value['tags'] = [1, 1, 2, 3, 4]
            else:
                value['catalog_hash'] = 'unmatched-office-rule'
            first.payload = value
        elif damage == 'initial-count':
            row = next(row for row in session.query(m.BuildingMoraleVersion).filter_by(account_id=1)
                       if row.definition['command'].get('power', {}).get('op') == 'ADOPT_OFFICE')
            value = copy.deepcopy(row.definition)
            value['production']['hire_context']['rooms']['function_b']['pool']['count'] = 1
            row.definition, row.definition_hash = value, fingerprint(value)
        elif damage == 'cursor-phase':
            row = session.get(m.BuildingMoraleCursor, 1)
            value = copy.deepcopy(row.production)
            value['hire_context']['rooms']['function_b']['pool']['progress']['denominator'] = 2
            row.production = value
        else:
            sources = sorted([row for row in session.query(m.BuildingMoraleVersion).filter_by(account_id=1)
                if row.definition['command'].get('hire', {}).get('op') == 'REFRESH'], key=lambda row: row.sequence)
            value = copy.deepcopy(sources[1].definition)
            value['command']['hire']['event_id'] = sources[0].definition['command']['hire']['event_id']
            sources[1].definition, sources[1].definition_hash = value, fingerprint(value)
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def test_new_orphan_refresh_event_is_rejected_even_after_same_transaction_validation(saved):
    runtime = saved.runtime
    with runtime.database.transaction() as session:
        from terralocal.server.domain.context import Context

        ctx = Context(session, runtime.data, 1)
        morale.history(ctx)
        session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=1, event_type=hiring.EVENT,
                                 payload={'value': 1}, occurred_at=ctx.now))
        session.flush()
        with pytest.raises(DomainError) as error:
            morale.history(ctx)
        assert getattr(error.value, 'code', None) == 'BUILDING_HIRE_STATE_INVALID'
        session.rollback()


def test_0076_upgrade_changes_only_stamp_and_never_adopts_office_or_refills_balance(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        command(runtime, lambda ctx: power.adopt(ctx, reason='Existing v5 charging source'))
        with sqlite3.connect(runtime.database.path) as db:
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_POWER_REVISION,))
        frozen = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            after = rows(cold)
            assert after.pop('alembic_version') == [(REVISION,)]
            assert after == {key: value for key, value in frozen.items() if key != 'alembic_version'}
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_hire_admission_accepts_an_old_cursor_without_the_later_production_column(tmp_path):
    path = tmp_path / 'old-cursor.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE alembic_version(version_num TEXT)')
        db.execute('INSERT INTO alembic_version VALUES (?)', ('0071_building_morale_cursor',))
        db.execute('CREATE TABLE building_morale_cursors(account_id INTEGER)')
    hiring.preflight(None, path)
