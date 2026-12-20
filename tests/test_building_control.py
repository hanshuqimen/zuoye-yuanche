"""Functional prerequisites, immutable control upgrades and historical replay."""
import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from construction_fixture import tables
from fastapi.testclient import TestClient
from test_building_construction_transactions import (
    NOW,
    assert_rejected_unchanged,
    construct,
    start_runtime,
    state,
)
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as building
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_construction import ConstructionCatalog
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

MEMBERS = ['DORMITORY', 'HIRE', 'MANUFACTURE', 'MEETING', 'POWER', 'TRADING', 'TRAINING', 'WORKSHOP']
EXCLUDED = ['CONTROL', 'CORRIDOR', 'ELEVATOR', 'PRIVATE']


def complete_tables():
    values = tables()
    table = values['building_data']
    for kind, template, category in [('MEETING', 'WORKSHOP', 'FUNCTION'),
                                     ('TRADING', 'MANUFACTURE', 'OUTPUT'), ('PRIVATE', 'DORMITORY', 'CUSTOM_P')]:
        room = copy.deepcopy(table['rooms'][template])
        room.update(id=kind, category=category, maxCount=1)
        for level, phase in enumerate(room['phases'], 1):
            key = f'{kind}#{level}'
            phase['unlockCondId'] = key
            table['roomUnlockConds'][key] = {'id': key, 'number': {'1': {'type': 'NONE', 'count': 0, 'level': 0}}}
        table['rooms'][kind] = room
    layout = table['layouts']['v0']
    private = copy.deepcopy(layout['slots']['dorm_a'])
    private.update(id='private_a', category='CUSTOM_P', cleanCostId='CUSTOM_P', provideLabor=0)
    private['offset'] = {'col': 200, 'row': 2}
    layout['slots']['private_a'] = private
    layout['cleanCosts']['CUSTOM_P'] = {'id': 'CUSTOM_P', 'number': {'0': {'items': []}}}
    return values


def catalog(values):
    return ConstructionCatalog(values['building_data'], values['item_table']['items'], data_hash='authored-control-v1')


@pytest.mark.parametrize('kind', MEMBERS)
def test_each_supported_facility_counts_and_control_itself_does_not(kind):
    values = complete_tables()
    values['building_data']['roomUnlockConds']['CONTROL#2']['number']['1']['count'] = 1
    source = catalog(values)
    assert not source.requirement_met('central', 'CONTROL', 2, {'central': {'room_id': 'CONTROL', 'level': 1}})
    slot = next(slot for slot in source.slot_ids if kind in source.compatible_rooms(slot))
    assert source.requirement_met('central', 'CONTROL', 2,
        {'central': {'room_id': 'CONTROL', 'level': 1}, slot: {'room_id': kind, 'level': 1}})


@pytest.mark.parametrize(('slot', 'kind'), [('central', 'CONTROL'), ('hall_a', 'CORRIDOR'),
                                         ('lift_a', 'ELEVATOR'), ('private_a', 'PRIVATE')])
def test_control_transport_and_activity_room_cannot_satisfy_a_missing_facility(slot, kind):
    values = complete_tables()
    values['building_data']['roomUnlockConds']['CONTROL#2']['number']['1']['count'] = 1
    assert not catalog(values).requirement_met('central', 'CONTROL', 2, {slot: {'room_id': kind, 'level': 1}})


def test_instances_count_individually_and_only_at_or_above_the_required_level():
    source = catalog(complete_tables())
    placements = {'output_a': {'room_id': 'MANUFACTURE', 'level': 2},
        'output_b': {'room_id': 'MANUFACTURE', 'level': 2}, 'output_c': {'room_id': 'MANUFACTURE', 'level': 2},
        'dorm_a': {'room_id': 'DORMITORY', 'level': 1}, 'central': {'room_id': 'CONTROL', 'level': 2}}
    assert source.requirement_met('central', 'CONTROL', 2, placements)
    assert not source.requirement_met('central', 'CONTROL', 3, placements)
    placements['dorm_a']['level'] = 2
    assert source.requirement_met('central', 'CONTROL', 3, placements)


