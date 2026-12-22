"""Stage-gated native base entry and persistent source authority, authored inputs."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import STAGE, command, qualify, start
from test_building_staffing import NOW
from test_social_shop import rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.building_morale_cursor import read as cursor_read
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def runtime(tmp_path):
    value = start(tmp_path)
    yield value
    value.database.close()


@pytest.fixture
def client(runtime):
    with TestClient(create_game_app(runtime)) as value:
        yield value


def full(client, runtime):
    response = client.post('/account/syncData', json={}, headers={'secret': runtime._test_token})
    assert response.status_code == 200
    return response.json()['user']


def post(client, runtime, path, body=None, key='base-entry'):
    return client.post('/building/' + path, json={} if body is None else body,
        headers={'secret': runtime._test_token, 'seqnum': key})


def test_unlocked_stage_without_pass_does_not_create_base_or_receipt(runtime, client):
    assert runtime.building_natural_catalog is not None
    qualify(runtime, stars=0, clears=0)
    full(client, runtime)
    before = rows(runtime)
    response = post(client, runtime, 'sync')
    assert response.status_code == 409 and rows(runtime) == before


def test_native_entry_builds_only_automatic_root_and_full_per_character_ap_in_one_delta(runtime, client):
    qualify(runtime)
    before = full(client, runtime)
    response = post(client, runtime, 'sync')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert set(after['building']['roomSlots']) == {'central'}
    assert after['building']['roomSlots']['central']['level'] == 1
    assert after['building']['status']['labor']['value'] == after['building']['status']['labor']['maxValue'] == 11
    assert after['building']['chars']['1']['ap'] == 86400
    frozen = rows(runtime)
    assert post(client, runtime, 'sync').json() == response.json() and rows(runtime) == frozen


def enter(client, runtime):
    qualify(runtime)
    full(client, runtime)
    response = post(client, runtime, 'sync')
    assert response.status_code == 200
    return full(client, runtime)


def at(runtime, seconds):
    command(runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), 'fixed_at', NOW + seconds))


def ap(runtime):
    def action(ctx):
        last, root = morale.history(ctx)
        _, frame = cursor_read(ctx, last, root)
        return {ident: value['ap'] for ident, value in frame['workers'].items()}
    return command(runtime, action)


@pytest.mark.parametrize(('stars', 'clears', 'stage'), [(1, 0, STAGE), (0, 1, STAGE), (3, 1, STAGE + '#f#')])
def test_entry_requires_the_exact_ordinary_pass_not_star_or_counter_or_challenge_alone(runtime, client, stars, clears, stage):
    qualify(runtime, stars=stars, clears=clears, stage=stage)
    full(client, runtime)
    frozen = rows(runtime)
    assert post(client, runtime, 'sync').status_code == 409 and rows(runtime) == frozen


def test_concurrent_entry_has_one_source_and_never_creates_duplicate_baseline(runtime, client):
    qualify(runtime)
    full(client, runtime)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: post(client, runtime, 'sync'), range(2)))
    assert [value.status_code for value in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingNaturalSource).count() == session.query(m.NativeBuildingAccount).count() == 1
        assert session.query(m.BuildingMoraleVersion).count() == 2


def test_new_entry_key_after_work_and_clearing_does_not_refill_ap_or_drones(runtime, client):
    enter(client, runtime)
    assert post(client, runtime, 'assignChar', {'roomSlotId': 'central', 'charInstIdList': [1]}, 'assign-root').status_code == 200
    at(runtime, 100)
    full(client, runtime)
    assert post(client, runtime, 'cleanRoomSlot', {'roomSlotId': 'lift_z'}, 'first-clear').status_code == 200
    before = full(client, runtime)
    assert before['building']['chars']['1']['ap'] < 86400
    assert before['building']['status']['labor']['value'] < before['building']['status']['labor']['maxValue']
    response = post(client, runtime, 'sync', key='new-entry')
    assert response.status_code == 200
    after = full(client, runtime)
    assert after['building']['chars']['1']['ap'] == before['building']['chars']['1']['ap']
    assert after['building']['status']['labor'] == before['building']['status']['labor']


def test_elevator_and_corridor_clearing_keep_physical_versions_without_ap_facilities(runtime, client):
    enter(client, runtime)
    command(runtime, lambda ctx: ctx.change_item('material', 20))  # Explicit clearing-resource precondition.
    before = full(client, runtime)
    for slot in ('lift_z', 'lift_a', 'hall_a'):
        response = post(client, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'traffic-' + slot)
        assert response.status_code == 200
        after = full(client, runtime)
        assert apply(before, response.json()['playerDataDelta']) == after
        before = after
    assert before['building']['roomSlots']['lift_z']['roomId'] == 'ELEVATOR'
    assert before['building']['roomSlots']['hall_a']['roomId'] == 'CORRIDOR'
    assert 'ELEVATOR' not in before['building']['rooms'] and 'CORRIDOR' not in before['building']['rooms']
    def check(ctx):
        last, root = morale.history(ctx)
        assert set(root['rooms']) == {'central'}
        assert len(ctx.rows(m.BuildingRoomVersion)) == 4
        assert last.definition['bindings']['room_cut'] == 4
    command(runtime, check)


def test_first_owned_member_gets_matched_maximum_once_without_resetting_working_members(runtime, client):
    enter(client, runtime)
    post(client, runtime, 'assignChar', {'roomSlotId': 'central', 'charInstIdList': [1]}, 'work')
    at(runtime, 100)
    before = full(client, runtime)

    def gain(ctx):
        ctx.acquire_operator('char_staff_third')
        return {}

    response = runtime.mutate(runtime._test_token, None, 'new-member', 'authored-acquisition',
        {'char': 'char_staff_third'}, gain, account_scoped=True)
    after = full(client, runtime)
    assert apply(before, response['playerDataDelta']) == after
    assert after['building']['chars']['3']['ap'] == 43200
    assert after['building']['chars']['1']['ap'] == before['building']['chars']['1']['ap']
    assert post(client, runtime, 'assignChar', {'roomSlotId': 'central', 'charInstIdList': [3]}, 'work-new').status_code == 200
    at(runtime, 200)
    full(client, runtime)
    low = ap(runtime)['3']
    assert low < 43200
    runtime.mutate(runtime._test_token, None, 'duplicate-member', 'authored-acquisition',
        {'char': 'char_staff_third'}, gain, account_scoped=True)
    assert ap(runtime)['3'] == low
    with runtime.database.transaction(write=False) as session:
        grants = [row for row in session.query(m.BuildingMoraleVersion).all() if 'natural_ap' in row.definition['command']]
        assert len(grants) == 1 and grants[0].definition['command']['natural_ap']['members'] == ['3']


def test_existing_prepared_base_remains_opted_out_even_when_normal_gate_is_passed(runtime, client):
    def prepare(ctx):
        construction.prepare(ctx, ['central'], {'central': {'room_id': 'CONTROL', 'level': 1}},
            labor_value=0, reason='Existing explicit baseline must not become a natural source')
        morale.prepare(ctx, {'1': 17, '2': 19}, {'central': 'WORKING'}, reason='Old explicit nondefault AP')
        manufacture.adopt(ctx, reason='Old explicit joint version')
    command(runtime, prepare)
    qualify(runtime)
    full(client, runtime)
    assert post(client, runtime, 'sync').status_code == 200
    assert ap(runtime) == {'1': 17, '2': 19}
    assert command(runtime, lambda ctx: ctx.session.get(m.BuildingNaturalSource, 1)) is None


def test_normal_build_and_manufacture_trade_routes_need_no_gm_adoption_after_entry(runtime, client):
    enter(client, runtime)
    command(runtime, lambda ctx: ctx.change_item('material', 40))  # Authored construction-resource precondition only.
    full(client, runtime)
    for slot in ('lift_z', 'lift_a', 'output_a'):
        assert post(client, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'clear-' + slot).status_code == 200
    assert post(client, runtime, 'buildRoom', {'roomSlotId': 'output_a', 'roomId': 'POWER'}, 'build-power').status_code == 200
    for slot, kind in [('output_b', 'MANUFACTURE'), ('output_new', 'TRADING')]:
        assert post(client, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'clear-' + slot).status_code == 200
        assert post(client, runtime, 'buildRoom', {'roomSlotId': slot, 'roomId': kind}, 'build-' + slot).status_code == 200
    for slot, ident in [('output_b', 1), ('output_new', 2)]:
        assert post(client, runtime, 'assignChar', {'roomSlotId': slot, 'charInstIdList': [ident]}, 'assign-' + slot).status_code == 200
    assert post(client, runtime, 'changeManufactureSolution',
        {'roomSlotId': 'output_b', 'targetFormulaId': 'made-gold', 'solutionCount': 3}, 'plan-gold').status_code == 200
    at(runtime, 20000)
    before = full(client, runtime)
    assert len(before['building']['rooms']['TRADING']['output_new']['stock']) == 2
    assert post(client, runtime, 'settleManufacture', {'roomSlotIdList': ['output_b'], 'supplement': 0}, 'collect-gold').status_code == 200
    before = full(client, runtime)
    assert before['inventory']['gold'] == 2
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_new', 'orderId': 1}, 'deliver')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['inventory'].get('gold', 0) == 0
