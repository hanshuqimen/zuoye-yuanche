"""Authored original-URL transactions; native rendering is a separate acceptance gate."""
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_building_trading_persistence import change_room
from test_social_shop import rows
from trading_persistence_fixture import adopt, clock, command, make_runtime, read
from trading_persistence_fixture import tables as authored_tables

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_manufacture_labor as labor
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.building_trading import WIRE_POLICY
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    value = make_runtime(tmp_path)
    yield value
    value.database.close()


@pytest.fixture
def client(runtime):
    with TestClient(create_game_app(runtime)) as value:
        yield value


def full(client, runtime, token=None):
    response = client.post('/account/syncData', json={}, headers={'secret': token or runtime._test_token})
    assert response.status_code == 200
    return response.json()['user']


def post(client, runtime, path, body, key, token=None):
    return client.post('/building/' + path, json=body,
        headers={'secret': token or runtime._test_token, 'seqnum': key})


def node(user, slot='output_c'):
    return user['building']['rooms']['TRADING'][slot]


def test_full_sync_projects_exact_trade_fields_and_remaining_work_without_private_choice_state(runtime, client):
    adopt(runtime)
    user = full(client, runtime)
    current = node(user)
    assert set(current) == {'buff', 'state', 'lastUpdateTime', 'strategy', 'stockLimit', 'apCost',
                            'stock', 'next', 'display', 'presetQueue'}
    assert current['next'] == {'order': 1, 'processPoint': 8640.0, 'speed': 1.01, 'maxPoint': 8640}
    assert current['stock'] == [] and current['stockLimit'] == 2 and current['state'] == 1
    assert current['buff'] == {'speed': 0.01, 'limit': 0}
    assert current['display'] == {'baseBuff': -10, 'buff': 0} and current['apCost'] == -10
    encoded = json.dumps(current)
    assert not any(key in encoded for key in ('choices', 'seed', 'catalog_hash', 'manufacture'))
    assert WIRE_POLICY['native_consumption_verified'] is False
    frozen = rows(runtime)
    assert full(client, runtime) == user and rows(runtime) == frozen


def test_original_delivery_route_consumes_stock_and_inventory_in_one_full_delta(runtime, client):
    adopt(runtime)
    clock(runtime, 20000)
    before = full(client, runtime)
    order = node(before)['stock'][0]
    assert order == {'instId': 1, 'type': 'O_GOLD', 'delivery': [{'id': 'gold', 'type': 'MATERIAL', 'count': 2}],
        'gain': {'id': '4001', 'type': 'GOLD', 'count': 1000}, 'buff': [], 'extraCost': False,
        'specGoldTag': {'activated': False, 'from': ''}}
    balance = read(runtime)['balances']
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': order['instId']}, 'deliver-one')
    assert response.status_code == 200 and response.json()['result'] == 0
    assert set(response.json()) - {'result', 'revision', 'ts'} == {'playerDataDelta'}
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert read(runtime)['balances']['gold'] == balance['gold'] - 2
    assert read(runtime)['balances']['4001'] == balance['4001'] + 1000
    assert [order['instId'] for order in node(after)['stock']] == [2]
    assert node(after)['next']['order'] == 3


def test_delivery_receipt_survives_relogin_and_never_reapplies_old_delta_or_inventory(runtime, client):
    adopt(runtime)
    clock(runtime, 20000)
    full(client, runtime)
    body = {'slotId': 'output_c', 'orderId': 1}
    response = post(client, runtime, 'deliveryOrder', body, 'cross-login')
    assert response.status_code == 200
    command(runtime, lambda ctx: setattr(runtime, '_test_token',
        accounts.login(ctx.session, runtime.settings, name='Doctor')['secret']))
    clock(runtime, 20001)
    frozen = rows(runtime)
    replay = post(client, runtime, 'deliveryOrder', body, 'cross-login')
    assert replay.status_code == 200 and replay.json() == response.json()
    assert rows(runtime) == frozen
    conflict = post(client, runtime, 'deliveryOrder', {**body, 'orderId': 2}, 'cross-login')
    assert conflict.status_code == 409 and rows(runtime) == frozen