@pytest.mark.parametrize('change', ['new_type', 'changed_category'])
def test_unknown_room_or_changed_category_stays_unverified(change):
    values = complete_tables()
    if change == 'new_type':
        new = copy.deepcopy(values['building_data']['rooms']['MEETING'])
        new['id'] = 'FUTURE_ROOM'
        values['building_data']['rooms'][new['id']] = new
    else:
        values['building_data']['rooms']['POWER']['category'] = 'FUNCTION'
    with pytest.raises(DomainError) as failure:
        catalog(values).requirement_met('central', 'CONTROL', 2, {})
    assert failure.value.code == 'BUILDING_PREREQUISITE_UNVERIFIED' and failure.value.status == 501


def test_rule_is_explicit_and_returned_members_cannot_mutate_it():
    source = catalog(complete_tables())
    expected = {'schema': 'building-functional-rooms-v1', 'members': MEMBERS, 'excluded': EXCLUDED}
    assert source.functional_rule() == expected
    result = source.functional_rule()
    result['members'].append('CONTROL')
    result['excluded'].clear()
    assert source.functional_rule() == expected


def prepare(runtime, *, dorm=False, account_id=1):
    rooms = {'central': {'room_id': 'CONTROL', 'level': 1},
        'output_a': {'room_id': 'POWER', 'level': 1}, 'output_b': {'room_id': 'MANUFACTURE', 'level': 1}}
    if dorm:
        rooms['dorm_a'] = {'room_id': 'DORMITORY', 'level': 1}
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, account_id)
        building.prepare(ctx, list(runtime.construction_catalog.slot_ids), rooms,
            labor_value=50, reason='Authored control-upgrade QA, not natural initialization')


def test_building_a_dorm_unblocks_control_with_exact_charges_and_immutable_versions(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        before = rows(runtime)
        assert_rejected_unchanged(runtime, lambda: construct(runtime, 'central', 'CONTROL', 2), 409)
        with runtime.database.transaction(write=False) as session:
            old_definition = copy.deepcopy(session.get(m.NativeBuildingAccount, 1).definition)
        construct(runtime, 'dorm_a', 'DORMITORY')
        result = construct(runtime, 'central', 'CONTROL', 2, key='control-upgrade')
        with runtime.database.transaction(write=False) as session:
            versions = session.query(m.BuildingRoomVersion).order_by(m.BuildingRoomVersion.sequence).all()
            assert len(versions) == 5 and versions[-1].origin == 'UPGRADE'
            assert versions[-1].definition['functional_rule'] == {
                'schema': 'building-functional-rooms-v1', 'members': MEMBERS, 'excluded': EXCLUDED}
            assert versions[-1].definition['items'] == [{'id': 'material', 'type': 'MATERIAL', 'count': 2}]
            assert versions[-1].definition['labor'] == 6
            assert 'functional_rule' not in versions[0].definition
            assert result['room_version_id'] == versions[-1].id
            assert session.get(m.InventoryItem, (1, 'material')).count == 497
            base = session.get(m.NativeBuildingAccount, 1)
            assert base.labor_value == 41 and base.last_observed_at == NOW
            assert base.definition == old_definition
        after = rows(runtime)
        assert all(row in after['building_room_versions'] for row in before['building_room_versions'])
        assert construct(runtime, 'central', 'CONTROL', 2, key='control-upgrade') == result
        assert rows(runtime) == after
        assert_rejected_unchanged(runtime, lambda: construct(runtime, 'central', 'CONTROL', 2, key='other'), 409)
    finally:
        runtime.database.close()


def test_native_upgrade_delta_relogin_replay_and_cold_history_agree(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        with TestClient(create_game_app(runtime)) as client:
            old_user = runtime.sync(runtime._test_token)['user']
            body = {'roomSlotId': 'central', 'targetLevel': 2}
            response = client.post('/building/upgradeRoom', json=body,
                headers={'secret': runtime._test_token, 'seqnum': 'native-control'})
            assert response.status_code == 200
            user = runtime.sync(runtime._test_token)['user']
            assert apply(old_user, response.json()['playerDataDelta']) == user
            assert user['building']['roomSlots']['central']['level'] == 2
            with runtime.database.transaction() as session:
                token = accounts.login(session, runtime.settings, name='Doctor')['secret']
            before = rows(runtime)
            replay = client.post('/building/upgradeRoom', json=body,
                headers={'secret': token, 'seqnum': 'native-control'})
            assert replay.status_code == 200 and replay.json() == response.json() and rows(runtime) == before
        expected, before = state(runtime), rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        try:
            assert state(cold) == expected and rows(cold) == before
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_concurrent_control_upgrades_with_one_key_charge_once(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: construct(runtime, 'central', 'CONTROL', 2, key='parallel'), range(2)))
        assert results[0] == results[1]
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.InventoryItem, (1, 'material')).count == 498
            assert session.get(m.NativeBuildingAccount, 1).labor_value == 44
            assert session.query(m.BuildingRoomVersion).filter_by(origin='UPGRADE').count() == 1
    finally:
        runtime.database.close()


