"""Frozen HTTP shape and real domain deltas, not original-client acceptance."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_building_construction_transactions import construct
from test_building_morale import ap, call, clock, dorm, prepare, sync, view
from test_building_morale import runtime as runtime
from test_building_staffing import NOW, start, tables
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts, building_diy, building_staffing
from terralocal.server.domain.sessions import account_receipt_key, authenticate_session, receipt_key
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def client(runtime):
    with TestClient(create_game_app(runtime)) as result:
        yield result


def post(client, runtime, slot, positions, key='native-assign'):
    return client.post('/building/assignChar', json={'roomSlotId': slot, 'charInstIdList': positions},
        headers={'secret': runtime._test_token, 'seqnum': key})


def test_native_dorm_accepts_three_positions_and_delta_has_matching_ap_indices(runtime, client):
    construct(runtime, 'dorm_a', 'DORMITORY')
    prepare(runtime)
    before = sync(runtime)['user']
    response = post(client, runtime, 'dorm_a', [1, -1, 2])
    assert response.status_code == 200
    after = sync(runtime)['user']
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['building']['roomSlots']['dorm_a']['charInstIds'] == [1, -1, 2]
    assert after['building']['chars']['1']['index'] == 0 and after['building']['chars']['2']['index'] == 2
    assert after['building']['chars']['3']['roomSlotId'] == '' and after['building']['chars']['3']['index'] == -1
    assert ap(runtime) == 5000


def test_ap_wire_floor_rate_and_current_skin_are_distinct_from_exact_stored_fraction(runtime, client):
    dorm(runtime)
    solution = {'wallPaper': '', 'floor': '', 'carpet': [], 'other': [
        {'id': 'authored_starter_a', 'coordinate': {'x': 0, 'y': 0, 'dir': 0}}]}
    call(runtime, 'authored-single-furniture', {'solution': solution}, lambda ctx: building_diy.change(ctx, 'dorm_a', solution))
    prepare(runtime)
    clock(runtime, NOW + 3)
    result = sync(runtime)['user']['building']['chars']
    node = result['1']
    assert set(node) == {'charId', 'lastApAddTime', 'ap', 'roomSlotId', 'index', 'changeScale', 'bubble', 'skinIdInVisit'}
    assert node['ap'] == 5029 and node['changeScale'] == 10 and node['lastApAddTime'] == NOW + 3
    assert node['roomSlotId'] == 'dorm_a' and node['index'] == 0
    assert view(runtime)['stored']['workers']['1']['ap'] == {'numerator': 55327, 'denominator': 11}
    assert node['bubble'] == {'normal': {'add': -1}, 'assist': {'add': -1}, 'private': {'add': -1}}
    with runtime.database.transaction(write=False) as session:
        assert node['skinIdInVisit'] == session.get(m.Operator, 1).skin
    assert result['2']['changeScale'] == 0 and type(node['ap']) is int and type(node['changeScale']) is int


def test_native_moving_worker_updates_both_rooms_and_character_projection(runtime, client):
    dorm(runtime)
    prepare(runtime)
    before = sync(runtime)['user']
    response = post(client, runtime, 'output_a', [1], key='native-move')
    assert response.status_code == 200
    after = sync(runtime)['user']
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['building']['roomSlots']['dorm_a']['charInstIds'] == [-1, -1, -1]
    assert after['building']['roomSlots']['output_a']['charInstIds'] == [1]
    assert after['building']['chars']['1']['roomSlotId'] == 'output_a'
    assert after['building']['chars']['1']['index'] == 0 and after['building']['chars']['1']['changeScale'] == -10
    cleared = post(client, runtime, 'output_a', [], key='native-clear')
    assert cleared.status_code == 200
    assert sync(runtime)['user']['building']['chars']['1']['roomSlotId'] == ''


def test_no_ap_native_assignment_refuses_without_implicitly_preparing_balances(runtime, client):
    construct(runtime, 'dorm_a', 'DORMITORY')
    before = rows(runtime)
    response = post(client, runtime, 'dorm_a', [1])
    assert response.status_code == 501 and response.json()['error']['code'] == 'BUILDING_MORALE_PREPARATION_REQUIRED'
    assert rows(runtime) == before and 'chars' not in sync(runtime)['user']['building']


@pytest.mark.parametrize(('slot', 'positions', 'status'), [('dorm_a', [1, 1], 409), ('dorm_a', [9999], 404),
    ('dorm_a', [1, -1, -1, -1], 409), ('dorm_a', [1, -1, -1, -1, -1], 422),
    ('output_a', [1, 2], 409), ('absent', [1], 409), ('dorm_a', [True], 422),
    ('dorm_a', [1.0], 422), ('dorm_a', [2**31], 422), ('dorm_a', [-2**31 - 1], 422), ('dorm_a', [0], 409)])
def test_bad_native_requests_preserve_every_row(runtime, client, slot, positions, status):
    construct(runtime, 'dorm_a', 'DORMITORY')
    prepare(runtime)
    before = rows(runtime)
    response = post(client, runtime, slot, positions)
    assert response.status_code == status and rows(runtime) == before


def test_native_training_uses_original_transaction_and_ordinary_to_training_release(runtime, client):
    dorm(runtime)
    construct(runtime, 'function_a', 'TRAINING')
    prepare(runtime)
    before = sync(runtime)['user']
    response = post(client, runtime, 'function_a', [-1, 1])
    assert response.status_code == 200
    after = sync(runtime)['user']
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['building']['roomSlots']['function_a']['charInstIds'] == [-1, 1]
    assert after['building']['roomSlots']['dorm_a']['charInstIds'] == [-1, -1, -1]
    assert after['building']['chars']['1']['roomSlotId'] == 'function_a'
    assert after['building']['chars']['1']['index'] == 1 and after['building']['chars']['1']['changeScale'] == 0
    before = rows(runtime)
    refused = post(client, runtime, 'function_a', [2, 1], key='unsupported-instructor')
    assert refused.status_code == 501 and rows(runtime) == before


@pytest.mark.parametrize('namespace', ['account', 'session'])
def test_old_training_assign_receipts_replay_without_running_new_dispatch(runtime, client, monkeypatch, namespace):
    body, key = {'roomSlotId': 'legacy-slot', 'charInstIdList': [-1, 1]}, 'old-training-request'
    original = {'result': 0, 'ts': NOW, 'revision': 7, 'playerDataDelta': {'modified': {}, 'deleted': {}}}
    with runtime.database.transaction() as session:
        account, local = authenticate_session(session, runtime._test_token)
        namespaced = account_receipt_key('training-assign', key) if namespace == 'account' else receipt_key(local, 'training-assign', key)
        session.add(m.Receipt(account_id=account.id, key=namespaced, created_at=NOW, result=original,
            request_hash=fingerprint({'operation': 'training-assign', 'payload': body})))
    monkeypatch.setattr(building_staffing, 'assign_native', lambda *args: pytest.fail('Cached old action must not run'))
    before = rows(runtime)
    response = client.post('/building/assignChar', json=body, headers={'secret': runtime._test_token, 'seqnum': key})
    assert response.status_code == 200 and response.json() == original
    after = rows(runtime)
    if namespace == 'session':
        old_receipts, new_receipts = before.pop(m.Receipt.__tablename__), after.pop(m.Receipt.__tablename__)
        assert len(new_receipts) == len(old_receipts) + 1 and set(old_receipts) <= set(new_receipts)
        with runtime.database.transaction(write=False) as session:
            promoted = session.get(m.Receipt, (1, account_receipt_key('training-assign', key)))
            assert promoted.result == original and promoted.created_at == NOW
    assert after == before


def test_concurrent_native_duplicate_creates_one_placement_and_one_receipt(runtime, client):
    construct(runtime, 'dorm_a', 'DORMITORY')
    prepare(runtime)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(client, runtime, 'dorm_a', [1, 2], key='concurrent-native'), range(2)))
    assert replies[0].status_code == replies[1].status_code == 200 and replies[0].json() == replies[1].json()
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingStaffVersion).count() == 1


def preparation_body(runtime):
    with runtime.database.transaction(write=False) as session:
        current = {row.slot_id: row for row in sorted(session.query(m.BuildingRoomVersion).all(), key=lambda row: row.sequence)}
    return {'balances': {'1': 1234, '2': 2345, '3': 3456},
        'states': {slot: ('REST' if row.room_id == 'DORMITORY' else 'WORKING') for slot, row in current.items()
                   if row.room_id != 'TRANSPORT'}, 'reason': 'Authored explicit AP/room states, not natural initialization'}


def test_management_preparation_requires_auth_csrf_and_records_one_audit(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    body, path = preparation_body(runtime), '/api/accounts/1/construction/morale/prepare'
    before = rows(runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        assert client.post(path, json=body).status_code == 401 and rows(runtime) == before
        csrf = client.get('/api/session').json()['csrf']
        assert client.post(path, json=body).status_code == 403 and rows(runtime) == before
        response = client.post(path, json=body, headers={'x-csrf-token': csrf})
        assert response.status_code == 200 and response.json()['morale']['wireProjectionAvailable']
        frozen = rows(runtime)
        assert client.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 409
        assert rows(runtime) == frozen
    with runtime.database.transaction(write=False) as session:
        audit = session.query(m.AuditLog).filter_by(action='prepare-building-morale').one()
        assert audit.actor == 'admin' and audit.detail['reason'] == body['reason']
        assert audit.detail['balances'] == body['balances'] and audit.detail['states'] == body['states']
    assert sync(runtime)['user']['building']['chars']['1']['ap'] == 1234


@pytest.mark.parametrize(('damage', 'status'), [('missing-balance', 409), ('wrong-room-state', 409),
    ('bool-balance', 422), ('float-balance', 422), ('extra-field', 422), ('blank-reason', 409)])
def test_bad_management_preparation_rolls_back_every_row_and_never_defaults(runtime, damage, status):
    body = preparation_body(runtime)
    if damage == 'missing-balance':
        body['balances'].pop('3')
    elif damage == 'wrong-room-state':
        body['states']['central'] = 'UNKNOWN'
    elif damage == 'bool-balance':
        body['balances']['1'] = True
    elif damage == 'float-balance':
        body['balances']['1'] = 1.0
    elif damage == 'extra-field':
        body['force'] = True
    else:
        body['reason'] = '   '
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        csrf = client.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = client.post('/api/accounts/1/construction/morale/prepare', json=body, headers={'x-csrf-token': csrf})
    assert response.status_code == status and rows(runtime) == before


def test_management_audit_failure_cannot_leave_prepared_morale_without_its_audit(runtime):
    body = preparation_body(runtime)

    def fail(mapper, connection, target):
        if target.action == 'prepare-building-morale':
            raise RuntimeError('Authored preparation audit failure')

    event.listen(m.AuditLog, 'before_insert', fail)
    try:
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
            csrf = client.get('/api/session').json()['csrf']
            before = rows(runtime)
            with pytest.raises(RuntimeError, match='preparation audit failure'):
                client.post('/api/accounts/1/construction/morale/prepare', json=body, headers={'x-csrf-token': csrf})
        assert rows(runtime) == before
    finally:
        event.remove(m.AuditLog, 'before_insert', fail)


def test_building_sync_reasserts_ap_for_the_clients_previous_clock_baseline(runtime, client):
    dorm(runtime)
    prepare(runtime)
    before = sync(runtime)['user']
    clock(runtime, NOW + 60)
    response = client.post('/building/sync', json={}, headers={'secret': runtime._test_token, 'seqnum': 'native-building-sync'})
    assert response.status_code == 200
    after = sync(runtime)['user']
    assert apply(before, response.json()['playerDataDelta']) == after
    assert after['building']['chars']['1']['lastApAddTime'] == NOW + 60
    assert response.json()['playerDataDelta']['modified']['building']['chars'] == after['building']['chars']


def test_native_receipt_replays_across_relogin_without_advancing_or_moving_again(runtime, client):
    construct(runtime, 'dorm_a', 'DORMITORY')
    prepare(runtime)
    original = post(client, runtime, 'dorm_a', [1], key='native-relogin')
    assert original.status_code == 200
    with runtime.database.transaction() as session:
        token = accounts.login(session, runtime.settings, name='Doctor')['secret']
    clock(runtime, NOW + 60)
    before = rows(runtime)
    replay = client.post('/building/assignChar', json={'roomSlotId': 'dorm_a', 'charInstIdList': [1]},
        headers={'secret': token, 'seqnum': 'native-relogin'})
    assert replay.status_code == 200 and replay.json() == original.json() and rows(runtime) == before


def test_unknown_native_field_is_rejected_instead_of_becoming_an_implicit_option(runtime, client):
    construct(runtime, 'dorm_a', 'DORMITORY')
    prepare(runtime)
    before = rows(runtime)
    response = client.post('/building/assignChar', json={'roomSlotId': 'dorm_a', 'charInstIdList': [1], 'force': True},
        headers={'secret': runtime._test_token, 'seqnum': 'unknown-native-option'})
    assert response.status_code == 422 and rows(runtime) == before


@pytest.mark.parametrize('action', ['grant-operator', 'complete-roster'])
def test_existing_gm_roster_actions_keep_prepared_ap_consistent_and_record_new_zero_policy(tmp_path, action):
    import copy

    values = tables()
    values['building_data']['manpowerDisplayFactor'] = 36000
    char, prior = 'char_staff_fourth', 'char_staff_third'
    values['character_table'][char] = copy.deepcopy(values['character_table'][prior])
    for field in ('voiceLangDict', 'charDefaultTypeDict'):
        values['charword_table'][field][char] = copy.deepcopy(values['charword_table'][field][prior])
    values['building_data']['chars'][char] = copy.deepcopy(values['building_data']['chars'][prior])
    values['building_data']['chars'][char]['charId'] = char
    if action == 'complete-roster':
        # Training's broader roster fixture includes characters outside the three-worker base fixture.
        for ident, definition in values['character_table'].items():
            if ident.startswith('char_') and not definition.get('isNotObtainable') and ident not in values['building_data']['chars']:
                extra = copy.deepcopy(values['building_data']['chars'][prior])
                extra['charId'] = ident
                values['building_data']['chars'][ident] = extra
    runtime = start(tmp_path, values)
    try:
        prepare(runtime)
        clock(runtime, NOW + 60)
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
            csrf = client.get('/api/session').json()['csrf']
            body = {'accountId': 1, 'action': action, **({'id': char} if action == 'grant-operator' else {})}
            response = client.post('/api/gm', json=body, headers={'x-csrf-token': csrf})
        assert response.status_code == 200, response.json()
        with runtime.database.transaction(write=False) as session:
            added = session.query(m.Operator).filter_by(char_id=char).one()
            ident = str(added.id)
            assert session.query(m.AuditLog).filter_by(action=action).count() == 1
        projected = sync(runtime)['user']['building']['chars']
        assert projected[ident]['ap'] == 0 and projected['1']['ap'] == 5000
        assert ap(runtime, ident) == 0 and view(runtime)['observedAt'] == NOW + 60
    finally:
        runtime.database.close()


def test_unknown_gm_action_rolls_back_its_preceding_ap_observation(runtime):
    prepare(runtime)
    clock(runtime, NOW + 60)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        csrf = client.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = client.post('/api/gm', json={'accountId': 1, 'action': 'unimplemented'}, headers={'x-csrf-token': csrf})
    assert response.status_code == 501 and rows(runtime) == before
    assert view(runtime)['observedAt'] == NOW


def test_gm_complete_roster_with_missing_base_definitions_rolls_back_all_new_operators_and_ap(runtime):
    prepare(runtime)
    clock(runtime, NOW + 60)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        csrf = client.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = client.post('/api/gm', json={'accountId': 1, 'action': 'complete-roster'},
            headers={'x-csrf-token': csrf})
    assert response.status_code == 501 and response.json()['code'] == 'BUILDING_STAFF_CHARACTER_UNVERIFIED'
    assert rows(runtime) == before and view(runtime)['observedAt'] == NOW


@pytest.mark.parametrize(('ident', 'status'), [('0', 422), ('-1', 422), (str(2**63), 422), (str(2**63 - 1), 404)])
def test_management_account_identifier_is_bounded_before_sql_lookup(runtime, ident, status):
    body = preparation_body(runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        csrf = client.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = client.post('/api/accounts/' + ident + '/construction/morale/prepare', json=body,
            headers={'x-csrf-token': csrf})
    assert response.status_code == status and rows(runtime) == before


def test_gm_account_overflow_refuses_before_observation_or_sql_binding(runtime):
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        csrf = client.get('/api/session').json()['csrf']
        before = rows(runtime)
        response = client.post('/api/gm', json={'accountId': 2**63, 'action': 'complete-roster'},
            headers={'x-csrf-token': csrf})
    assert response.status_code == 422 and rows(runtime) == before
