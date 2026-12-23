"""Manual board ownership, reversible placement and native retry boundaries."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import clue, make_runtime, offer
from natural_building_fixture import command
from test_building_meeting_save import full, history, node, post
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def room(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def owned(room, ident='own-a', *, origin='DAILY', record='AUTH_A2', expires_at=None):
    item = clue(room.runtime, ident, origin=origin, record=record, expires_at=expires_at)
    offer(room.runtime, item)
    if origin == 'GIFT':
        result = post(room, '/building/receiveClueToStock', {'clues': [ident]}, key='claim-' + ident)
    else:
        result = post(room, '/building/getDailyClue', key='claim-' + ident)
    assert result.status_code == 200
    return item


def put(room, ident, key='put-a'):
    return post(room, '/building/putClueToTheBoard', {'clueId': ident}, key=key)


def take(room, kind='AUTH_A', key='take-a'):
    return post(room, '/building/takeClueFromBoard', {'type': kind}, key=key)


def test_own_clue_put_and_take_keep_the_same_instance_and_apply_complete_deltas(room):
    item = owned(room)
    before = full(room)
    grants, claims = rows(room.runtime)['building_clue_grants'], rows(room.runtime)['building_clue_claims']
    response = put(room, item.id)
    assert response.status_code == 200
    after = full(room)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['board'] == {'AUTH_A': item.id} and node(after)['ownStock'] == [item.wire(in_use=True)]
    assert item.number == 2 and room.runtime.building_meeting_rules.types['AUTH_A'] == 1
    response = take(room)
    assert response.status_code == 200
    final = full(room)
    assert apply(after, response.json()['playerDataDelta']) == final
    assert node(final)['board'] == {} and node(final)['ownStock'] == [item.wire()]
    assert response.json()['playerDataDelta']['deleted']['building']['rooms']['MEETING']['function_c']['board'] == {'AUTH_A': 1}
    saved = rows(room.runtime)
    assert saved['building_clue_grants'] == grants and saved['building_clue_claims'] == claims
    assert final['status']['socialPoint'] == before['status']['socialPoint']
    assert [row.action for row in history(room).board.changes] == ['PUT', 'TAKE']


def test_received_clue_never_moves_to_own_stock_or_gets_reissued_on_take(room):
    item = owned(room, 'gift-a', origin='GIFT')
    assert put(room, item.id).status_code == 200
    placed = node(full(room))
    assert placed['ownStock'] == [] and placed['receiveStock'] == [item.wire(in_use=True)]
    assert take(room).status_code == 200
    final = node(full(room))
    assert final['ownStock'] == [] and final['receiveStock'] == [item.wire()]
    assert len(history(room).grants) == len(history(room).claims) == 1


def test_boarded_self_clues_still_count_toward_the_same_own_capacity(room):
    first, second = owned(room, 'a'), owned(room, 'b', record='AUTH_B1')
    owned(room, 'c', record='AUTH_A1')
    assert put(room, first.id).status_code == 200 and put(room, second.id, 'put-b').status_code == 200
    offer(room.runtime, clue(room.runtime, 'pending-fourth'))
    full(room)
    frozen = rows(room.runtime)
    assert post(room, '/building/getDailyClue', key='full-after-board').status_code == 409
    assert rows(room.runtime) == frozen and len(node(full(room))['ownStock']) == 3


def test_occupied_type_rejects_same_or_other_record_without_replacing_or_losing_stock(room):
    first, second = owned(room, 'own-a'), owned(room, 'own-b', record='AUTH_A1')
    assert put(room, first.id).status_code == 200
    full(room)
    before = rows(room.runtime)
    for item in (first, second):
        assert put(room, item.id, key='conflict-' + item.id).status_code == 409
        assert rows(room.runtime) == before
    assert len(node(full(room))['ownStock']) == 2 and len(history(room).board.changes) == 1


@pytest.mark.parametrize('pending', ['DAILY', 'GIFT', 'unknown'])
def test_pending_or_unknown_instances_cannot_be_put_on_the_board(room, pending):
    if pending != 'unknown':
        offer(room.runtime, clue(room.runtime, 'not-owned', origin=pending))
    full(room)
    before = rows(room.runtime)
    assert put(room, 'not-owned').status_code == 409
    assert rows(room.runtime) == before


def test_another_account_with_its_own_room_cannot_borrow_the_owners_clue_id(room):
    item = owned(room)
    with room.runtime.database.transaction() as session:
        actor = accounts.create_account(session, room.runtime.data, 'BoardOtherDoctor')
        actor_id = actor.id
        secret = accounts.login(session, room.runtime.settings, uid=actor.uid)['secret']

    def prepare(ctx):
        construction.prepare(ctx, list(room.runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_c': {'room_id': 'MEETING', 'level': 1}}, labor_value=0,
            reason='Original separate account board QA baseline')
    command(room.runtime, prepare, actor_id)
    other = SimpleNamespace(runtime=room.runtime, client=room.client, token=secret)
    full(other)
    frozen = rows(room.runtime)
    assert put(other, item.id).status_code == 409
    assert rows(room.runtime) == frozen and node(full(room))['board'] == {}


@pytest.mark.parametrize('path, body', [
    ('/building/putClueToTheBoard', {'clueId': True}),
    ('/building/putClueToTheBoard', {'clueId': 123}),
    ('/building/putClueToTheBoard', {'clueId': ''}),
    ('/building/putClueToTheBoard', {'clueId': 'own-a', 'type': 'AUTH_A'}),
    ('/building/putClueToTheBoard', {'clues': ['own-a']}),
    ('/building/takeClueFromBoard', {'type': 1}),
    ('/building/takeClueFromBoard', {'type': 'AUTH_A', 'clueId': 'own-a'}),
])
def test_malformed_board_requests_never_enter_a_transaction(room, path, body):
    owned(room)
    full(room)
    before = rows(room.runtime)
    assert post(room, path, body).status_code == 422 and rows(room.runtime) == before


def test_unknown_type_and_empty_board_take_fail_without_any_write(room):
    owned(room)
    full(room)
    before = rows(room.runtime)
    assert take(room, 'UNKNOWN').status_code == 404 and rows(room.runtime) == before
    assert take(room).status_code == 409 and rows(room.runtime) == before


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_put_requests_only_reserve_one_type_once(room, same_key):
    item = owned(room)
    full(room)
    keys = ['shared'] * 3 if same_key else ['separate-' + str(index) for index in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        responses = list(executor.map(lambda key: put(room, item.id, key), keys))
    assert sorted(response.status_code for response in responses) == ([200] * 3 if same_key else [200, 409, 409])
    assert len(history(room).board.changes) == 1 and len(node(full(room))['ownStock']) == 1


def test_concurrent_takes_only_release_the_existing_record_once(room):
    item = owned(room)
    assert put(room, item.id).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda key: take(room, key=key), ['take-one', 'take-two']))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert len(history(room).board.changes) == 2 and node(full(room))['ownStock'] == [item.wire()]


def test_explicit_retry_remains_account_scoped_across_login(room):
    item = owned(room)
    response = put(room, item.id, 'explicit-retry')
    assert response.status_code == 200
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name='Doctor')['secret']
    before = rows(room.runtime)
    assert put(room, item.id, 'explicit-retry').json() == response.json()
    assert rows(room.runtime) == before and len(history(room).board.changes) == 1


def test_native_sequence_reset_on_login_does_not_replay_an_old_put_after_take(room):
    item = owned(room)

    def native(path, body, seq):
        return room.client.post(path, json=body, headers={'secret': room.token, 'seqnum': seq})
    original = native('/building/putClueToTheBoard', {'clueId': item.id}, '0')
    assert original.status_code == 200
    before = rows(room.runtime)
    assert native('/building/putClueToTheBoard', {'clueId': item.id}, '0').json() == original.json()
    assert rows(room.runtime) == before
    assert native('/building/takeClueFromBoard', {'type': item.type}, '1').status_code == 200
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name='Doctor')['secret']
    assert native('/building/putClueToTheBoard', {'clueId': item.id}, '0').status_code == 200
    assert [row.action for row in history(room).board.changes] == ['PUT', 'TAKE', 'PUT']
    assert node(full(room))['board'] == {item.type: item.id}


def test_native_sequence_reset_also_allows_a_later_distinct_daily_source(room):
    first, second = clue(room.runtime, 'day-one'), clue(room.runtime, 'day-two')
    offer(room.runtime, first)

    def native():
        return room.client.post('/building/getDailyClue', json={}, headers={'secret': room.token, 'seqnum': '0'})
    assert native().status_code == 200
    offer(room.runtime, second)
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name='Doctor')['secret']
    assert native().status_code == 200
    assert [value['id'] for value in node(full(room))['ownStock']] == [first.id, second.id]


def test_failure_after_put_rolls_back_board_event_receipt_and_all_tables(room):
    item = owned(room)
    full(room)
    before = rows(room.runtime)

    def fail(ctx):
        board.put(ctx, item.id)
        raise DomainError('QA_AFTER_BOARD', 'Original board rollback QA', 409)
    with pytest.raises(DomainError):
        room.runtime.mutate(room.token, None, 'board-failure', 'qa-board-failure', {}, fail, account_scoped=True)
    assert rows(room.runtime) == before and history(room).board.changes == []


def test_expired_gift_stops_occupying_a_visible_type_without_issuing_a_new_clue(room):
    item = owned(room, 'gift', origin='GIFT')
    assert put(room, item.id).status_code == 200
    sources = rows(room.runtime)['building_clue_grants']
    with room.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = item.expires_at
    expired = node(full(room))
    assert expired['board'] == {} and expired['receiveStock'] == []
    before = rows(room.runtime)
    assert put(room, item.id, key='expired-put').status_code == 409 and rows(room.runtime) == before
    assert take(room, key='expired-take').status_code == 409 and rows(room.runtime) == before
    replacement = owned(room, 'new-own')
    assert put(room, replacement.id, key='new-put').status_code == 200
    assert node(full(room))['board'] == {replacement.type: replacement.id}
    assert all(value in rows(room.runtime)['building_clue_grants'] for value in sources)


def test_clock_rewind_cannot_add_or_remove_a_board_record(room):
    item = owned(room)
    assert put(room, item.id).status_code == 200
    with room.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = item.created_at - 1
    before = rows(room.runtime)
    assert take(room).status_code == 409 and rows(room.runtime) == before


@pytest.mark.parametrize('bad', [None, 0, 1, 'true'])
def test_use_state_cannot_be_coerced_from_an_unverified_ordinal(room, bad):
    item = clue(room.runtime)
    with pytest.raises(ValueError):
        item.wire(in_use=bad)