def test_upgrade_failure_after_debit_rolls_back_rule_version_and_all_rows(tmp_path, monkeypatch):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        original = Context.emit

        def emit(ctx, name, **payload):
            original(ctx, name, **payload)
            if name == building.STARTED:
                raise RuntimeError('Authored failure after control charge')

        before = rows(runtime)
        monkeypatch.setattr(Context, 'emit', emit)
        with pytest.raises(RuntimeError, match='Authored failure after control charge'):
            construct(runtime, 'central', 'CONTROL', 2)
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_changed_target_and_another_accounts_same_key_cannot_reuse_a_control_receipt(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        first = construct(runtime, 'central', 'CONTROL', 2, key='shared-control')
        assert_rejected_unchanged(runtime,
            lambda: construct(runtime, 'central', 'CONTROL', 3, key='shared-control'), 409)
        first_view = state(runtime)
        with runtime.database.transaction() as session:
            second = accounts.create_account(session, runtime.data, 'OtherControl')
            second_id = second.id
            Context(session, runtime.data, second_id).change_item('material', 500)
            runtime._test_token = accounts.login(session, runtime.settings, name=second.name)['secret']
        prepare(runtime, account_id=second_id)
        assert_rejected_unchanged(runtime,
            lambda: construct(runtime, 'central', 'CONTROL', 2, key='shared-control'), 409)
        construct(runtime, 'dorm_a', 'DORMITORY', key='other-dorm')
        second = construct(runtime, 'central', 'CONTROL', 2, key='shared-control')
        assert first['room_version_id'] != second['room_version_id'] and state(runtime) == first_view
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.InventoryItem, (1, 'material')).count == 498
            assert session.get(m.InventoryItem, (second_id, 'material')).count == 497
    finally:
        runtime.database.close()


@pytest.mark.parametrize('corruption', ['omit_rule', 'include_control', 'different_schema'])
def test_forged_rule_is_rejected_even_if_its_hash_and_event_payload_are_rewritten(tmp_path, corruption):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        result = construct(runtime, 'central', 'CONTROL', 2)
        with runtime.database.transaction() as session:
            version = session.get(m.BuildingRoomVersion, result['room_version_id'])
            definition = copy.deepcopy(version.definition)
            if corruption == 'omit_rule':
                del definition['functional_rule']
            elif corruption == 'include_control':
                definition['functional_rule']['members'].append('CONTROL')
            else:
                definition['functional_rule']['schema'] = 'unverified-v2'
            version.definition, version.definition_hash = definition, fingerprint(definition)
            for ident in (version.start_event_id, version.completion_event_id):
                event = session.get(m.DomainEvent, ident)
                event.payload = {**event.payload, 'definition_hash': version.definition_hash}
        before = rows(runtime)
        with pytest.raises(ValueError):
            building.preflight(runtime.data, runtime.settings.database_path)
        with pytest.raises(ValueError):
            Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        assert rows(runtime) == before
    finally:
        runtime.database.close()
