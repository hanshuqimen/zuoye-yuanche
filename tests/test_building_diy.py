"""Authored layouts exercise reservations, transactions and immutable room history."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from construction_fixture import tables as construction_tables
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_building_construction_transactions import NOW, construct, prepare
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts, building_construction, building_diy
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_diy import DiyCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_CLEARING_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

A, B, C = 'authored_starter_a', 'authored_starter_b', 'authored_diy_extra'


def tables():
    values = construction_tables()
    table = values['building_data']
    for room in table['rooms'].values():
        for phase in room['phases']:
            phase['buildCost']['time'] = 0
    table['dormData'] = {'phases': [{'decorationLimit': n} for n in (50, 100)]}
    table['furniDuplicationLimit'], table['comfortLimit'] = 2, 100
    table['prefabs']['authored_dorm'].update(floorGridSize={'col': 34, 'row': 10},
                                           backWallGridSize={'col': 34, 'row': 10})
    furniture = table['customData']['furnitures']
    furniture[A].update(type='FURNITURE', location='FLOOR', width=2, depth=1, height=1,
                        comfort=10, enableRoomType=16, enableRotate=True)
    furniture[B].update(type='CARPET', location='CARPET', width=1, depth=1, height=1,
                        comfort=15, enableRoomType=16, enableRotate=False)
    furniture[C] = {'id': C, 'name': 'Authored extra', 'rarity': 1, 'type': 'FURNITURE',
                    'location': 'FLOOR', 'width': 1, 'depth': 1, 'height': 1,
                    'comfort': 60, 'enableRoomType': 16, 'enableRotate': False}
    table['customData']['groups'] = {'authored_pair': {'id': 'authored_pair',
        'furniture': [A, B], 'count': 2, 'comfort': 7}}
    return values


def start(tmp_path, values=None):
    settings, accepted = accepted_authored_snapshot(tmp_path, values or tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    with runtime.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = 'fixed', NOW
        accounts.create_account(session, runtime.data, 'Doctor')
        Context(session, runtime.data, 1).change_item('material', 500)
        runtime._test_token = accounts.login(session, settings, name='Doctor')['secret']
    return runtime


@pytest.fixture
def runtime(tmp_path):
    result = start(tmp_path)
    prepare(result)
    yield result
    result.database.close()


def position(ident, x=0, y=0, direction=0):
    return {'id': ident, 'coordinate': {'x': x, 'y': y, 'dir': direction}}


def solution(other=(), carpet=()):
    return {'wallPaper': '', 'floor': '', 'carpet': list(carpet), 'other': list(other)}


def save(runtime, value, *, slot='dorm_a', key='save'):
    body = {'roomSlotId': slot, 'solution': value}
    return runtime.mutate(runtime._test_token, None, key, 'building-diy-save', body,
        lambda ctx: building_diy.change(ctx, slot, value), account_scoped=True)


def user(runtime):
    return runtime.sync(runtime._test_token)['user']


def layouts(runtime):
    with runtime.database.transaction(write=False) as session:
        return [(r.id, r.sequence, r.origin, r.room_version_id, r.after_version_sequence,
                 r.previous_id, copy.deepcopy(r.definition))
                for r in session.query(m.BuildingDiyVersion).order_by(m.BuildingDiyVersion.sequence)]


def add(runtime, item, count):
    with runtime.database.transaction() as session:
        Context(session, runtime.data, 1).change_item(item, count)


def test_catalog_default_uses_individual_units_unique_sets_and_room_cap():
    values = tables()
    source = DiyCatalog(values['building_data'], data_hash='authored-diy')
    result = source.solution(source.default_solution(), level=1)
    assert result['items'] == {A: 2, B: 1}
    assert result['comfort_raw'] == 42 and result['groups'] == ['authored_pair']
    assert source.limits == {1: 50, 2: 100} and source.duplicate_limit == 2
    result['solution']['other'].clear()
    assert len(source.default_solution()['other']) == 2
    values['building_data']['customData']['defaultFurnitures']['authored_dorm'][0]['xOffset'] = 2
    assert source.hash != DiyCatalog(values['building_data'], data_hash='authored-diy').hash


@pytest.mark.parametrize('direction', [1, 2, 3])
def test_matched_rotations_and_room_bounds_are_checked(direction):
    source = DiyCatalog(tables()['building_data'], data_hash='authored-diy')
    assert source.solution(solution([position(A, direction=direction)]), level=1)['items'] == {A: 1}
    with pytest.raises(DomainError) as error:
        source.solution(solution([position(A, 33, 9, direction)]), level=1)
    assert error.value.status == 409


def test_repeated_furniture_stops_earning_comfort_at_data_limit_but_reserves_all_units():
    source = DiyCatalog(tables()['building_data'], data_hash='authored-diy')
    result = source.solution(solution([position(A, i * 2) for i in range(4)], [position(B)]), level=1)
    assert result['items'] == {A: 4, B: 1} and result['comfort_raw'] == 42


def test_native_build_delta_installs_default_and_cold_restart_preserves_every_row(runtime):
    before = user(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post('/building/buildRoom', json={'roomSlotId': 'dorm_a', 'roomId': 'DORMITORY'},
                               headers={'secret': runtime._test_token, 'seqnum': 'diy-build'})
        assert response.status_code == 200
    after = user(runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    dorm = after['building']['rooms']['DORMITORY']['dorm_a']
    assert dorm['comfort'] == 42 and len(dorm['diySolution']['carpet']) == 1
    assert after['building']['furniture'][A] == {'count': 2, 'inUse': 2}
    assert after['building']['furniture'][B] == {'count': 1, 'inUse': 1}
    assert [r[2] for r in layouts(runtime)] == ['AUTO']
    before_rows = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert rows(cold) == before_rows
        assert cold.sync(runtime._test_token)['user'] == after
        assert rows(cold) == before_rows
    finally:
        cold.database.close()


def test_two_dorms_reserve_their_own_starter_sets_and_removal_releases_without_grants(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'dorm_b', 'DORMITORY')
    assert user(runtime)['building']['furniture'][A] == {'count': 4, 'inUse': 4}
    before = user(runtime)
    value = solution([position(A, i * 2) for i in range(3)])
    frozen = rows(runtime)
    with pytest.raises(DomainError) as error:
        save(runtime, value)
    assert error.value.status == 409 and rows(runtime) == frozen
    save(runtime, solution(), slot='dorm_b', key='release')
    response = save(runtime, value, key='reuse')
    after = user(runtime)
    released = apply(before, save(runtime, solution(), slot='dorm_b', key='release')['playerDataDelta'])
    assert apply(released, response['playerDataDelta']) == after
    assert after['building']['furniture'][A] == {'count': 4, 'inUse': 3}
    assert after['building']['furniture'][B] == {'count': 2, 'inUse': 0}
    assert after['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 20


def test_upgrade_changes_comfort_cap_without_rewriting_existing_layout_or_source(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    add(runtime, C, 1)
    save(runtime, solution([position(A), position(A, 3), position(C, 5)]))
    old_layouts = layouts(runtime)
    assert user(runtime)['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 50
    before = user(runtime)
    response = construct(runtime, 'dorm_a', 'DORMITORY', 2, key='upgrade')
    after = user(runtime)
    assert apply(before, response['playerDataDelta']) == after
    assert after['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 80
    assert layouts(runtime) == old_layouts
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert cold.sync(runtime._test_token)['user'] == after
    finally:
        cold.database.close()


def test_native_save_delta_relogin_retry_and_same_key_changed_payload(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    before = user(runtime)
    body = {'roomSlotId': 'dorm_a', 'solution': solution()}
    with TestClient(create_game_app(runtime)) as client:
        response = client.post('/building/changeDiySolution', json=body,
            headers={'secret': runtime._test_token, 'seqnum': 'native-save'})
        assert response.status_code == 200
    assert apply(before, response.json()['playerDataDelta']) == user(runtime)
    with runtime.database.transaction() as session:
        runtime._test_token = accounts.login(session, runtime.settings, name='Doctor')['secret']
    frozen = rows(runtime)
    assert save(runtime, solution(), key='native-save') == response.json() and rows(runtime) == frozen
    with pytest.raises(DomainError) as error:
        save(runtime, solution([position(A)]), key='native-save')
    assert error.value.status == 409 and rows(runtime) == frozen
    old_count = len(layouts(runtime))
    save(runtime, solution(), key='new-identical-save')
    assert len(layouts(runtime)) == old_count


@pytest.mark.parametrize(('bad', 'status'), [('unknown', 409), ('bucket', 409), ('rotation', 409),
    ('outside', 409), ('wallpaper', 501), ('floor', 501)])
def test_invalid_and_unverified_solutions_leave_every_table_unchanged(runtime, bad, status):
    construct(runtime, 'dorm_a', 'DORMITORY')
    value = solution([position(A)])
    if bad == 'unknown':
        value['other'][0]['id'] = 'absent'
    elif bad == 'bucket':
        value['other'][0]['id'] = B
    elif bad == 'rotation':
        value['other'][0] = position(B, direction=2)
        value['carpet'], value['other'] = value['other'], []
    elif bad == 'outside':
        value['other'][0]['coordinate']['x'] = 34
    else:
        value['wallPaper' if bad == 'wallpaper' else 'floor'] = A
    frozen = rows(runtime)
    with pytest.raises(DomainError) as error:
        save(runtime, value)
    assert error.value.status == status and rows(runtime) == frozen


@pytest.mark.parametrize('point', [{'x': True, 'y': 0, 'dir': 0}, {'x': -1, 'y': 0, 'dir': 0},
    {'x': 0, 'y': 0, 'dir': 4}, {'x': 0, 'y': 0, 'dir': 0, 'extra': 1}])
def test_native_invalid_coordinates_are_rejected_before_any_database_write(runtime, point):
    value = solution([{'id': A, 'coordinate': point}])
    frozen = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = client.post('/building/changeDiySolution', json={'roomSlotId': 'dorm_a', 'solution': value},
            headers={'secret': runtime._test_token, 'seqnum': 'bad-coordinate'})
    assert response.status_code == 422 and rows(runtime) == frozen


@pytest.mark.parametrize('automatic', [True, False])
def test_event_failure_rolls_back_layout_gifts_fees_and_receipt(runtime, monkeypatch, automatic):
    if not automatic:
        construct(runtime, 'dorm_a', 'DORMITORY')
    frozen = rows(runtime)
    emit = Context.emit

    def fail(ctx, event, **payload):
        emit(ctx, event, **payload)
        if event == building_diy.SAVED:
            raise RuntimeError('Authored layout transaction failure')

    monkeypatch.setattr(Context, 'emit', fail)
    with pytest.raises(RuntimeError, match='Authored layout transaction failure'):
        if automatic:
            construct(runtime, 'dorm_a', 'DORMITORY')
        else:
            save(runtime, solution())
    assert rows(runtime) == frozen


def test_concurrent_rooms_cannot_reserve_the_same_last_item(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'dorm_b', 'DORMITORY')
    add(runtime, C, 1)

    def attempt(slot):
        try:
            save(runtime, solution([position(C)]), slot=slot, key='race-' + slot)
            return 200
        except DomainError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(attempt, ['dorm_a', 'dorm_b']))
    assert sorted(statuses) == [200, 409]
    assert user(runtime)['building']['furniture'][C] == {'count': 1, 'inUse': 1}
    assert len(layouts(runtime)) == 3


@pytest.mark.parametrize('damage', ['parent', 'room', 'cut', 'event', 'hash', 'catalog', 'sequence', 'inventory', 'missing_auto'])
def test_tampered_layout_source_is_rejected_before_startup_writes(runtime, damage):
    construct(runtime, 'dorm_a', 'DORMITORY')
    with runtime.database.transaction() as session:
        row = session.query(m.BuildingDiyVersion).one()
        if damage == 'parent':
            row.previous_id = row.id
        elif damage == 'room':
            row.room_version_id = session.query(m.BuildingRoomVersion).filter_by(slot_id='central').one().id
        elif damage == 'cut':
            row.after_version_sequence += 1
        elif damage == 'event':
            session.get(m.DomainEvent, row.event_id).payload = {'value': 1}
        elif damage == 'hash':
            row.definition_hash = 'broken'
        elif damage == 'catalog':
            row.catalog_hash = 'broken'
        elif damage == 'sequence':
            row.sequence = 9
        elif damage == 'inventory':
            session.get(m.OwnedFurniture, (1, A)).count = 0
        else:
            session.delete(row)
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_0067_additive_migration_preserves_legacy_base_and_does_not_install_layout(runtime):
    before = user(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_diy_versions')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_CLEARING_REVISION,))
    old = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        current = rows(cold)
        assert current.pop('building_diy_versions') == []
        assert current.pop('alembic_version') == [(REVISION,)]
        old.pop('alembic_version')
        assert current == old and cold.sync(runtime._test_token)['user'] == before
    finally:
        cold.database.close()


@pytest.mark.parametrize('missing', [True, False])
def test_missing_declared_table_and_downgraded_stamp_with_layouts_fail_without_writes(runtime, missing):
    construct(runtime, 'dorm_a', 'DORMITORY')
    with sqlite3.connect(runtime.settings.database_path) as db:
        if missing:
            db.execute('DROP TABLE building_diy_versions')
        else:
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_CLEARING_REVISION,))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_old_prepared_dorm_is_not_retroactively_furnished_and_explicit_save_is_versioned(tmp_path):
    runtime = start(tmp_path)
    try:
        with runtime.database.transaction() as session:
            ctx = Context(session, runtime.data, 1)
            building_construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
                'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
                'dorm_a': {'room_id': 'DORMITORY', 'level': 1}}, labor_value=50,
                reason='Authored legacy dorm, no natural furniture or layout claim')
        frozen = rows(runtime)
        assert not layouts(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        try:
            assert rows(cold) == frozen
            assert cold.sync(runtime._test_token)['user']['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 0
            assert rows(cold) == frozen
        finally:
            cold.database.close()
        add(runtime, A, 2)
        add(runtime, B, 1)
        save(runtime, runtime.data.building_diy_catalog.default_solution())
        assert [r[2] for r in layouts(runtime)] == ['SAVE']
        assert user(runtime)['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 42
        assert user(runtime)['building']['furniture'][A] == {'count': 2, 'inUse': 2}
    finally:
        runtime.database.close()


def test_historical_released_layout_does_not_reserve_furniture_removed_later(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    save(runtime, solution())
    add(runtime, A, -2)
    add(runtime, B, -1)
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert cold.sync(runtime._test_token)['user']['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 0
        assert rows(cold) == frozen
    finally:
        cold.database.close()


def test_same_second_save_after_upgrade_binds_new_room_and_retains_parent(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    old = layouts(runtime)[-1]
    upgraded = construct(runtime, 'dorm_a', 'DORMITORY', 2)
    save(runtime, solution([position(A)]))
    new = layouts(runtime)[-1]
    assert new[3] == upgraded['room_version_id'] and new[4] == old[4] + 1 and new[5] == old[0]
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert cold.sync(runtime._test_token)['user']['building']['rooms']['DORMITORY']['dorm_a']['comfort'] == 10
        assert rows(cold) == frozen
    finally:
        cold.database.close()


def test_furniture_and_layout_reservations_do_not_cross_account_boundaries(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    first = user(runtime)
    first_token = runtime._test_token
    with runtime.database.transaction() as session:
        actor = accounts.create_account(session, runtime.data, 'Other')
        ctx = Context(session, runtime.data, actor.id)
        ctx.change_item('material', 500)
        building_construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3}},
            labor_value=50, reason='Independent authored account baseline')
        runtime._test_token = accounts.login(session, runtime.settings, name='Other')['secret']
    assert 'furniture' not in user(runtime)['building']
    construct(runtime, 'dorm_a', 'DORMITORY')
    save(runtime, solution())
    assert user(runtime)['building']['furniture'][A] == {'count': 2, 'inUse': 0}
    assert runtime.sync(first_token)['user'] == first


@pytest.mark.parametrize('case', ['missing', 'non_dorm', 'partial'])
def test_unavailable_room_and_partial_catalog_refuse_without_writes(tmp_path, case):
    values = tables()
    if case == 'partial':
        del values['building_data']['dormData']
    runtime = start(tmp_path, values)
    try:
        prepare(runtime)
        if case == 'partial':
            construct(runtime, 'dorm_a', 'DORMITORY')
        frozen = rows(runtime)
        with pytest.raises(DomainError) as error:
            save(runtime, solution(), slot='central' if case == 'non_dorm' else 'dorm_a')
        assert error.value.status == (409 if case == 'missing' else 501)
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


@pytest.mark.parametrize('case', ['group', 'grid', 'limit', 'furniture', 'rotation'])
def test_bad_diy_catalog_is_refused_before_an_existing_database_is_opened(tmp_path, case):
    values = tables()
    table = values['building_data']
    if case == 'group':
        table['customData']['groups']['authored_pair']['count'] = 3
    elif case == 'grid':
        table['prefabs']['authored_dorm']['floorGridSize']['col'] = 0
    elif case == 'limit':
        table['dormData']['phases'][0]['decorationLimit'] = True
    elif case == 'furniture':
        table['customData']['furnitures'][A]['width'] = 0
    else:
        table['customData']['furnitures'][A]['enableRotate'] = 1
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    sentinel = b'Authored existing database sentinel, must not be opened'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel


def test_management_view_reports_layout_source_ambience_and_occupancy_without_writing(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    save(runtime, solution([position(A)]))
    frozen = rows(runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        assert client.get('/api/accounts/1').status_code == 401
        assert client.get('/api/session').json()['authenticated']
        response = client.get('/api/accounts/1')
    assert response.status_code == 200
    view = response.json()['construction']['diy']
    assert view['available'] and not view['backgroundsVerified'] and not view['nativeVerified']
    assert view['inUse'] == {A: 1} and len(view['versions']) == 2
    assert view['rooms']['dorm_a']['comfort'] == 10
    assert view['rooms']['dorm_a']['versionId'] == view['versions'][-1]['id']
    assert rows(runtime) == frozen


@pytest.mark.parametrize('damage', ['definition', 'missing_table'])
def test_bad_layout_restore_candidate_cannot_replace_the_live_save(runtime, monkeypatch, damage):
    from terralocal.server.services import backups

    construct(runtime, 'dorm_a', 'DORMITORY')
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261220T140000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        if damage == 'definition':
            db.execute("UPDATE building_diy_versions SET definition_hash='broken'")
        else:
            db.execute('DROP TABLE building_diy_versions')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='宿舍布置' if damage == 'missing_table' else '基建'):
        service.restore(path.name)
    assert rows(runtime) == frozen