def test_delete_route_preserves_wallet_and_cannot_reuse_a_removed_order(runtime, client):
    adopt(runtime)
    clock(runtime, 20000)
    before = full(client, runtime)
    balance = read(runtime)['balances']
    body = {'slotId': 'output_c', 'orderId': 1}
    response = post(client, runtime, 'deleteOrder', body, 'delete')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert read(runtime)['balances'] == balance
    assert [row['instId'] for row in node(after)['stock']] == [2] and node(after)['next']['order'] == 3
    frozen = rows(runtime)
    assert post(client, runtime, 'deleteOrder', body, 'delete').json() == response.json()
    assert rows(runtime) == frozen
    assert post(client, runtime, 'deleteOrder', body, 'delete-again').status_code == 404
    assert rows(runtime) == frozen


def test_strategy_route_keeps_current_order_then_projects_shard_order_and_orundum(runtime, client):
    adopt(runtime)
    change_room(runtime, 'output_c', level=3)
    before = full(client, runtime)
    pending = node(before)['next']
    response = post(client, runtime, 'changeStrategy', {'slotId': 'output_c', 'strategy': 'O_DIAMOND'}, 'strategy')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['strategy'] == 'O_DIAMOND' and node(after)['next'] == pending
    clock(runtime, 20000)
    current = full(client, runtime)
    assert [row['type'] for row in node(current)['stock']] == ['O_GOLD', 'O_DIAMOND']
    shard = node(current)['stock'][1]
    assert shard['delivery'] == [{'id': 'shard', 'type': 'MATERIAL', 'count': 2}]
    assert shard['gain'] == {'id': '4003', 'type': 'DIAMOND_SHD', 'count': 20}
    balance = read(runtime)['balances']
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 2}, 'deliver-shards')
    assert response.status_code == 200
    assert apply(current, response.json()['playerDataDelta']) == full(client, runtime)
    assert read(runtime)['balances']['4003'] == balance['4003'] + 20
    assert read(runtime)['balances']['shard'] == balance['shard'] - 2


def test_batch_response_lists_actual_gains_and_retries_do_not_change_frozen_selection(runtime, client):
    change_room(runtime, 'output_new', assign=3)
    command(runtime, lambda ctx: trading.adopt(ctx,
        {slot: {'strategy': 'O_GOLD', 'enabled': True} for slot in ('output_c', 'output_new')}, reason='Authored HTTP two stations'))
    clock(runtime, 20000)
    command(runtime, lambda ctx: ctx.change_item('gold', 5 - ctx.balance('gold')))
    before = full(client, runtime)
    body = {'slotList': ['output_new', 'output_c']}
    response = post(client, runtime, 'deliveryBatchOrder', body, 'batch')
    assert response.status_code == 200 and response.json()['delivered'] == {
        'output_new': [{'id': '4001', 'type': 'GOLD', 'count': 1000}] * 2}
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert len(node(after)['stock']) == 2 and node(after, 'output_new')['stock'] == []
    assert read(runtime)['balances']['gold'] == 1
    frozen = rows(runtime)
    assert post(client, runtime, 'deliveryBatchOrder', body, 'batch').json() == response.json()
    assert rows(runtime) == frozen
    balance, versions = read(runtime)['balances'], read(runtime)['versions']
    empty = post(client, runtime, 'deliveryBatchOrder', body, 'batch-no-payable')
    assert empty.status_code == 200 and empty.json()['delivered'] == {}
    assert read(runtime)['balances'] == balance and read(runtime)['versions'] == versions


