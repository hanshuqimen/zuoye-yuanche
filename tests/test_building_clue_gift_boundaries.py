"""Atomic delivery/credit boundaries, concurrent requests and source retirement."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from natural_building_fixture import command
from test_building_clue_gifts import credit, send_clue, setup, state
from test_friend_clue_projection import own, rooms
from test_friend_relations import full, post
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance, pair
from test_social_shop import rows

from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

world = friend_world


def test_concurrent_distinct_sends_have_one_delivery_and_one_sender_payment(world):
    setup(world)
    item = own(world, world.host, 'concurrent-source')
    before = credit(world.host)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda key: send_clue(world.host, world.guest, item.id, key).status_code, ['a', 'b']))
    assert sorted(statuses) == [200, 409]
    assert len(state(world.host).gifts.outgoing) == len(state(world.guest).stock.waiting) == 1
    assert credit(world.host) == before + 9


def test_concurrent_receive_keys_pay_one_rank_and_keep_one_claim(world):
    setup(world)
    item = own(world, world.host, 'receive-race')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    ident = state(world.guest).stock.waiting[0].id
    before = credit(world.guest)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda key: post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, key).status_code, ['a', 'b']))
    assert sorted(statuses) == [200, 409]
    assert len(state(world.guest).claims) == len(state(world.guest).gifts.rewards) == 1
    assert credit(world.guest) == before + 9


@pytest.mark.parametrize('operation', ['send', 'receive'])
def test_failure_after_domain_command_rolls_back_every_table_and_both_accounts(world, monkeypatch, operation):
    setup(world)
    item = own(world, world.host, 'rollback-source')
    if operation == 'receive':
        assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
        ident = state(world.guest).stock.waiting[0].id
    owner, name = (gifts, 'send') if operation == 'send' else (meeting, 'claim_gifts')
    original = getattr(owner, name)

    def fail(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError('INJECTED_CLUE_GIFT_FAILURE', 'Injected complete gift transaction rollback', 409)

    monkeypatch.setattr(owner, name, fail)
    frozen = rows(world.runtime)
    before_users = full(world.host), full(world.guest)
    result = (send_clue(world.host, world.guest, item.id, 'failed') if operation == 'send'
        else post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, 'failed'))
    assert result.status_code == 409
    assert rows(world.runtime) == frozen
    assert (full(world.host), full(world.guest)) == before_users


def test_missing_recipient_room_does_not_retire_or_deliver_or_pay(world):
    pair(world.host, world.guest, 'friends')
    rooms(world, world.host)
    item = own(world, world.host, 'missing-room')
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'failed').status_code == 409
    assert rows(world.runtime) == frozen


@pytest.mark.parametrize('side', ['sender', 'receiver'])
def test_currency_overflow_rolls_back_delivery_or_receive_without_losing_source(world, side):
    setup(world)
    item = own(world, world.host, 'currency-limit')
    if side == 'receiver':
        assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
        ident = state(world.guest).stock.waiting[0].id
    person = world.host if side == 'sender' else world.guest
    command(world.runtime, lambda ctx: ctx.change_item('SOCIAL_PT', 2_000_000_000 - ctx.balance('SOCIAL_PT')), person.id)
    frozen = rows(world.runtime)
    result = (send_clue(world.host, world.guest, item.id, 'overflow') if side == 'sender'
        else post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, 'overflow'))
    assert result.status_code == 400
    assert rows(world.runtime) == frozen


def test_expired_delivery_cannot_be_claimed_at_exact_deadline_or_advertised(world):
    setup(world)
    item = own(world, world.host, 'expiry-source')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    delivered = state(world.guest).stock.waiting[0]
    advance(world, delivered.expires_at - delivered.created_at)
    frozen = rows(world.runtime)
    assert post(world.guest, '/building/getClueBox').json()['box'] == []
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [delivered.id]}, 'expired').status_code == 409
    assert rows(world.runtime) == frozen
    assert full(world.guest)['pushFlags']['hasClues'] is False


def test_friend_deletion_does_not_retract_previously_delivered_source_or_repay_sender(world):
    setup(world)
    item = own(world, world.host, 'before-unfriend')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    delivered = state(world.guest).stock.waiting[0]
    paid = credit(world.host)
    assert post(world.host, '/social/deleteFriend', {'friendId': world.guest.uid}, 'delete').status_code == 200
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [delivered.id]}, 'receive').status_code == 200
    assert credit(world.host) == paid and len(state(world.guest).stock.received) == 1


def test_send_and_exchange_order_at_same_board_cut_retires_only_their_own_instances(world):
    setup(world)
    first = own(world, world.host, 'board-a', 'AUTH_A2')
    second = own(world, world.host, 'board-b', 'AUTH_B1')
    extra = own(world, world.host, 'before-exchange', 'AUTH_A1')
    for item in (first, second):
        assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'put-' + item.id).status_code == 200
    assert send_clue(world.host, world.guest, extra.id, 'send-before-exchange').status_code == 200
    command(world.runtime, exchange.start, world.host.id)
    later = own(world, world.host, 'after-exchange', 'AUTH_B2')
    assert send_clue(world.host, world.guest, later.id, 'send-after-exchange').status_code == 200
    saved = state(world.host)
    assert saved.stock.own == () and saved.board.values == {}
    assert saved.sent_ids == {extra.id, later.id} and saved.exchange.consumed == {first.id, second.id}
    assert [row.exchange_cut for row in sorted(saved.gifts.outgoing, key=lambda value: value.sequence)] == [0, 1]
    assert len(state(world.guest).stock.waiting) == 2


def test_clock_rewind_and_foreign_claim_do_not_repay_or_move_gifts(world):
    setup(world)
    first = own(world, world.host, 'first')
    assert send_clue(world.host, world.guest, first.id, 'first').status_code == 200
    ident = state(world.guest).stock.waiting[0].id
    frozen = rows(world.runtime)
    assert post(world.host, '/building/receiveClueToStock', {'clues': [ident]}, 'foreign').status_code == 409
    assert rows(world.runtime) == frozen
    advance(world, 1)
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, 'claim').status_code == 200
    next_item = own(world, world.host, 'second')
    with world.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at -= 1
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, next_item.id, 'rewound').status_code == 409
    assert rows(world.runtime) == frozen
