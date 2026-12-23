"""Durable clue claims, declared wire requests and whole-transaction failures."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import clue, make_runtime, offer
from natural_building_fixture import command
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain.context import Context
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


def post(room, path, body=None, key='clue-command'):
    return room.client.post(path, json={} if body is None else body,
        headers={'secret': room.token, 'idempotency-key': key})


def full(room):
    return room.runtime.sync(room.token)['user']


def node(user):
    return user['building']['rooms']['MEETING']['function_c']


def history(room):
    return command(room.runtime, meeting.history)


def test_empty_box_is_read_only_and_no_daily_source_cannot_create_a_reward(room):
    full(room)
    before = rows(room.runtime)
    response = post(room, '/building/getClueBox')
    assert response.status_code == 200 and response.json() == {
        'box': [], 'playerDataDelta': {'modified': {}, 'deleted': {}}}
    assert rows(room.runtime) == before
    assert post(room, '/building/getDailyClue').status_code == 409
    assert rows(room.runtime) == before and history(room) is None


def test_daily_claim_projects_the_real_instance_and_full_delta_without_credit(room):
    item = clue(room.runtime)
    offer(room.runtime, item)
    before = full(room)
    assert node(before)['dailyReward'] == item.wire() and not node(before)['ownStock']
    response = post(room, '/building/getDailyClue', key='daily-once')
    assert response.status_code == 200
    after = full(room)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['dailyReward'] is None and node(after)['ownStock'] == [item.wire()]
    assert after['status']['socialPoint'] == before['status']['socialPoint']
    assert len(history(room).claims) == 1
    frozen = rows(room.runtime)
    assert post(room, '/building/getDailyClue', key='daily-once').json() == response.json()
    assert rows(room.runtime) == frozen
    assert post(room, '/building/getDailyClue', key='another-key').status_code == 409
    assert rows(room.runtime) == frozen


def test_box_and_received_pool_stay_separate_and_claims_keep_source_order(room):
    items = [clue(room.runtime, ident, origin='GIFT') for ident in ('gift-a', 'gift-b', 'gift-c')]
    offer(room.runtime, *items)
    before = full(room)
    frozen = rows(room.runtime)
    assert post(room, '/building/getClueBox').json()['box'] == [item.wire() for item in items]
    assert rows(room.runtime) == frozen and node(before)['receiveStock'] == []
    response = post(room, '/building/receiveClueToStock', {'clues': ['gift-c', 'gift-a']})
    assert response.status_code == 200
    after = full(room)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['ownStock'] == [] and node(after)['receiveStock'] == [items[0].wire(), items[2].wire()]
    assert post(room, '/building/getClueBox').json()['box'] == [items[1].wire()]
    assert [value.pool for value in sorted(history(room).claims.values(), key=lambda value: value.sequence)] == ['RECEIVED'] * 2


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'owned', 'expired', 'future'])
def test_one_bad_gift_rejects_the_whole_batch_and_every_table_remains_unchanged(room, kind):
    first = clue(room.runtime, 'gift-a', origin='GIFT')
    items, selected = [first], ['gift-a', 'bad']
    if kind == 'duplicate':
        selected = ['gift-a', 'gift-a']
    elif kind == 'owned':
        items.append(clue(room.runtime, 'bad'))
    elif kind == 'expired':
        items.append(clue(room.runtime, 'bad', origin='GIFT', created_at=first.created_at - 100,
            expires_at=first.created_at))
    elif kind == 'future':
        items.append(clue(room.runtime, 'bad', origin='GIFT', created_at=first.created_at + 100))
    offer(room.runtime, *items)
    full(room)
    before = rows(room.runtime)
    assert post(room, '/building/receiveClueToStock', {'clues': selected}).status_code in {400, 409}
    assert rows(room.runtime) == before and history(room).claims == {}


@pytest.mark.parametrize('body', [{'clues': []}, {'clues': [True]}, {'clues': [1]}, {'clues': 'gift-a'},
    {'clues': ['']}, {'clues': ['gift-a'], 'force': True}, {'type': [0]}, {'clues': ['x' * 129]}])
def test_bad_dto_never_enters_the_account_transaction(room, body):
    offer(room.runtime, clue(room.runtime, 'gift-a', origin='GIFT'))
    full(room)
    before = rows(room.runtime)
    assert post(room, '/building/receiveClueToStock', body).status_code == 422
    assert rows(room.runtime) == before


def test_daily_request_does_not_accept_a_client_selected_clue(room):
    offer(room.runtime, clue(room.runtime))
    full(room)
    before = rows(room.runtime)
    assert post(room, '/building/getDailyClue', {'clueId': 'daily-a'}).status_code == 422
    assert rows(room.runtime) == before


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_daily_requests_have_only_one_claim(room, same_key):
    offer(room.runtime, clue(room.runtime))
    full(room)
    keys = ['same'] * 3 if same_key else ['different-' + str(index) for index in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        responses = list(executor.map(lambda key: post(room, '/building/getDailyClue', key=key), keys))
    assert sorted(response.status_code for response in responses) == ([200] * 3 if same_key else [200, 409, 409])
    assert len(history(room).claims) == 1 and len(node(full(room))['ownStock']) == 1


def test_overlapping_concurrent_gift_batches_do_not_partially_accept_the_loser(room):
    offer(room.runtime, *(clue(room.runtime, ident, origin='GIFT') for ident in ('a', 'b', 'c')))
    full(room)
    requests = [('one', ['a', 'b']), ('two', ['b', 'c'])]
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda value: post(room, '/building/receiveClueToStock',
            {'clues': value[1]}, key=value[0]), requests))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert len(history(room).claims) == 2 and len(history(room).stock.waiting) == 1


def test_daily_receipt_survives_a_new_local_login(room):
    offer(room.runtime, clue(room.runtime))
    response = post(room, '/building/getDailyClue', key='across-login')
    assert response.status_code == 200
    with room.runtime.database.transaction() as session:
        secret = accounts.login(session, room.runtime.settings, name='Doctor')['secret']
    old_token, room.token = room.token, secret
    frozen = rows(room.runtime)
    assert post(room, '/building/getDailyClue', key='across-login').json() == response.json()
    assert rows(room.runtime) == frozen and len(history(room).claims) == 1
    room.token = old_token


def test_another_account_cannot_claim_or_inspect_the_owners_sources(room):
    offer(room.runtime, clue(room.runtime, 'gift-owner', origin='GIFT'))
    with room.runtime.database.transaction() as session:
        accounts.create_account(session, room.runtime.data, 'OtherDoctor')
        secret = accounts.login(session, room.runtime.settings, name='OtherDoctor')['secret']
    other = SimpleNamespace(runtime=room.runtime, client=room.client, token=secret)
    room.runtime.sync(secret)
    frozen = rows(room.runtime)
    assert post(other, '/building/receiveClueToStock', {'clues': ['gift-owner']}).status_code == 409
    assert post(other, '/building/getClueBox').status_code == 409
    assert rows(room.runtime) == frozen and history(room).claims == {}


def test_a_later_failure_rolls_back_claim_event_receipt_and_every_other_write(room):
    offer(room.runtime, clue(room.runtime))
    full(room)
    frozen = rows(room.runtime)

    def fail(ctx):
        meeting.claim_self(ctx, 'daily')
        raise DomainError('QA_AFTER_CLAIM_FAILURE', 'Original transaction rollback QA', 409)
    with pytest.raises(DomainError):
        room.runtime.mutate(room.token, None, 'rollback', 'clue-rollback-qa', {}, fail, account_scoped=True)
    assert rows(room.runtime) == frozen and history(room).claims == {}


def test_a_changed_event_is_rechecked_in_the_same_context_and_rolled_back(room):
    offer(room.runtime, clue(room.runtime))
    frozen = rows(room.runtime)
    with room.runtime.database.transaction() as session:
        ctx = Context(session, room.runtime.data, 1)
        current = meeting.history(ctx)
        grant = next(iter(current.grants.values()))
        event = session.get(m.DomainEvent, grant.event_id)
        changed = copy.deepcopy(event.payload)
        changed['value'] = True
        event.payload = changed
        with pytest.raises(DomainError) as failure:
            meeting.history(ctx)
        assert failure.value.code == 'BUILDING_MEETING_STATE_INVALID'
        session.rollback()
    assert rows(room.runtime) == frozen


def test_local_preparation_is_audited_and_a_source_cannot_be_reissued(room):
    item = clue(room.runtime)
    offer(room.runtime, item)
    assert post(room, '/building/getDailyClue').status_code == 200
    frozen = rows(room.runtime)
    with pytest.raises(DomainError):
        offer(room.runtime, item)
    assert rows(room.runtime) == frozen
    audits = command(room.runtime, lambda ctx: [value for value in ctx.rows(m.AuditLog)
        if value.action == 'building.meeting.prepare'])
    assert len(audits) == 1 and audits[0].detail['scope'] == 'explicit-prepared-source-not-natural-eligibility'