def test_acceleration_delta_uses_remaining_points_and_spends_shared_drones_without_reward(runtime, client):
    adopt(runtime)
    before = full(client, runtime)
    initial = read(runtime)
    response = post(client, runtime, 'accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 1}, 'accelerate')
    assert response.status_code == 200 and response.json()['result'] == 0
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['next'] == {'order': 1, 'processPoint': 8460.0, 'speed': 1.01, 'maxPoint': 8640}
    state = read(runtime)
    assert state['balances'] == initial['balances'] and state['labor'][0] == initial['labor'][0] - 1
    assert state['observed_at'] == initial['observed_at'] and state['frame']['workers'] == initial['frame']['workers']


def test_concurrent_same_key_drone_requests_spend_once_and_changed_cost_is_a_conflict(runtime, client):
    adopt(runtime)
    full(client, runtime)
    initial = read(runtime)
    body = {'slotId': 'output_c', 'orderId': 1, 'cost': 1}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: post(client, runtime, 'accelerateOrder', body, 'concurrent-drone'), range(2)))
    assert [response.status_code for response in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    assert read(runtime)['labor'][0] == initial['labor'][0] - 1
    assert len(read(runtime)['labor_events']) == 1
    frozen = rows(runtime)
    assert post(client, runtime, 'accelerateOrder', {**body, 'cost': 2}, 'concurrent-drone').status_code == 409
    assert rows(runtime) == frozen
    assert post(client, runtime, 'accelerateOrder', body, 'distinct-drone').status_code == 200
    assert read(runtime)['labor'][0] == initial['labor'][0] - 2 and len(read(runtime)['labor_events']) == 2


def test_acceleration_completion_keeps_reward_in_stock_until_a_separate_delivery(runtime, client):
    adopt(runtime)
    before = full(client, runtime)
    balance = read(runtime)['balances']
    response = post(client, runtime, 'accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 48}, 'finish-order')
    assert response.status_code == 200 and response.json()['result'] == 0
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert len(node(after)['stock']) == 1 and node(after)['stock'][0]['instId'] == 1
    assert node(after)['next']['order'] == 2 and read(runtime)['balances'] == balance
    assert post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 1}, 'deliver-finished').status_code == 200
    assert read(runtime)['balances']['4001'] == balance['4001'] + 1000


@pytest.mark.parametrize(('path', 'body', 'status'), [
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': True}, 422),
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': 1.0}, 422),
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': '1'}, 422),
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': 0}, 422),
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': 9_223_372_036_854_775_808}, 422),
    ('deliveryOrder', {'slotId': 1, 'orderId': 1}, 422),
    ('deliveryOrder', {'slotId': 'output_c', 'orderId': 1, 'reward': 1000}, 422),
    ('changeStrategy', {'slotId': 'output_c', 'strategy': 'O_COMPOUND'}, 422),
    ('changeStrategy', {'slotId': 'output_c', 'strategy': 'O_DIAMOND'}, 409),
    ('deliveryBatchOrder', {'slotList': []}, 422),
    ('deliveryBatchOrder', {'slotList': ['output_c', 'output_c']}, 409),
    ('deliveryBatchOrder', {'slotList': ['foreign-room']}, 404),
    ('accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': True}, 422),
    ('accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 0}, 422),
    ('accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 1.5}, 422),
    ('accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 100000}, 409),
])
def test_bad_wire_requests_never_write_observation_inventory_or_receipts(runtime, client, path, body, status):
    adopt(runtime)
    full(client, runtime)
    clock(runtime, 1)
    frozen = rows(runtime)
    response = post(client, runtime, path, body, 'bad-trading-request')
    assert response.status_code == status and rows(runtime) == frozen


@pytest.mark.parametrize('mode', ['materials', 'reward-overflow'])
def test_delivery_wallet_failure_rolls_back_new_observation_and_receipt(runtime, client, mode):
    adopt(runtime)
    clock(runtime, 20000)
    full(client, runtime)
    if mode == 'materials':
        command(runtime, lambda ctx: ctx.change_item('gold', -ctx.balance('gold')))
        expected = 409
    else:
        command(runtime, lambda ctx: ctx.change_item('4001', 2_000_000_000 - ctx.balance('4001')))
        expected = 400
    full(client, runtime)
    clock(runtime, 20001)
    frozen = rows(runtime)
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 1}, 'wallet-failure')
    assert response.status_code == expected and rows(runtime) == frozen


def test_legacy_and_foreign_accounts_cannot_adopt_or_spend_another_players_trade_state(runtime, client):
    full(client, runtime)
    frozen = rows(runtime)
    body = {'slotId': 'output_c', 'orderId': 1, 'cost': 1}
    assert post(client, runtime, 'accelerateOrder', body, 'no-adoption').status_code == 409
    assert rows(runtime) == frozen
    adopt(runtime)

    def account(ctx):
        accounts.create_account(ctx.session, runtime.data, 'Foreign Trade QA')
        return accounts.login(ctx.session, runtime.settings, name='Foreign Trade QA')['secret']

    token = command(runtime, account)
    frozen = rows(runtime)
    assert post(client, runtime, 'accelerateOrder', body, 'foreign-key', token).status_code == 409
    assert rows(runtime) == frozen


