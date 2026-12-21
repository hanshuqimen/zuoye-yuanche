"""Original URL HTTP contracts; wire policies and native acceptance remain distinct."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_building_base_simulation import frame as joint_frame
from test_building_base_simulation import rules as joint_rules
from test_building_manufacture_math import inputs
from test_building_manufacture_persistence import adopt, clock, read
from test_building_manufacture_persistence import runtime as runtime
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.building_manufacture import WIRE_POLICY, _deadlines
from terralocal.server.protocol.building_state import empty_node
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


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


def plan_body(formula='costed', count=2):
    return {'roomSlotId': 'output_b', 'targetFormulaId': formula, 'solutionCount': count}


def settle_body(supplement=0):
    return {'roomSlotIdList': ['output_b'], 'supplement': supplement}


def test_original_change_route_emits_exact_manufacture_fields_and_full_delta(runtime, client):
    adopt(runtime)
    before = full(client, runtime)
    response = post(client, runtime, 'changeManufactureSolution', plan_body(), 'manufacture-plan')
    assert response.status_code == 200 and response.json()['change'] is True
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    node = after['building']['rooms']['MANUFACTURE']['output_b']
    assert set(node) == {'buff', 'state', 'formulaId', 'remainSolutionCnt', 'outputSolutionCnt', 'lastUpdateTime',
        'processPoint', 'saveTime', 'completeWorkTime', 'capacity', 'apCost', 'display', 'presetQueue'}
    assert node['formulaId'] == 'costed' and node['remainSolutionCnt'] == 2 and node['outputSolutionCnt'] == 0
    assert node['capacity'] == 16 and node['state'] == 1 and node['buff'] == {'speed': 0.01, 'capacity': 0}
    assert node['completeWorkTime'] == node['lastUpdateTime'] + 20
    assert node['display'] == {'baseBuff': -10, 'buff': 0} and node['apCost'] == -10
    assert type(node['processPoint']) is float and type(node['saveTime']) is int
    assert WIRE_POLICY['native_consumption_verified'] is False


def test_explicit_admin_adoption_requires_login_csrf_and_audits_once(runtime):
    path = '/api/accounts/1/construction/manufacture/adopt'
    payload = {'reason': 'Explicit empty joint adoption for original URL QA, not natural initialization'}
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        before = rows(runtime)
        assert admin.post(path, json=payload).status_code == 401 and rows(runtime) == before
        csrf = admin.get('/api/session').json()['csrf']
        assert admin.post(path, json=payload).status_code == 403 and rows(runtime) == before
        response = admin.post(path, json=payload, headers={'x-csrf-token': csrf})
        assert response.status_code == 200 and response.json()['manufacture']['nativeProtocolAvailable'] is True
        assert response.json()['manufacture']['nativeAcceptanceVerified'] is False
        adopted = rows(runtime)
        assert admin.post(path, json=payload, headers={'x-csrf-token': csrf}).status_code == 409
        assert rows(runtime) == adopted
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(account_id=1, action='adopt-manufacture-joint').count() == 1


def test_settlement_grants_only_completed_output_and_retries_do_not_observe_again(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(), 'setup').status_code == 200
    clock(runtime, 10)
    before = full(client, runtime)
    state = before['building']['rooms']['MANUFACTURE']['output_b']
    assert state['outputSolutionCnt'] == 1 and state['remainSolutionCnt'] == 1 and state['processPoint'] == 0.1
    response = post(client, runtime, 'settleManufacture', settle_body(), 'collect')
    assert response.status_code == 200 and response.json()['supplement'] == 0
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['inventory'].get('output', 0) == before['inventory'].get('output', 0) + 2
    assert after['building']['rooms']['MANUFACTURE']['output_b']['processPoint'] == 0.1
    clock(runtime, 11)
    stored = rows(runtime)
    replay = post(client, runtime, 'settleManufacture', settle_body(), 'collect')
    assert replay.status_code == 200 and replay.json() == response.json() and rows(runtime) == stored


def test_cancel_empty_formula_collects_output_refunds_unused_inputs_and_is_retry_safe(runtime, client):
    adopt(runtime)
    baseline = read(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(count=4), 'reserve').status_code == 200
    clock(runtime, 10)
    before = full(client, runtime)
    response = post(client, runtime, 'changeManufactureSolution', plan_body('', 0), 'cancel')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == after
    node = after['building']['rooms']['MANUFACTURE']['output_b']
    assert node['formulaId'] == '' and node['state'] == 0 and node['completeWorkTime'] == -1
    assert read(runtime)['balances']['input'] == baseline['balances']['input'] - 2
    assert read(runtime)['balances']['currency'] == baseline['balances']['currency'] - 7
    assert read(runtime)['balances']['output'] == baseline['balances']['output'] + 2
    stored = rows(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body('', 0), 'cancel').json() == response.json()
    assert rows(runtime) == stored


def test_free_replenishment_acknowledges_flag_and_paid_recipe_never_reserves_it(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body('free', 2), 'free').status_code == 200
    clock(runtime, 20)
    before = full(client, runtime)
    reply = post(client, runtime, 'settleManufacture', settle_body(1), 'free-refill')
    assert reply.status_code == 200 and reply.json()['supplement'] == 1
    after = full(client, runtime)
    assert apply(before, reply.json()['playerDataDelta']) == after
    assert after['building']['rooms']['MANUFACTURE']['output_b']['remainSolutionCnt'] == 99
    assert post(client, runtime, 'changeManufactureSolution', plan_body('costed', 1), 'paid').status_code == 200
    clock(runtime, 40)
    assert post(client, runtime, 'settleManufacture', settle_body(1), 'paid-no-refill').status_code == 200
    assert full(client, runtime)['building']['rooms']['MANUFACTURE']['output_b']['remainSolutionCnt'] == 0


def test_full_warehouse_sync_has_stopped_rate_finite_capacity_and_no_uncollected_inventory(runtime, client):
    adopt(runtime)
    baseline = full(client, runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body('free', 99), 'full-factory').status_code == 200
    clock(runtime, 100)
    current = full(client, runtime)
    node = current['building']['rooms']['MANUFACTURE']['output_b']
    assert node['state'] == 0 and node['capacity'] == 16 and node['outputSolutionCnt'] == 3
    assert node['remainSolutionCnt'] == 96 and node['completeWorkTime'] == -1 and node['apCost'] == 0
    assert current['inventory'].get('alternate', 0) == baseline['inventory'].get('alternate', 0)
    assert current['building']['chars']['1']['changeScale'] == 0
    assert node['display'] == {'baseBuff': 0, 'buff': 0}


def test_receipt_is_account_scoped_across_new_login_without_restarting_plan(runtime, client):
    adopt(runtime)
    first = post(client, runtime, 'changeManufactureSolution', plan_body(), 'across-login')
    assert first.status_code == 200
    clock(runtime, 10)
    with runtime.database.transaction() as session:
        token = accounts.login(session, runtime.settings, name='Doctor')['secret']
    before = rows(runtime)
    replay = post(client, runtime, 'changeManufactureSolution', plan_body(), 'across-login', token=token)
    assert replay.status_code == 200 and replay.json() == first.json() and rows(runtime) == before


def test_concurrent_duplicate_plan_charges_one_reservation_and_creates_one_receipt(runtime, client):
    adopt(runtime)
    baseline = read(runtime)
    with runtime.database.transaction(write=False) as session:
        count = session.query(m.Receipt).filter_by(account_id=1).count()
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(client, runtime, 'changeManufactureSolution', plan_body(), 'concurrent'), range(2)))
    assert all(reply.status_code == 200 for reply in replies) and replies[0].json() == replies[1].json()
    final = read(runtime)
    assert final['balances']['input'] == baseline['balances']['input'] - 4
    assert final['versions'] == baseline['versions'] + 1
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Receipt).filter_by(account_id=1).count() == count + 1


def test_same_receipt_key_with_different_plan_is_rejected_without_any_writes(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(), 'identity').status_code == 200
    before = rows(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(count=3), 'identity').status_code == 409
    assert rows(runtime) == before


@pytest.mark.parametrize(('path', 'body', 'status'), [
    ('changeManufactureSolution', plan_body(count=True), 422),
    ('changeManufactureSolution', plan_body(count=1.0), 422),
    ('changeManufactureSolution', plan_body(count=-1), 422),
    ('changeManufactureSolution', plan_body(count=100), 422),
    ('changeManufactureSolution', plan_body(formula=1), 422),
    ('changeManufactureSolution', plan_body(formula=''), 409),
    ('changeManufactureSolution', {**plan_body(), 'capacity': 999}, 422),
    ('changeManufactureSolution', {**plan_body(), 'roomSlotId': 'foreign'}, 404),
    ('settleManufacture', settle_body(True), 422),
    ('settleManufacture', settle_body(1.0), 422),
    ('settleManufacture', settle_body(2), 422),
    ('settleManufacture', {'roomSlotIdList': [], 'supplement': 0}, 422),
    ('settleManufacture', {'roomSlotIdList': ['output_b', 'output_b'], 'supplement': 0}, 409),
    ('settleManufacture', {'roomSlotIdList': ['foreign'], 'supplement': 0}, 404),
])
def test_bad_native_requests_preserve_every_row_and_do_not_issue_receipts(runtime, client, path, body, status):
    adopt(runtime)
    before = rows(runtime)
    reply = post(client, runtime, path, copy.deepcopy(body), 'bad-native')
    assert reply.status_code == status and rows(runtime) == before


def test_legacy_account_is_not_implicitly_adopted_by_plan_request(runtime, client):
    before = rows(runtime)
    reply = post(client, runtime, 'changeManufactureSolution', plan_body(), 'legacy-plan')
    assert reply.status_code == 409 and rows(runtime) == before
    assert read(runtime)['production'] is None


def test_other_account_cannot_modify_this_factory_through_shared_slot_identifier(runtime, client):
    adopt(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, 'OtherFactoryDoctor')
        token = accounts.login(session, runtime.settings, name='OtherFactoryDoctor')['secret']
    before = rows(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(), 'other-account', token=token).status_code == 409
    assert rows(runtime) == before


def test_rewound_clock_cannot_start_or_collect_a_second_timeline(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(), 'before-clock').status_code == 200
    clock(runtime, 10)
    full(client, runtime)
    clock(runtime, 5)
    before = rows(runtime)
    assert post(client, runtime, 'settleManufacture', settle_body(), 'rewound').status_code == 409
    assert rows(runtime) == before


def test_cold_restart_replays_cancel_receipt_and_exact_full_user_view(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(count=4), 'before-cancel').status_code == 200
    clock(runtime, 10)
    cancelled = post(client, runtime, 'changeManufactureSolution', plan_body('', 0), 'cancel-cold')
    assert cancelled.status_code == 200
    expected = full(client, runtime)
    stored = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    try:
        with TestClient(create_game_app(cold)) as new_client:
            assert full(new_client, runtime) == expected
            replay = post(new_client, runtime, 'changeManufactureSolution', plan_body('', 0), 'cancel-cold')
            assert replay.status_code == 200 and replay.json() == cancelled.json()
        assert rows(cold) == stored
    finally:
        cold.database.close()


def test_empty_manufacture_and_trading_display_keys_match_current_clear_dto(runtime):
    for kind in ('MANUFACTURE', 'TRADING'):
        node = empty_node(runtime.data.room_state_catalog, kind, 1, 1_800_300_000)
        assert set(node['display']) == {'baseBuff', 'buff'}
        assert all(type(value) is int for value in node['display'].values())


def test_native_failure_after_debit_rolls_back_delta_versions_inventory_and_receipt(runtime, client, monkeypatch):
    adopt(runtime)
    before = rows(runtime)
    original = manufacture.plan

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError('AUTHORED_AFTER_MANUFACTURE', 'Authored after-mutation failure', 503)

    monkeypatch.setattr(manufacture, 'plan', fail)
    response = post(client, runtime, 'changeManufactureSolution', plan_body(), 'after-debit-failure')
    assert response.status_code == 503 and rows(runtime) == before


def test_adoption_audit_failure_rolls_back_v2_boundary_revision_and_cursor(runtime):
    path = '/api/accounts/1/construction/manufacture/adopt'

    def fail(mapper, connection, target):
        if target.action == 'adopt-manufacture-joint':
            raise RuntimeError('Authored adoption audit failure')

    event.listen(m.AuditLog, 'before_insert', fail)
    try:
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
            csrf = admin.get('/api/session').json()['csrf']
            before = rows(runtime)
            with pytest.raises(RuntimeError, match='adoption audit'):
                admin.post(path, json={'reason': 'Explicit QA adoption with forced audit rollback'},
                           headers={'x-csrf-token': csrf})
            assert rows(runtime) == before
    finally:
        event.remove(m.AuditLog, 'before_insert', fail)


def test_settlement_delta_includes_elapsed_factory_and_ap_without_intermediate_full_sync(runtime, client):
    adopt(runtime)
    assert post(client, runtime, 'changeManufactureSolution', plan_body(), 'elapsed-setup').status_code == 200
    old_client = full(client, runtime)
    clock(runtime, 10)
    response = post(client, runtime, 'settleManufacture', settle_body(), 'elapsed-collection')
    assert response.status_code == 200
    assert apply(old_client, response.json()['playerDataDelta']) == full(client, runtime)


def test_adoption_rejects_implicit_balance_or_plan_fields(runtime):
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        csrf = admin.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = admin.post('/api/accounts/1/construction/manufacture/adopt',
            json={'reason': 'Reject guessed starting assets', 'balances': {'1': 999}}, headers={'x-csrf-token': csrf})
        assert response.status_code == 422 and rows(runtime) == before


@pytest.mark.parametrize('case', ['fatigue-before-completion', 'storage-before-whole-plan'])
def test_predicted_deadline_uses_joint_future_boundaries_not_constant_initial_speed(case):
    table, items, stages = inputs()
    if case == 'fatigue-before-completion':
        table['manufactFormulas']['free']['costPoint'] = 101
    source = ManufactureCatalog(table, items, stages, data_hash='authored-joint-clock')
    data = SimpleNamespace(building_manufacture_catalog=source, building_morale_rules=joint_rules())
    state = joint_frame(1 if case == 'fatigue-before-completion' else 100)
    queue = factory.create(source, 'free', 1 if case == 'fatigue-before-completion' else 99).queue
    times = _deadlines(data, state, {'factory': queue}, {'factory': True})
    assert times == {'factory': 101 if case == 'fatigue-before-completion' else 20}
