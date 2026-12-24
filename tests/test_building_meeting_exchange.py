"""Complete-board consumption, capacity release and exactly-once due credit."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import make_runtime, offer
from test_building_meeting_board import owned, put
from test_building_meeting_save import full, history, node, post
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_meeting_exchange as exchange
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


def complete(room, prefix='round-one', *, gifts=False):
    first = owned(room, prefix + '-a', origin='GIFT' if gifts else 'DAILY')
    second = owned(room, prefix + '-b', record='AUTH_B1')
    assert put(room, first.id, key='put-' + first.id).status_code == 200
    assert put(room, second.id, key='put-' + second.id).status_code == 200
    return first, second


def start(room, key='start-share'):
    return post(room, '/building/startInfoShare', key=key)


def reward(room, key='share-reward'):
    return post(room, '/building/getInfoShareReward', key=key)


def at(room, value):
    with room.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = value


def test_incomplete_or_missing_board_never_starts_or_grants_credit(room):
    full(room)
    frozen = rows(room.runtime)
    assert start(room).status_code == 409 and reward(room).status_code == 409
    assert rows(room.runtime) == frozen
    item = owned(room)
    assert put(room, item.id).status_code == 200
    full(room)
    frozen = rows(room.runtime)
    assert start(room, 'incomplete').status_code == 409 and rows(room.runtime) == frozen


def test_start_consumes_exact_board_instances_once_and_keeps_all_source_claim_receipts(room):
    first, second = complete(room, gifts=True)
    before = full(room)
    frozen = rows(room.runtime)
    result = start(room)
    assert result.status_code == 200
    after = full(room)
    assert apply(before, result.json()['playerDataDelta']) == after
    assert node(after)['board'] == {} and node(after)['ownStock'] == node(after)['receiveStock'] == []
    state = history(room)
    assert state.exchange.consumed == {first.id, second.id} and len(state.grants) == len(state.claims) == 2
    assert node(after)['infoShare'] == {'ts': state.exchange.records[0].ends_at, 'reward': 0}
    saved = rows(room.runtime)
    assert saved['building_clue_grants'] == frozen['building_clue_grants']
    assert saved['building_clue_claims'] == frozen['building_clue_claims']
    assert after['status']['socialPoint'] == before['status']['socialPoint']
    before_retry = rows(room.runtime)
    assert start(room).json() == result.json() and rows(room.runtime) == before_retry
    assert start(room, 'new-key').status_code == 409 and rows(room.runtime) == before_retry
    assert put(room, first.id, 'reused-consumed').status_code == 409 and rows(room.runtime) == before_retry
    with pytest.raises(DomainError):
        offer(room.runtime, first)
    assert rows(room.runtime) == before_retry


def test_reward_is_due_at_the_exact_deadline_and_is_not_the_reward_flag_value(room):
    complete(room)
    assert start(room).status_code == 200
    end = history(room).exchange.records[0].ends_at
    at(room, end - 1)
    full(room)
    frozen = rows(room.runtime)
    assert reward(room).status_code == 409 and rows(room.runtime) == frozen
    at(room, end)
    before = full(room)
    assert node(before)['infoShare']['reward'] == 1
    response = reward(room)
    assert response.status_code == 200 and response.json()['list'] == [] and 'reward' not in response.json()
    after = full(room)
    bonus = room.runtime.building_meeting_rules.constants['initiatorBonus']
    assert bonus == 40 and after['status']['socialPoint'] == before['status']['socialPoint'] + bonus
    assert apply(before, response.json()['playerDataDelta']) == after
    assert node(after)['infoShare'] == {'ts': 0, 'reward': 0}
    frozen = rows(room.runtime)
    assert reward(room).json() == response.json() and rows(room.runtime) == frozen
    assert reward(room, 'another-reward').status_code == 409 and rows(room.runtime) == frozen
    assert len(history(room).exchange.rewards) == 1


def test_new_claims_can_fill_capacity_again_and_a_second_exchange_keeps_permanent_history(room):
    complete(room)
    assert start(room).status_code == 200
    next_a = owned(room, 'round-two-a')
    next_b = owned(room, 'round-two-b', record='AUTH_B2')
    extra = owned(room, 'unplaced-extra', record='AUTH_A1')
    assert len(history(room).claims) == 5 and len(node(full(room))['ownStock']) == 3
    assert put(room, next_a.id, 'second-a').status_code == 200
    assert put(room, next_b.id, 'second-b').status_code == 200
    frozen = rows(room.runtime)
    assert start(room, 'active-second').status_code == 409 and rows(room.runtime) == frozen
    end = history(room).exchange.records[0].ends_at
    at(room, end)
    full(room)
    frozen = rows(room.runtime)
    assert start(room, 'unpaid-second').status_code == 409 and rows(room.runtime) == frozen
    assert reward(room).status_code == 200
    assert start(room, 'second-start').status_code == 200
    state = history(room)
    assert len(state.exchange.records) == 2 and len(state.exchange.consumed) == 4
    assert [item['id'] for item in node(full(room))['ownStock']] == [extra.id]
    at(room, state.exchange.records[-1].ends_at)
    before = full(room)
    assert reward(room, 'second-reward').status_code == 200
    after = full(room)
    assert after['status']['socialPoint'] == before['status']['socialPoint'] + 40
    assert len(history(room).grants) == len(history(room).claims) == 5


def test_a_second_full_set_claimed_before_the_first_exchange_can_be_used_later(room):
    complete(room, gifts=True)
    next_a = owned(room, 'already-owned-next-a', origin='GIFT')
    next_b = owned(room, 'already-owned-next-b', record='AUTH_B2')
    assert start(room).status_code == 200
    first = history(room).exchange.records[0]
    assert first.claim_cut == 4
    at(room, first.ends_at)
    assert reward(room).status_code == 200
    assert put(room, next_a.id, 'preclaimed-next-a').status_code == 200
    assert put(room, next_b.id, 'preclaimed-next-b').status_code == 200
    response = start(room, 'preclaimed-next-start')
    assert response.status_code == 200
    state = history(room)
    assert len(state.exchange.records) == 2 and len(state.exchange.consumed) == 4
    assert state.exchange.records[-1].claim_cut == first.claim_cut
    assert node(full(room))['ownStock'] == node(full(room))['receiveStock'] == []


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_start_requests_consume_one_full_board_once(room, same_key):
    complete(room)
    keys = ['same'] * 3 if same_key else ['start-' + str(index) for index in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda key: start(room, key), keys))
    assert sorted(result.status_code for result in results) == ([200] * 3 if same_key else [200, 409, 409])
    state = history(room)
    assert len(state.exchange.records) == 1 and len(state.exchange.consumed) == 2


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_due_reward_requests_make_only_one_payment(room, same_key):
    complete(room)
    assert start(room).status_code == 200
    at(room, history(room).exchange.records[0].ends_at)
    before = full(room)
    keys = ['same-reward'] * 3 if same_key else ['reward-' + str(index) for index in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda key: reward(room, key), keys))
    assert sorted(result.status_code for result in results) == ([200] * 3 if same_key else [200, 409, 409])
    assert full(room)['status']['socialPoint'] == before['status']['socialPoint'] + 40
    assert len(history(room).exchange.rewards) == 1


def test_reward_retry_remains_account_scoped_across_a_new_login(room):
    complete(room)
    assert start(room).status_code == 200
    at(room, history(room).exchange.records[0].ends_at)
    response = reward(room, 'durable-payment')
    assert response.status_code == 200
    with room.runtime.database.transaction() as session:
        room.token = accounts.login(session, room.runtime.settings, name='Doctor')['secret']
    frozen = rows(room.runtime)
    assert reward(room, 'durable-payment').json() == response.json() and rows(room.runtime) == frozen


@pytest.mark.parametrize('path', ['/building/startInfoShare', '/building/getInfoShareReward', '/building/getInfoShareVisitorsNum'])
def test_exchange_requests_cannot_select_an_amount_or_source(room, path):
    complete(room)
    frozen = rows(room.runtime)
    assert post(room, path, {'amount': 999, 'clues': []}).status_code == 422
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize('phase', ['start', 'reward'])
def test_an_error_after_consumption_or_payment_rolls_back_every_table(room, phase):
    complete(room)
    if phase == 'reward':
        assert start(room).status_code == 200
        at(room, history(room).exchange.records[0].ends_at)
    full(room)
    frozen = rows(room.runtime)

    def fail(ctx):
        (exchange.start if phase == 'start' else exchange.claim)(ctx)
        raise DomainError('QA_AFTER_EXCHANGE', 'Original exchange rollback QA', 409)
    with pytest.raises(DomainError):
        room.runtime.mutate(room.token, None, 'rollback-' + phase, 'qa-exchange-failure', {}, fail, account_scoped=True)
    assert rows(room.runtime) == frozen


def test_no_registered_visits_are_fabricated_from_assist_candidates(room):
    complete(room)
    assert start(room).status_code == 200
    frozen = rows(room.runtime)
    response = post(room, '/building/getInfoShareVisitorsNum')
    assert response.status_code == 200 and response.json()['num'] == 0 and rows(room.runtime) == frozen