def test_drone_event_fault_rolls_back_queue_wallet_and_receipt_then_same_key_can_succeed(runtime, client, monkeypatch):
    adopt(runtime)
    full(client, runtime)
    frozen, initial = rows(runtime), read(runtime)
    original = Context.emit

    def fail(self, event_type, *args, **kwargs):
        if event_type == labor.TRADING_USED:
            raise RuntimeError('Authored HTTP trading journal fault')
        return original(self, event_type, *args, **kwargs)

    monkeypatch.setattr(Context, 'emit', fail)
    body = {'slotId': 'output_c', 'orderId': 1, 'cost': 1}
    with pytest.raises(RuntimeError, match='journal fault'):
        post(client, runtime, 'accelerateOrder', body, 'failed-before-receipt')
    assert rows(runtime) == frozen
    monkeypatch.setattr(Context, 'emit', original)
    assert post(client, runtime, 'accelerateOrder', body, 'failed-before-receipt').status_code == 200
    assert read(runtime)['labor'][0] == initial['labor'][0] - 1


def test_paused_and_unmanned_trade_projection_freezes_remaining_work_and_does_not_generate(runtime, client):
    adopt(runtime, enabled=False)
    before = full(client, runtime)
    assert node(before)['next'] is None and node(before)['state'] == 0
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'WORKING'}))
    full(client, runtime)
    clock(runtime, 100)
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'STOPPED'}))
    stopped = node(full(client, runtime))
    assert stopped['next']['speed'] == 0.0 and stopped['apCost'] == 0
    clock(runtime, 1000)
    current = node(full(client, runtime))
    assert current['next'] == stopped['next'] and current['stock'] == []
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'WORKING'}))
    before = full(client, runtime)
    response = post(client, runtime, 'assignChar', {'roomSlotId': 'output_c', 'charInstIdList': []}, 'unman-trade')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['next']['speed'] == 0.0 and node(after)['state'] == 0
    clock(runtime, 2000)
    assert node(full(client, runtime))['next'] == node(after)['next']


def test_admin_adoption_and_station_initialization_require_login_csrf_and_audit_once(runtime, client):
    change_room(runtime, 'output_new', assign=3)
    path = '/api/accounts/1/construction/trading/adopt'
    payload = {'stations': {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, 'reason': 'Explicit authored wire QA'}
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        frozen = rows(runtime)
        assert admin.post(path, json=payload).status_code == 401 and rows(runtime) == frozen
        csrf = admin.get('/api/session').json()['csrf']
        assert admin.post(path, json=payload).status_code == 403 and rows(runtime) == frozen
        headers = {'x-csrf-token': csrf}
        response = admin.post(path, json=payload, headers=headers)
        assert response.status_code == 200 and response.json()['trading']['adopted'] is True
        assert response.json()['trading']['nativeProtocolAvailable'] is True
        current = full(client, runtime)
        assert node(current)['next']['order'] == 1 and node(current, 'output_new')['next'] is None
        frozen = rows(runtime)
        assert post(client, runtime, 'deliveryBatchOrder', {'slotList': ['output_new']}, 'uninitialized').status_code == 409
        assert rows(runtime) == frozen
        initialize = '/api/accounts/1/construction/trading/output_new/initialize'
        declaration = {'strategy': 'O_GOLD', 'enabled': True, 'reason': 'Explicit second station'}
        assert admin.post(initialize, json=declaration, headers=headers).status_code == 200
        assert node(full(client, runtime), 'output_new')['next']['order'] == 1
        frozen = rows(runtime)
        assert admin.post(initialize, json=declaration, headers=headers).status_code == 409
        assert rows(runtime) == frozen
        assert admin.get('/api/accounts/1').json()['trading']['adopted'] is True
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(account_id=1, action='adopt-trading-joint').count() == 1
        assert session.query(m.AuditLog).filter_by(account_id=1, action='initialize-trading-station').count() == 1


def test_cold_and_new_local_sql_copy_keep_full_user_and_the_account_receipt(runtime, client, tmp_path):
    adopt(runtime)
    full(client, runtime)
    body = {'slotId': 'output_c', 'orderId': 1, 'cost': 1}
    reply = post(client, runtime, 'accelerateOrder', body, 'persistent-drone-receipt')
    assert reply.status_code == 200
    clock(runtime, 20000)
    full(client, runtime)
    assert post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 1}, 'persistent-delivery').status_code == 200
    expected, frozen = full(client, runtime), rows(runtime)
    token = runtime._test_token
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    try:
        with TestClient(create_game_app(cold)) as value:
            assert full(value, cold, token) == expected
            assert post(value, cold, 'accelerateOrder', body, 'persistent-drone-receipt', token).json() == reply.json()
        assert rows(cold) == frozen
    finally:
        cold.database.close()
    directory = tmp_path / 'new-local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / runtime.settings.database_path.name) as destination:
            source.backup(destination)
    accepted = AcceptedDataSnapshot(target, runtime._trading_reference.reference, expected_hash=runtime.settings.gamedata_hash)
    local = Runtime(runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    try:
        with TestClient(create_game_app(local)) as value:
            assert full(value, local, token) == expected
            assert post(value, local, 'accelerateOrder', body, 'persistent-drone-receipt', token).json() == reply.json()
        assert rows(local) == frozen
    finally:
        local.database.close()


def test_int64_order_reference_reaches_domain_lookup_without_truncation_or_new_receipt(runtime, client):
    adopt(runtime)
    full(client, runtime)
    frozen = rows(runtime)
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 2**40}, 'wide-order-id')
    assert response.status_code == 404 and rows(runtime) == frozen


