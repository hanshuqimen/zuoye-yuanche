"""Native construction DTOs, room projection and transaction boundaries."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_building_construction_transactions import prepare, start_runtime
from test_social_shop import clock, rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_state import RoomStateCatalog
from terralocal.server.gamedata.repository import validate_tables
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.building_state import empty_node, snapshot
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def native(tmp_path):
    runtime = start_runtime(tmp_path)
    prepare(runtime)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


@pytest.fixture
def native_chain(tmp_path):
    runtime = start_runtime(tmp_path, realistic_chain=True)
    prepare(runtime)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def post(native, route, payload, key):
    return native.client.post('/building/'+route, json=payload,
        headers={'secret': native.token, 'seqnum': key})


def building(native):
    return native.runtime.sync(native.token)['user']['building']


def test_explicit_cleared_slots_and_unstaffed_labor_are_projected(native):
    wire = building(native)
    expected_slots = set(native.runtime.construction_catalog.slot_ids)
    assert set(wire['roomSlots']) == expected_slots
    assert wire['roomSlots']['function_a'] == {'level': 0, 'state': 0, 'roomId': 'NONE',
        'charInstIds': [], 'completeConstructTime': -1}
    assert wire['roomSlots']['central'] == {'level': 3, 'state': 2, 'roomId': 'CONTROL',
        'charInstIds': [-1], 'completeConstructTime': -1}
    assert wire['rooms']['CONTROL']['central']['apCost'] == -2  # Authored display factor, never fixed -100.
    assert wire['status']['labor']['maxValue'] == native.runtime.construction_catalog.capacity(expected_slots)
    assert wire['status']['labor']['buffSpeed'] == 0
    assert 'chars' not in wire  # No invented full-morale workers.
    with native.runtime.database.transaction(write=False) as session:
        assert session.get(m.NativeTrainingRoom, 1) is None


def test_native_build_upgrade_complete_delta_and_relogin_retry_charge_once(native):
    before = native.runtime.sync(native.token)['user']
    body = {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}
    built = post(native, 'buildRoom', body, 'wire-build')
    assert built.status_code == 200
    assert built.json()['alert'] == [] and 'room_version_id' not in built.json()
    first = apply(before, built.json()['playerDataDelta'])
    assert first['building'] == building(native)
    assert first['building']['roomSlots']['function_a']['level'] == 1
    upgraded = post(native, 'upgradeRoom', {'roomSlotId': 'function_a', 'targetLevel': 2}, 'wire-upgrade')
    assert upgraded.status_code == 200
    second = apply(first, upgraded.json()['playerDataDelta'])
    assert second['building'] == building(native)
    assert second['building']['roomSlots']['function_a']['level'] == 2
    complete = post(native, 'completeUpgradeRoom', {'roomSlotId': 'function_a', 'targetLevel': 2}, 'wire-complete')
    assert complete.status_code == 200 and complete.json()['alert'] == []
    with native.runtime.database.transaction() as session:
        new_token = accounts.login(session, native.runtime.settings, name='Doctor')['secret']
    after = rows(native.runtime)
    replay = native.client.post('/building/buildRoom', json=body, headers={'secret': new_token, 'seqnum': 'wire-build'})
    assert replay.status_code == 200 and replay.json() == built.json()
    assert rows(native.runtime) == after
    view = building(native)
    assert view['roomSlots']['function_a']['level'] == 2


def test_native_dependency_chain_exposes_exact_capacity_without_fabricated_production(native_chain):
    native = native_chain
    manufacturing = post(native, 'buildRoom', {'roomSlotId': 'output_b', 'roomId': 'MANUFACTURE'}, 'manufact')
    assert manufacturing.status_code == 200
    trading = post(native, 'buildRoom', {'roomSlotId': 'output_c', 'roomId': 'TRADING'}, 'trading')
    assert trading.status_code == 200
    workshop = post(native, 'buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}, 'workshop')
    assert workshop.status_code == 200
    hire = post(native, 'buildRoom', {'roomSlotId': 'function_b', 'roomId': 'HIRE'}, 'hire')
    assert hire.status_code == 200
    view = building(native)
    manufact = view['rooms']['MANUFACTURE']['output_b']
    assert manufact['capacity'] == 7 and manufact['formulaId'] == ''
    assert manufact['outputSolutionCnt'] == 0 and manufact['remainSolutionCnt'] == 0
    trade = view['rooms']['TRADING']['output_c']
    assert trade['stockLimit'] == 2 and trade['stock'] == [] and trade['next'] is None
    assert view['rooms']['HIRE']['function_b']['refreshCount'] == 0
    assert view['rooms']['HIRE']['function_b']['speed'] == 10
    assert all(row['charInstIds'] == [-1] for slot, row in view['roomSlots'].items()
               if slot in {'output_b', 'output_c', 'function_a', 'function_b'})


def test_native_build_failure_after_charge_and_projection_rolls_back_every_table(native, monkeypatch):
    from terralocal.server.protocol import building_state

    original = building_state.empty_node

    def fail(source, kind, level, at):
        if kind == 'WORKSHOP':
            raise DomainError('INJECTED_WIRE_FAILURE', 'injected after construction', 503)
        return original(source, kind, level, at)

    before = rows(native.runtime)
    monkeypatch.setattr(building_state, 'empty_node', fail)
    failed = post(native, 'buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}, 'rollback')
    assert failed.status_code == 503 and failed.json()['error']['code'] == 'INJECTED_WIRE_FAILURE'
    assert rows(native.runtime) == before


@pytest.mark.parametrize(('route', 'payload', 'status'), [
    ('buildRoom', {'roomSlotId': 'function_a', 'roomId': 'HIRE'}, 409),
    ('buildRoom', {'roomSlotId': 'central', 'roomId': 'CONTROL'}, 409),
    ('buildRoom', {'roomSlotId': 'missing', 'roomId': 'POWER'}, 409),
    ('buildRoom', {'roomSlotId': 'function_a', 'roomId': 'unknown'}, 409),
    ('buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP', 'debug': True}, 422),
    ('upgradeRoom', {'roomSlotId': 'function_a', 'targetLevel': 2}, 409),
    ('upgradeRoom', {'roomSlotId': 'output_a', 'targetLevel': True}, 422),
    ('upgradeRoom', {'roomSlotId': 'output_a', 'targetLevel': '2'}, 422),
    ('completeUpgradeRoom', {'roomSlotId': 'output_a', 'targetLevel': 2}, 409),
    ('completeUpgradeRoom', {'roomSlotId': 'output_a', 'targetLevel': 4}, 409),
])
def test_native_rejections_cannot_charge_or_issue_receipts(native, route, payload, status):
    before = rows(native.runtime)
    response = post(native, route, payload, 'rejected')
    assert response.status_code == status
    assert rows(native.runtime) == before


def test_native_sync_without_training_reasserts_and_persists_standard_drone_recovery(native):
    wire = building(native)
    now = wire['status']['labor']['lastUpdateTime']
    response = post(native, 'buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}, 'spend')
    assert response.status_code == 200
    after_spend = response.json()['playerDataDelta']['modified']['building']['status']['labor']
    assert after_spend['value'] == wire['status']['labor']['value'] - 3
    clock(native.runtime, now + 18)
    synced = post(native, 'sync', {}, 'offline-recovery')
    assert synced.status_code == 200
    projected = synced.json()['playerDataDelta']['modified']['building']['status']['labor']
    assert projected['value'] == after_spend['value'] + 1 and projected['processPoint'] == 1
    with native.runtime.database.transaction(write=False) as session:
        account = session.get(m.NativeBuildingAccount, 1)
        assert account.labor_value == projected['value'] and account.labor_progress == 1
        assert session.get(m.NativeTrainingRoom, 1) is None


def test_projection_does_not_adopt_old_versioned_training_room(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        cleared = list(runtime.construction_catalog.slot_ids)
        with runtime.database.transaction() as session:
            construction.prepare(Context(session, runtime.data, 1), cleared,
                {'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
                 'function_a': {'room_id': 'HIRE', 'level': 1}, 'function_b': {'room_id': 'TRAINING', 'level': 1}},
                labor_value=runtime.construction_catalog.capacity(cleared), reason='Explicit old versioned QA baseline')
        before = rows(runtime)
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.NativeTrainingRoom, 1) is None
            wire = snapshot(Context(session, runtime.data, 1))
            assert wire['roomSlots']['function_b']['charInstIds'] == [-1, -1]
            assert wire['rooms']['TRAINING']['function_b']['trainee']['charInstId'] == -1
            assert session.get(m.NativeTrainingRoom, 1) is None
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_uncleared_slot_is_absent_and_native_build_cannot_make_it_clean(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, omit=('output_new',))
        with runtime.database.transaction(write=False) as session:
            assert 'output_new' not in snapshot(Context(session, runtime.data, 1))['roomSlots']
        before = rows(runtime)
        with TestClient(create_game_app(runtime)) as client:
            failed = client.post('/building/buildRoom', json={'roomSlotId': 'output_new', 'roomId': 'POWER'},
                headers={'secret': runtime._test_token, 'seqnum': 'uncleared'})
        assert failed.status_code == 409 and failed.json()['error']['code'] == 'BUILDING_SLOT_UNCLEAN'
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_concurrent_native_same_key_constructs_and_charges_once(native):
    body = {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}
    before = building(native)['status']['labor']['value']
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(native, 'buildRoom', body, 'concurrent'), range(2)))
    assert all(reply.status_code == 200 for reply in replies)
    assert replies[0].json() == replies[1].json()
    assert building(native)['status']['labor']['value'] == before - 3
    with native.runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingRoomVersion).filter_by(account_id=1, slot_id='function_a').count() == 1


def test_cold_start_keeps_all_room_versions_costs_and_receipts(native):
    assert post(native, 'buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}, 'cold').status_code == 200
    expected, all_rows = building(native), rows(native.runtime)
    second = Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    try:
        assert rows(second) == all_rows
        with second.database.transaction(write=False) as session:
            assert snapshot(Context(session, second.data, 1)) == {k: v for k, v in expected.items() if k != 'furniture'}
    finally:
        second.database.close()


@pytest.mark.parametrize(('field', 'value'), [('manpowerDisplayFactor', True), ('manpowerDisplayFactor', 7201),
    ('manufactData', {'phases': [{'outputCapacity': 999}]}),
    ('hireData', {'phases': [{'resSpeed': True}] * 3})])
def test_bad_room_projection_definitions_are_rejected_by_import(field, value):
    from construction_fixture import tables

    authored = tables()
    authored['building_data'][field] = value
    with pytest.raises(ValueError):
        validate_tables(authored)


def test_empty_room_dto_shapes_are_fresh_and_do_not_make_items_or_workers(native):
    table = copy.deepcopy(native.runtime.data.table('building_data'))
    table['rooms']['MEETING'] = copy.deepcopy(table['rooms']['HIRE'])
    table['rooms']['PRIVATE'] = copy.deepcopy(table['rooms']['DORMITORY'])
    source = RoomStateCatalog(table)
    meeting = empty_node(source, 'MEETING', 1, 100)
    dorm = empty_node(source, 'DORMITORY', 1, 100)
    private = empty_node(source, 'PRIVATE', 1, 100)
    assert meeting['ownStock'] == [] and meeting['receiveStock'] == [] and meeting['dailyReward'] is None
    assert dorm['comfort'] == 0 and dorm['lockQueue'] == [0]
    assert private['owners'] == [] and private['diySolution']['other'] == []
    meeting['diySolution']['other'].append('local mutation')
    assert empty_node(source, 'MEETING', 1, 100)['diySolution']['other'] == []
    assert empty_node(source, 'CORRIDOR', 1, 100) is None
    assert empty_node(source, 'ELEVATOR', 1, 100) is None


def test_level_specific_node_parameters_are_not_replaced_with_public_template_values(native_chain):
    source = native_chain.runtime.room_state_catalog
    assert [empty_node(source, 'MANUFACTURE', n, 100)['capacity'] for n in (1, 2, 3)] == [7, 13, 21]
    assert [empty_node(source, 'TRADING', n, 100)['stockLimit'] for n in (1, 2, 3)] == [2, 4, 6]
    assert [empty_node(source, 'HIRE', n, 100)['speed'] for n in (1, 2, 3)] == [10, 20, 30]


def test_native_sync_freezes_rewound_clock_and_rejects_new_spending(native):
    original = building(native)['status']['labor']
    clock(native.runtime, original['lastUpdateTime'] - 60)
    response = post(native, 'sync', {}, 'rewound-sync')
    assert response.status_code == 200
    assert response.json()['playerDataDelta']['modified']['building']['status']['labor'] == original
    before = rows(native.runtime)
    refused = post(native, 'buildRoom', {'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'}, 'rewound-build')
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'BUILDING_CLOCK_REWOUND'
    assert rows(native.runtime) == before


def test_account_without_a_base_cannot_see_or_spend_another_native_base(native):
    with native.runtime.database.transaction() as session:
        accounts.create_account(session, native.runtime.data, 'OtherDoctor')
        token = accounts.login(session, native.runtime.settings, name='OtherDoctor')['secret']
    other = native.runtime.sync(token)['user'].get('building', {})
    assert 'roomSlots' not in other and 'labor' not in other.get('status', {})
    before = rows(native.runtime)
    refused = native.client.post('/building/buildRoom', json={'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'},
        headers={'secret': token, 'seqnum': 'other-base'})
    assert refused.status_code == 501 and refused.json()['error']['code'] == 'BUILDING_BASELINE_REQUIRED'
    assert rows(native.runtime) == before


def test_native_nonzero_duration_is_rejected_without_inventing_a_timer(tmp_path):
    runtime = start_runtime(tmp_path, nonzero_time=True)
    try:
        prepare(runtime)
        with TestClient(create_game_app(runtime)) as client:
            assert client.post('/building/buildRoom', json={'roomSlotId': 'function_a', 'roomId': 'WORKSHOP'},
                headers={'secret': runtime._test_token, 'seqnum': 'timed-build'}).status_code == 200
            before = rows(runtime)
            refused = client.post('/building/upgradeRoom', json={'roomSlotId': 'function_a', 'targetLevel': 2},
                headers={'secret': runtime._test_token, 'seqnum': 'timed-upgrade'})
            assert refused.status_code == 501 and refused.json()['error']['code'] == 'BUILDING_DURATION_UNVERIFIED'
            assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_independent_prepared_training_keeps_its_existing_wire_shape(tmp_path):
    from test_building_construction import accepted_authored_snapshot
    from training_fixture import tables

    from terralocal.server.domain import building_training as training

    settings, accepted = accepted_authored_snapshot(tmp_path, tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        with runtime.database.transaction() as session:
            clock_state = session.get(m.ServerClockState, 1)
            clock_state.mode, clock_state.fixed_at = 'fixed', 1_800_100_000
            accounts.create_account(session, runtime.data, 'StandaloneDoctor')
            ctx = Context(session, runtime.data, 1)
            training.prepare_room(ctx, 'slot_qa', 1, preparation='Explicit standalone QA, no base adoption')
            token = accounts.login(session, settings, name='StandaloneDoctor')['secret']
        before = rows(runtime)
        with runtime.database.transaction(write=False) as session:
            ctx = Context(session, runtime.data, 1)
            expected = training.snapshot(ctx)
            assert snapshot(ctx) == expected and runtime.room_state_catalog is None
        assert rows(runtime) == before
        with TestClient(create_game_app(runtime)) as client:
            response = client.post('/building/sync', json={}, headers={'secret': token, 'seqnum': 'standalone-sync'})
        assert response.status_code == 200
        assert response.json()['playerDataDelta']['modified']['building'] == expected
    finally:
        runtime.database.close()
