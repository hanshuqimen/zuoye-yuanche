"""Stored collection trajectories stop exactly and replay against their source."""
import copy
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_collection_fixture import extras, make_runtime
from natural_building_fixture import command
from test_building_hire_save import clock, full
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_meeting_collection as collection
from terralocal.server.domain import building_meeting_math as math
from terralocal.server.domain import building_meeting_work as work
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import CLUE_GIFT_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

ADOPT = '/api/accounts/1/construction/meeting/collection/adopt'
INSPECT = '/api/accounts/1/construction/meeting/collection'


@pytest.fixture
def saved(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        with TestClient(create_game_app(runtime)) as client:
            yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    finally:
        runtime.database.close()


def pending(runtime):
    point = command(runtime, lambda ctx: collection.current(ctx))
    assert point is not None
    return work.unpack(runtime.data, point.production['meeting_context'])['function_c']['pool']


def declaration():
    return {'reason': 'Explicit audited authored rate source', 'rooms': {
        slot: {'policy': row['policy'], 'room_bonus': {'numerator': 0, 'denominator': 1},
            'worker_bonuses': {ident: {'numerator': 0, 'denominator': 1} for ident in row['worker_bonuses']},
            'allow_tired': row['allow_tired']} for slot, row in extras().items()}}


def test_durable_progress_caps_once_and_stops_ap_without_granting_inventory(saved):
    assert pending(saved.runtime) == math.CollectionPool(F(0))
    before = full(saved)
    clock(saved, 100)
    after = full(saved)
    assert pending(saved.runtime) == math.CollectionPool(F(91), True)
    point = command(saved.runtime, lambda ctx: manufacture._point(ctx))
    assert point[2]['workers']['2']['ap'] == 2000 - F(9100, 1177)
    for field in ('ownStock', 'receiveStock', 'dailyReward', 'board'):
        assert before['building']['rooms']['MEETING']['function_c'][field] == after['building']['rooms']['MEETING']['function_c'][field]
    assert before['inventory'] == after['inventory']
    assert point[2]['rooms']['function_c']['status'] == 'STOPPED'
    assert production.is_meeting(point[1].production)
    clock(saved, 1000)
    full(saved)
    assert pending(saved.runtime) == math.CollectionPool(F(91), True)
    later = command(saved.runtime, lambda ctx: manufacture._point(ctx))
    assert later[2]['workers']['2']['ap'] == point[2]['workers']['2']['ap']


def test_adoption_closes_old_time_without_refilling_ap_or_rewriting_old_sources(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            old = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            clock(old, 5)
            full(old)
            previous = command(runtime, lambda ctx: manufacture._point(ctx))
            versions = command(runtime, lambda ctx: {row.id: copy.deepcopy(row.definition) for row in ctx.rows(m.BuildingMoraleVersion)})
            command(runtime, lambda ctx: collection.adopt(ctx, reason='Adopt at observed endpoint', extras=extras()))
            point = command(runtime, lambda ctx: manufacture._point(ctx))
            assert point[2]['workers'] == previous[2]['workers'] and pending(runtime).progress == 0
            for key in ('power_context', 'hire_context'):
                assert point[1].production[key] == previous[1].production[key]
            current = command(runtime, lambda ctx: {row.id: row.definition for row in ctx.rows(m.BuildingMoraleVersion)})
            assert all(current[ident] == value for ident, value in versions.items())
            frozen = rows(runtime)
            with pytest.raises(DomainError) as error:
                command(runtime, lambda ctx: collection.adopt(ctx, reason='Cannot reset', extras=extras()))
            assert error.value.code == 'BUILDING_MEETING_ALREADY_ADOPTED' and rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_cold_start_preserves_complete_user_pool_ap_and_all_rows(saved):
    clock(saved, 3)
    user = full(saved)
    pool, frozen = pending(saved.runtime), rows(saved.runtime)
    cold = Runtime(saved.runtime.settings, accepted_snapshot=saved.runtime._natural_reference)
    try:
        assert cold.sync(saved.token)['user'] == user
        assert pending(cold) == pool and rows(cold) == frozen
        command(cold, lambda ctx: morale.history(ctx))
    finally:
        cold.database.close()


def test_admin_adoption_is_csrf_protected_audited_and_cannot_reset(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
            csrf = admin.get('/api/session').json()['csrf']
            before = rows(runtime)
            assert admin.post(ADOPT, json=declaration()).status_code == 403 and rows(runtime) == before
            response = admin.post(ADOPT, json=declaration(), headers={'x-csrf-token': csrf})
            assert response.status_code == 200 and response.json()['collection']['adopted'] is True
            frozen = rows(runtime)
            assert admin.post(ADOPT, json=declaration(), headers={'x-csrf-token': csrf}).status_code == 409
            assert rows(runtime) == frozen
            for _ in range(2):
                view = admin.get(INSPECT)
                assert view.status_code == 200 and view.json()['naturalGenerationImplemented'] is False
            assert rows(runtime) == frozen
        with runtime.database.transaction(write=False) as session:
            audit = session.query(m.AuditLog).filter_by(account_id=1, action='adopt-building-meeting-collection').all()
            assert len(audit) == 1
    finally:
        runtime.database.close()


def test_concurrent_adoption_has_one_source_and_never_resets_the_winner(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        def adopt(_):
            try:
                command(runtime, lambda ctx: collection.adopt(ctx, reason='Concurrent explicit adoption', extras=extras()))
                return 'adopted'
            except DomainError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(adopt, range(2)))
        assert sorted(outcomes) == ['BUILDING_MEETING_ALREADY_ADOPTED', 'adopted']
        sources = command(runtime, lambda ctx: [row for row in ctx.rows(m.BuildingMoraleVersion)
            if 'meeting_work' in row.definition['command']])
        assert len(sources) == 1 and pending(runtime) == math.CollectionPool(F(0))
    finally:
        runtime.database.close()


def test_failure_after_append_rolls_back_observation_sources_and_every_other_row(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        command(runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), 'fixed_at',
            ctx.session.get(m.ServerClockState, 1).fixed_at + 5))
        frozen = rows(runtime)
        original = morale._append
        def fail(ctx, last, origin, definition):
            row = original(ctx, last, origin, definition)
            if 'meeting_work' in definition['command']:
                raise DomainError('MEETING_QA_FAILURE', 'Explicit injected failure', 409)
            return row
        with monkeypatch.context() as patch:
            patch.setattr(morale, '_append', fail)
            with pytest.raises(DomainError, match='Explicit injected failure'):
                command(runtime, lambda ctx: collection.adopt(ctx, reason='Failure injection', extras=extras()))
        assert rows(runtime) == frozen
        command(runtime, lambda ctx: collection.adopt(ctx, reason='Retry after complete rollback', extras=extras()))
        assert pending(runtime) == math.CollectionPool(F(0))
    finally:
        runtime.database.close()


@pytest.mark.parametrize('damage', ['missing-room', 'unknown-room', 'missing-worker', 'unknown-worker',
    'float-bonus', 'negative-denominator', 'integer-eligibility', 'empty-policy', 'nul-policy', 'out-of-range'])
def test_invalid_rate_adoption_rejects_without_spending_time_or_changing_any_table(tmp_path, damage):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        declared = extras()
        row = declared['function_c']
        if damage == 'missing-room':
            declared.clear()
        elif damage == 'unknown-room':
            declared['unknown'] = declared.pop('function_c')
        elif damage == 'missing-worker':
            row['worker_bonuses'].clear()
        elif damage == 'unknown-worker':
            row['worker_bonuses']['1'] = F(0)
        elif damage == 'float-bonus':
            row['room_bonus'] = 0.0
        elif damage == 'negative-denominator':
            row['room_bonus'] = {'numerator': 0, 'denominator': -1}
        elif damage == 'integer-eligibility':
            row['allow_tired'] = 0
        elif damage in {'empty-policy', 'nul-policy'}:
            row['policy'] = ' ' if damage == 'empty-policy' else 'source\x00'
        else:
            row['room_bonus'] = 1001
        frozen = rows(runtime)
        with pytest.raises(DomainError):
            command(runtime, lambda ctx: collection.adopt(ctx, reason='Invalid explicit source', extras=declared))
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


@pytest.mark.parametrize('damage', ['old-stamp', 'initial-progress', 'missing-command', 'cursor-progress',
    'cursor-old-stamp', 'qualification', 'source-version', 'trajectory-type'])
def test_inconsistent_saved_source_rejects_cold_start_before_migration_or_writes(saved, damage):
    runtime = saved.runtime
    with runtime.database.transaction() as session:
        if damage in {'old-stamp', 'cursor-old-stamp'}:
            session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (CLUE_GIFT_REVISION,))
        elif damage == 'cursor-progress':
            row = session.get(m.BuildingMoraleCursor, 1)
            value = copy.deepcopy(row.production)
            value['meeting_context']['rooms']['function_c']['pool']['progress']['numerator'] = 1
            row.production = value
            row.state_hash = cursor._hash({**{key: getattr(row, key) for key in cursor.FIELDS}, 'production': value})
        else:
            row = next(row for row in session.query(m.BuildingMoraleVersion).filter_by(account_id=1)
                if 'meeting_work' in row.definition['command'])
            value = copy.deepcopy(row.definition)
            declared = value['command']['meeting_work']['context']
            stored = value['production']['meeting_context']
            if damage == 'initial-progress':
                for context in (declared, stored):
                    context['rooms']['function_c']['pool']['progress']['numerator'] = 1
            elif damage == 'missing-command':
                value['command'] = {}
            elif damage == 'qualification':
                for context in (declared, stored):
                    context['rooms']['function_c']['qualifications']['2']['level'] = 2
            elif damage == 'trajectory-type':
                value = []
            else:
                for context in (declared, stored):
                    context['source_identity'] = 'different-meeting-source'
            row.definition, row.definition_hash = value, fingerprint(value)
            event = session.get(m.DomainEvent, row.event_id)
            event.payload = {**event.payload, 'definition_hash': row.definition_hash}
    frozen = rows(runtime)
    if damage == 'cursor-old-stamp':
        # Exercise the committed cursor declaration independently of replay.
        with pytest.raises(ValueError):
            cursor.preflight(runtime.data, runtime.database.path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def test_0083_upgrade_only_changes_stamp_without_adopting_or_resetting_old_state(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with runtime.database.transaction() as session:
            session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (CLUE_GIFT_REVISION,))
        frozen = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            current = rows(cold)
            assert current.pop('alembic_version') == [(REVISION,)]
            assert current == {key: value for key, value in frozen.items() if key != 'alembic_version'}
            assert command(cold, lambda ctx: collection.current(ctx)) is None
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


@pytest.mark.parametrize('damage', ['bool-numerator', 'zero-denominator', 'integer-eligibility', 'unknown-field'])
def test_admin_rate_dto_rejects_invalid_types_before_account_changes(tmp_path, damage):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
            csrf = admin.get('/api/session').json()['csrf']
            body = declaration()
            rate = body['rooms']['function_c']
            if damage == 'bool-numerator':
                rate['room_bonus']['numerator'] = False
            elif damage == 'zero-denominator':
                rate['room_bonus']['denominator'] = 0
            elif damage == 'integer-eligibility':
                rate['allow_tired'] = 0
            else:
                rate['unverified'] = 0
            frozen = rows(runtime)
            response = admin.post(ADOPT, json=body, headers={'x-csrf-token': csrf})
            assert response.status_code == 422 and rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_repeated_observations_keep_one_source_and_exact_partial_progress(saved):
    sources = command(saved.runtime, lambda ctx: [(row.id, row.definition_hash) for row in ctx.rows(m.BuildingMoraleVersion)])
    for seconds, expected in ((3, F(3531, 100)), (6, F(3531, 50)), (20, F(91))):
        clock(saved, seconds)
        full(saved)
        pool = pending(saved.runtime)
        assert pool.progress == expected and pool.ready == (seconds == 20)
    assert command(saved.runtime, lambda ctx: [(row.id, row.definition_hash) for row in ctx.rows(m.BuildingMoraleVersion)]) == sources


def test_another_account_cannot_adopt_or_observe_the_owners_collection(saved):
    with saved.runtime.database.transaction() as session:
        other = accounts.create_account(session, saved.runtime.data, 'Separate meeting owner').id
    frozen = rows(saved.runtime)
    assert command(saved.runtime, lambda ctx: collection.current(ctx), other) is None
    with pytest.raises(DomainError):
        command(saved.runtime, lambda ctx: collection.adopt(ctx, reason='No other source', extras=extras()), other)
    assert rows(saved.runtime) == frozen


def test_new_local_sql_copy_preserves_user_source_and_collection_cursor(saved, tmp_path):
    clock(saved, 3)
    user, pool = full(saved), pending(saved.runtime)
    frozen = rows(saved.runtime)
    target = tmp_path / 'new-local-copy'
    target.mkdir()
    origin = saved.runtime.settings.data_dir
    for path in origin.iterdir():
        if path.name.startswith(('terralocal.sqlite3', '.save-owner.')):
            continue
        shutil.copytree(path, target / path.name) if path.is_dir() else shutil.copy2(path, target / path.name)
    with sqlite3.connect(saved.runtime.database.path) as source, sqlite3.connect(target / 'terralocal.sqlite3') as destination:
        source.backup(destination)
    settings = saved.runtime.settings.model_copy(update={'data_dir': target})
    from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot

    accepted = AcceptedDataSnapshot(target / 'cache' / saved.runtime.data.manifest['hash'],
        saved.runtime._natural_reference.reference, expected_hash=saved.runtime.data.manifest['hash'])
    cold = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert cold.sync(saved.token)['user'] == user and pending(cold) == pool
        assert rows(cold) == frozen and rows(saved.runtime) == frozen
    finally:
        cold.database.close()


def test_failed_0083_stamp_migration_preserves_all_old_rows_and_does_not_adopt(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with sqlite3.connect(runtime.database.path) as db:
            db.execute('UPDATE alembic_version SET version_num=?', (CLUE_GIFT_REVISION,))
            db.execute("CREATE TRIGGER explicit_meeting_stamp_failure BEFORE UPDATE ON alembic_version "
                "BEGIN SELECT RAISE(ABORT, 'explicit meeting migration failure'); END")
        frozen = rows(runtime)
        with pytest.raises(Exception, match='explicit meeting migration failure'):
            Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()