def test_v3_manufacture_eta_remains_exact_across_trade_full_and_worker_fatigue_without_resampling(tmp_path):
    values = authored_tables()
    values['building_data']['manufactFormulas']['free']['costPoint'] = 20000
    runtime = make_runtime(tmp_path, values=values)
    try:
        adopt(runtime)
        command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 5))
        with TestClient(create_game_app(runtime)) as client:
            initial = full(client, runtime)
            building = initial['building']['rooms']['MANUFACTURE']['output_b']
            assert building['completeWorkTime'] - building['lastUpdateTime'] == 59996
            assert read(runtime)['production']['stations']['output_c']['choices']['draws'] == 1
            frozen = rows(runtime)
            assert full(client, runtime) == initial and rows(runtime) == frozen
            clock(runtime, 59995)
            before_end = full(client, runtime)
            assert before_end['building']['rooms']['MANUFACTURE']['output_b']['state'] == 1
            assert len(node(before_end)['stock']) == 2 and node(before_end)['next'] is None
            clock(runtime, 59996)
            after_end = full(client, runtime)
            stopped = after_end['building']['rooms']['MANUFACTURE']['output_b']
            assert stopped['state'] == 0 and stopped['outputSolutionCnt'] == 3
            assert stopped['remainSolutionCnt'] == 2 and stopped['completeWorkTime'] == -1
            assert read(runtime)['production']['stations']['output_c']['choices']['draws'] == 2
    finally:
        runtime.database.close()


def test_admin_audit_failure_rolls_back_trade_source_revision_and_observation(runtime):
    path = '/api/accounts/1/construction/trading/adopt'
    payload = {'stations': {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, 'reason': 'Authored audit fault'}
    def fail(mapper, connection, target):
        if target.action == 'adopt-trading-joint':
            raise RuntimeError('Authored trade adoption audit failure')

    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        csrf = admin.get('/api/session').json()['csrf']
        frozen = rows(runtime)
        event.listen(m.AuditLog, 'before_insert', fail)
        try:
            with pytest.raises(RuntimeError, match='adoption audit failure'):
                admin.post(path, json=payload, headers={'x-csrf-token': csrf})
        finally:
            event.remove(m.AuditLog, 'before_insert', fail)
        assert rows(runtime) == frozen
        assert admin.post(path, json=payload, headers={'x-csrf-token': csrf}).status_code == 200
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(account_id=1, action='adopt-trading-joint').count() == 1


def test_delivery_delta_includes_elapsed_orders_and_ap_without_intermediate_full_sync(runtime, client):
    adopt(runtime)
    previous = full(client, runtime)
    clock(runtime, 20000)
    response = post(client, runtime, 'deliveryOrder', {'slotId': 'output_c', 'orderId': 1}, 'elapsed-delivery')
    assert response.status_code == 200
    current = full(client, runtime)
    assert apply(previous, response.json()['playerDataDelta']) == current
    assert [order['instId'] for order in node(current)['stock']] == [2]
    assert node(current)['next']['order'] == 3
    assert read(runtime)['production']['stations']['output_c']['choices']['draws'] == 3
