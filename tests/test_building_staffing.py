"""Placement transactions and training interaction, not native morale acceptance."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_building_construction_transactions import construct
from test_building_staff import tables as staff_tables
from test_social_shop import rows
from training_fixture import tables as training_tables

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as building
from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain import building_training as training
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_DIY_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_300_000


def tables():
    values, authored = training_tables(), staff_tables()
    for ident, kind in [('4004', 'HGG_SHD'), ('4005', 'LGG_SHD')]:
        values['item_table']['items'][ident] = {'itemId': ident, 'name': 'Authored certificate ' + ident, 'itemType': kind}
    values['building_data'] = authored['building_data']
    values['character_table']['char_other'] = authored['character_table']['char_other']
    values['charword_table']['voiceLangDict']['char_other'] = authored['charword_table']['voiceLangDict']['char_other']
    values['character_table']['char_staff_third'] = copy.deepcopy(values['character_table']['char_other'])
    values['charword_table']['voiceLangDict']['char_staff_third'] = copy.deepcopy(
        values['charword_table']['voiceLangDict']['char_other'])
    for char in ('char_other', 'char_staff_third'):
        values['charword_table']['charDefaultTypeDict'][char] = values['charword_table']['charDefaultTypeDict']['char_synthetic']
    extra = copy.deepcopy(values['building_data']['chars']['char_other'])
    extra['charId'] = 'char_staff_third'
    values['building_data']['chars']['char_staff_third'] = extra
    for phase, count in zip(values['building_data']['rooms']['DORMITORY']['phases'], [3, 4], strict=True):
        phase['maxStationedNum'] = count
    return values


def start(tmp_path, values=None):
    settings, accepted = accepted_authored_snapshot(tmp_path, values or tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    with runtime.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = 'fixed', NOW
        accounts.create_account(session, runtime.data, 'Doctor')
        ctx = Context(session, runtime.data, 1)
        ctx.rewards([{'id': char, 'type': 'CHAR', 'count': 1} for char in ('char_other', 'char_staff_third')])
        ctx.change_item('material', 500)
        ctx.change_item('book', 100)
        op = ctx.operator(1)
        op.evolve_phase, op.skill_level = 2, 7
        building.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_b': {'room_id': 'HIRE', 'level': 1}},
            labor_value=runtime.construction_catalog.capacity(list(runtime.construction_catalog.slot_ids)),
            reason='Authored staff placement QA, no natural base or initial morale claim')
        runtime._test_token = accounts.login(session, settings, name='Doctor')['secret']
    return runtime


@pytest.fixture
def runtime(tmp_path):
    result = start(tmp_path)
    yield result
    result.database.close()


def assign(runtime, slot, positions, key='assign'):
    body = {'roomSlotId': slot, 'charInstIdList': positions}
    return runtime.mutate(runtime._test_token, None, key, 'authored-staff-assignment', body,
        lambda ctx: staff.assign(ctx, slot, positions), account_scoped=True)


def train_assign(runtime, trainee, key='train-assign'):
    return runtime.mutate(runtime._test_token, None, key, 'authored-training-assignment', {'trainee': trainee},
        lambda ctx: training.assign(ctx, 'function_c', [-1, trainee]), account_scoped=True)


def layout(runtime):
    with runtime.database.transaction(write=False) as session:
        return staff.history(Context(session, runtime.data, 1))[-1]


def versions(runtime):
    with runtime.database.transaction(write=False) as session:
        return [(r.id, r.sequence, r.origin, r.room_version_id, r.after_version_sequence,
                 r.previous_id, copy.deepcopy(r.definition))
                for r in session.query(m.BuildingStaffVersion).filter_by(account_id=1).order_by(m.BuildingStaffVersion.sequence)]


def user(runtime):
    return runtime.sync(runtime._test_token)['user']


def rejected(runtime, action, status):
    frozen = rows(runtime)
    with pytest.raises(DomainError) as error:
        action()
    assert error.value.status == status and rows(runtime) == frozen


def test_three_workers_follow_dorm_capacity_and_delta_without_inventing_morale(runtime):
    built = construct(runtime, 'dorm_a', 'DORMITORY')
    before = user(runtime)
    response = assign(runtime, 'dorm_a', [1, 2, 3])
    after = user(runtime)
    assert apply(before, response['playerDataDelta']) == after
    assert layout(runtime) == {'dorm_a': [1, 2, 3]}
    assert after['building']['roomSlots']['dorm_a']['charInstIds'] == [1, 2, 3]
    assert 'chars' not in after['building']
    saved = versions(runtime)
    assert len(saved) == 1 and saved[0][2:4] == ('ASSIGN', built['room_version_id'])
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingOperatorAssignment).count() == 0
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert cold.sync(runtime._test_token)['user'] == after and rows(cold) == frozen
    finally:
        cold.database.close()


@pytest.mark.parametrize(('slot', 'positions', 'status'), [('dorm_a', [1, 1], 409), ('dorm_a', [1, 2, 3, -1], 409),
    ('dorm_a', [True], 409), ('dorm_a', [0], 409), ('dorm_a', [99999], 404),
    ('absent', [1], 409), ('output_a', [1, 2], 409)])
def test_bad_capacity_duplicate_unknown_and_unowned_requests_leave_every_row_unchanged(runtime, slot, positions, status):
    construct(runtime, 'dorm_a', 'DORMITORY')
    rejected(runtime, lambda: assign(runtime, slot, positions), status)


def test_moving_one_worker_preserves_other_positions_and_clearing_releases_the_target(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'dorm_b', 'DORMITORY')
    assign(runtime, 'dorm_a', [1, 2], key='first')
    before = user(runtime)
    response = assign(runtime, 'dorm_b', [1], key='move')
    assert layout(runtime) == {'dorm_a': [-1, 2, -1], 'dorm_b': [1, -1, -1]}
    assert apply(before, response['playerDataDelta']) == user(runtime)
    assign(runtime, 'dorm_a', [], key='clear')
    assert layout(runtime) == {'dorm_b': [1, -1, -1]}
    saved = versions(runtime)
    assert [r[1] for r in saved] == [1, 2, 3] and saved[2][5] == saved[1][0]


def test_same_key_relogin_retry_and_identical_new_request_do_not_append_versions(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    response = assign(runtime, 'dorm_a', [1])
    frozen = rows(runtime)
    assert assign(runtime, 'dorm_a', [1]) == response and rows(runtime) == frozen
    with runtime.database.transaction() as session:
        runtime._test_token = accounts.login(session, runtime.settings, name='Doctor')['secret']
    frozen = rows(runtime)
    assert assign(runtime, 'dorm_a', [1]) == response and rows(runtime) == frozen
    rejected(runtime, lambda: assign(runtime, 'dorm_a', [2]), 409)
    saved = versions(runtime)
    assign(runtime, 'dorm_a', [1], key='new-same-layout')
    assert versions(runtime) == saved


def test_upgrade_retains_old_assignment_and_pads_new_capacity_without_rewriting_history(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1, 2, 3])
    saved = versions(runtime)
    before = user(runtime)
    response = construct(runtime, 'dorm_a', 'DORMITORY', 2)
    assert apply(before, response['playerDataDelta']) == user(runtime)
    assert layout(runtime) == {'dorm_a': [1, 2, 3, -1]} and versions(runtime) == saved
    assign(runtime, 'dorm_a', [3, 2, 1], key='after-upgrade')
    now = versions(runtime)
    assert now[-1][3] == response['room_version_id'] and now[-1][4] == saved[-1][4] + 1
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    cold.database.close()


def test_upgrading_to_a_smaller_capacity_cannot_drop_a_worker(tmp_path):
    values = tables()
    values['building_data']['rooms']['DORMITORY']['phases'][1]['maxStationedNum'] = 2
    runtime = start(tmp_path, values)
    try:
        construct(runtime, 'dorm_a', 'DORMITORY')
        assign(runtime, 'dorm_a', [1, 2, 3])
        rejected(runtime, lambda: construct(runtime, 'dorm_a', 'DORMITORY', 2), 409)
    finally:
        runtime.database.close()


def test_ordinary_worker_can_enter_training_and_idle_trainee_can_return_atomically(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'function_c', 'TRAINING')
    assign(runtime, 'dorm_a', [1, 2])
    response = train_assign(runtime, 1)
    assert layout(runtime) == {'dorm_a': [-1, 2, -1]}
    assert versions(runtime)[-1][2] == 'TRAINING_RELEASE'
    assert user(runtime)['building']['roomSlots']['function_c']['charInstIds'] == [-1, 1]
    assert response['playerDataDelta']
    assign(runtime, 'dorm_a', [1, 2], key='return')
    assert layout(runtime) == {'dorm_a': [1, 2, -1]}
    assert user(runtime)['building']['roomSlots']['function_c']['charInstIds'] == [-1, -1]


def test_running_trainee_cannot_be_moved_to_an_ordinary_room(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'function_c', 'TRAINING')
    train_assign(runtime, 1)
    runtime.mutate(runtime._test_token, None, 'start-training', 'authored-training-start', {},
        lambda ctx: training.start(ctx, 0), account_scoped=True)
    rejected(runtime, lambda: assign(runtime, 'dorm_a', [1]), 409)
    assert versions(runtime) == []


@pytest.mark.parametrize('from_training', [False, True])
def test_event_failure_rolls_back_positions_training_removal_and_receipt(runtime, monkeypatch, from_training):
    construct(runtime, 'dorm_a', 'DORMITORY')
    if from_training:
        construct(runtime, 'function_c', 'TRAINING')
        train_assign(runtime, 1)
    frozen = rows(runtime)
    emit = Context.emit

    def fail(ctx, event, **payload):
        emit(ctx, event, **payload)
        if event == staff.CHANGED:
            raise RuntimeError('Authored staff placement failure')

    monkeypatch.setattr(Context, 'emit', fail)
    with pytest.raises(RuntimeError, match='Authored staff placement failure'):
        assign(runtime, 'dorm_a', [1])
    assert rows(runtime) == frozen


def test_concurrent_moves_keep_a_worker_in_only_one_room(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    construct(runtime, 'dorm_b', 'DORMITORY')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda slot: assign(runtime, slot, [1], key=slot), ['dorm_a', 'dorm_b']))
    assert sum(ident == 1 for positions in layout(runtime).values() for ident in positions) == 1
    assert [r[1] for r in versions(runtime)] == [1, 2]


def test_raising_operator_stage_does_not_rewrite_old_qualification_and_reassignment_records_new_one(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    with runtime.database.transaction() as session:
        op = session.get(m.Operator, 1)
        op.evolve_phase = 0
    assign(runtime, 'dorm_a', [1])
    old = versions(runtime)
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).evolve_phase = 2
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    cold.database.close()
    assign(runtime, 'dorm_a', [1], key='new-qualification')
    current = versions(runtime)
    assert current[0] == old[0] and len(current) == 2
    assert current[0][6]['members']['1']['phase'] == 0 and current[1][6]['members']['1']['phase'] == 2


@pytest.mark.parametrize('damage', ['parent', 'sequence', 'cut', 'event', 'hash', 'room', 'uid', 'catalog', 'ownership'])
def test_tampered_staff_history_fails_startup_before_any_write(runtime, damage):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    with runtime.database.transaction() as session:
        row = session.query(m.BuildingStaffVersion).one()
        if damage == 'parent':
            row.previous_id = row.id
        elif damage == 'sequence':
            row.sequence = 4
        elif damage == 'cut':
            row.after_version_sequence += 1
        elif damage == 'event':
            session.get(m.DomainEvent, row.event_id).payload = {'value': 1}
        elif damage == 'hash':
            row.definition_hash = 'broken'
        elif damage == 'room':
            row.room_version_id = session.query(m.BuildingRoomVersion).filter_by(slot_id='central').one().id
        elif damage == 'uid':
            row.uid = 'foreign'
        elif damage == 'catalog':
            row.catalog_hash = 'broken'
        else:
            value = copy.deepcopy(row.definition)
            value['members']['1']['char_id'] = 'char_other'
            row.definition = value
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_0068_migration_adds_only_an_empty_staff_table_and_keeps_all_previous_rows(runtime):
    before_user = user(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_staff_versions')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_DIY_REVISION,))
    old = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        current = rows(cold)
        assert current.pop('building_staff_versions') == []
        assert current.pop('alembic_version') == [(REVISION,)]
        old.pop('alembic_version')
        assert current == old and cold.sync(runtime._test_token)['user'] == before_user
    finally:
        cold.database.close()


@pytest.mark.parametrize('missing', [True, False])
def test_missing_declared_table_or_downgraded_stamp_is_rejected_without_repairing_history(runtime, missing):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    with sqlite3.connect(runtime.settings.database_path) as db:
        if missing:
            db.execute('DROP TABLE building_staff_versions')
        else:
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_DIY_REVISION,))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_invalid_staff_restore_candidate_cannot_replace_live_rows(runtime, monkeypatch):
    from terralocal.server.services import backups

    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261220T180000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE building_staff_versions SET definition_hash='broken'")
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='基建进驻'):
        service.restore(path.name)
    assert rows(runtime) == frozen


def test_client_integer_overflow_is_rejected_before_operator_lookup(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    rejected(runtime, lambda: assign(runtime, 'dorm_a', [2 ** 80]), 409)


def test_concurrent_same_key_appends_one_version_and_returns_one_original_delta(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: assign(runtime, 'dorm_a', [1]), range(2)))
    assert results[0] == results[1] and len(versions(runtime)) == 1


def test_same_slot_and_request_key_are_isolated_between_accounts(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    first_token = runtime._test_token
    first_building = user(runtime)['building']
    first_versions = versions(runtime)
    with runtime.database.transaction() as session:
        account = accounts.create_account(session, runtime.data, 'Other')
        ctx = Context(session, runtime.data, account.id)
        ctx.change_item('material', 100)
        op = ctx.rows(m.Operator)[0]
        second_operator = op.id
        building.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3}},
            labor_value=50, reason='Independent authored second account, not natural initialization')
        runtime._test_token = accounts.login(session, runtime.settings, name='Other')['secret']
    construct(runtime, 'dorm_a', 'DORMITORY')
    rejected(runtime, lambda: assign(runtime, 'dorm_a', [1]), 404)
    assign(runtime, 'dorm_a', [second_operator])
    assert runtime.sync(first_token)['user']['building'] == first_building and versions(runtime) == first_versions


@pytest.mark.parametrize('malformed', [False, True])
def test_empty_declared_staff_table_must_exist_with_its_full_structure(runtime, malformed):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_staff_versions')
        if malformed:
            db.execute('CREATE TABLE building_staff_versions (id TEXT PRIMARY KEY)')
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='基建进驻'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_orphan_staff_event_is_not_silently_ignored_when_no_versions_remain(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    with runtime.database.transaction() as session:
        session.query(m.BuildingStaffVersion).delete()
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='基建进驻'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_restore_refuses_a_missing_staff_table_before_safety_backup_or_any_live_change(runtime, monkeypatch):
    from terralocal.server.services import backups

    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261220T181000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE building_staff_versions')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='基建进驻'):
        service.restore(path.name)
    assert rows(runtime) == frozen


def test_management_reports_assignment_source_without_claiming_morale_or_native_support(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])
    frozen = rows(runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        assert client.get('/api/accounts/1').status_code == 401
        assert client.get('/api/session').json()['authenticated']
        response = client.get('/api/accounts/1')
    assert response.status_code == 200
    view = response.json()['construction']['staff']
    assert view['positions'] == {'dorm_a': [1, -1, -1]}
    assert view['versions'][0]['id'] == versions(runtime)[0][0]
    assert not view['nativeAssignmentAvailable'] and not view['moraleSupported'] and not view['buffEffectsSupported']
    assert rows(runtime) == frozen
