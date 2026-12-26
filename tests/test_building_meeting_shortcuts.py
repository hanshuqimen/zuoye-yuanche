"""Shortcut actions use real stock and delivery facts, never recipient fixtures."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from natural_building_fixture import command
from test_building_clue_gifts import credit, setup, state
from test_friend_clue_projection import card, gift, own, rooms
from test_friend_relations import full, make_world, post, values
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance, pair
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.delta import apply

world = friend_world
EQUIP = '/building/putClueToTheBoardAuto'
SEND = '/building/sendClueAuto'


def add_peer(world, name):
    with world.runtime.database.transaction() as session:
        account = accounts.create_account(session, world.runtime.data, name)
        token = accounts.login(session, world.runtime.settings, uid=account.uid)['secret']
        return SimpleNamespace(runtime=world.runtime, client=world.client, id=account.id, uid=account.uid, token=token)


def claim(world, person, *items):
    command(world.runtime, lambda ctx: meeting.claim_gifts(ctx, [item.id for item in items]), person.id)


def test_empty_shortcuts_return_verified_zero_counts_and_retries_are_exact(world):
    rooms(world, world.host)
    equipped = post(world.host, EQUIP, key='empty-equip')
    sent = post(world.host, SEND, key='empty-send')
    assert equipped.status_code == sent.status_code == 200
    assert equipped.json()['count'] == 0 and sent.json()['count'] == sent.json()['soptAdd'] == 0
    frozen = rows(world.runtime)
    assert post(world.host, EQUIP, key='empty-equip').json() == equipped.json()
    assert post(world.host, SEND, key='empty-send').json() == sent.json()
    assert rows(world.runtime) == frozen


def test_auto_equip_chooses_earliest_expiry_keeps_source_pools_and_complete_delta(world):
    setup(world)
    owned = own(world, world.host, 'own-a', 'AUTH_A2')
    now = owned.created_at
    early = gift(world, world.host, world.guest, 'early-a', record='AUTH_A1', expires_at=now + 30)
    late = gift(world, world.host, world.guest, 'late-a', record='AUTH_A2', expires_at=now + 90)
    other = gift(world, world.host, world.guest, 'early-b', record='AUTH_B2', expires_at=now + 20)
    claim(world, world.host, late, early, other)
    before, balance = full(world.host), credit(world.host)
    response = post(world.host, EQUIP, key='equip')
    assert response.status_code == 200 and response.json()['count'] == 2
    assert apply(before, response.json()['playerDataDelta']) == full(world.host)
    saved = state(world.host)
    assert saved.board.values == {'AUTH_A': early.id, 'AUTH_B': other.id}
    assert [item.id for item in saved.stock.own] == [owned.id] and len(saved.stock.received) == 3
    assert credit(world.host) == balance
    frozen = rows(world.runtime)
    assert post(world.host, EQUIP, key='equip').json() == response.json()
    assert rows(world.runtime) == frozen
    assert post(world.host, EQUIP, key='already-full').json()['count'] == 0


def test_auto_equip_preserves_occupied_types_and_excludes_exactly_expired_received_clues(world):
    setup(world)
    occupied = own(world, world.host, 'occupied', 'AUTH_A1')
    second = own(world, world.host, 'own-b', 'AUTH_B2')
    expiring = gift(world, world.host, world.guest, 'expired-b', record='AUTH_B1', expires_at=occupied.created_at + 20)
    preferred = gift(world, world.host, world.guest, 'received-a', record='AUTH_A2')
    claim(world, world.host, expiring, preferred)
    command(world.runtime, lambda ctx: board.put(ctx, occupied.id), world.host.id)
    advance(world, 20)
    response = post(world.host, EQUIP, key='fill-only-empty')
    assert response.status_code == 200 and response.json()['count'] == 1
    assert state(world.host).board.values == {'AUTH_A': occupied.id, 'AUTH_B': second.id}


@pytest.mark.parametrize('same_key', [False, True])
def test_concurrent_auto_equip_creates_one_change_per_type(world, same_key):
    rooms(world, world.host)
    own(world, world.host, 'a', 'AUTH_A1')
    own(world, world.host, 'b', 'AUTH_B2')
    keys = ['shared', 'shared'] if same_key else ['first', 'second']
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda key: post(world.host, EQUIP, key=key), keys))
    assert all(response.status_code == 200 for response in responses)
    assert len(state(world.host).board.changes) == 2
    if same_key:
        assert responses[0].json() == responses[1].json()
    else:
        assert sorted(response.json()['count'] for response in responses) == [0, 2]


@pytest.mark.parametrize('failure_at', [1, 2])
def test_failure_during_auto_equip_rolls_back_the_entire_batch(world, monkeypatch, failure_at):
    rooms(world, world.host)
    own(world, world.host, 'a', 'AUTH_A1')
    own(world, world.host, 'b', 'AUTH_B2')
    original, calls = board._append, []

    def fail(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(1)
        if len(calls) == failure_at:
            raise DomainError('QA_AUTO_EQUIP_FAILURE', 'Injected shortcut board rollback', 409)
        return result

    monkeypatch.setattr(board, '_append', fail)
    frozen = rows(world.runtime)
    assert post(world.host, EQUIP, key='failed').status_code == 409
    assert rows(world.runtime) == frozen and state(world.host).board.values == {}


def test_duplicate_send_keeps_one_unboarded_source_and_prefers_different_missing_peers(tmp_path):
    data = values()
    data['clue_data']['inventoryLimit'] = 10
    for world in make_world(tmp_path, data=data):
        other = add_peer(world, 'Second receiver')
        pair(world.host, world.guest, 'first-friend')
        pair(world.host, other, 'second-friend')
        rooms(world, world.host, world.guest, other)
        for ident, record in [('a1', 'AUTH_A1'), ('a2', 'AUTH_A2'), ('a3', 'AUTH_A1'), ('b1', 'AUTH_B1'), ('b2', 'AUTH_B2')]:
            own(world, world.host, ident, record)
        before, paid = full(world.host), credit(world.host)
        response = post(world.host, SEND, key='send-duplicates')
        assert response.status_code == 200 and response.json()['count'] == 3 and response.json()['soptAdd'] == 27
        assert apply(before, response.json()['playerDataDelta']) == full(world.host)
        saved = state(world.host)
        assert {item.id for item in saved.stock.own} == {'a1', 'b1'}
        assert credit(world.host) == paid + 27
        transfers = sorted(saved.gifts.outgoing, key=lambda row: row.sequence)
        assert transfers[0].recipient_uid != transfers[1].recipient_uid
        assert {row.recipient_uid for row in transfers} == {world.guest.uid, other.uid}
        assert sorted([len(state(world.guest).stock.waiting), len(state(other).stock.waiting)]) == [1, 2]
        frozen = rows(world.runtime)
        assert post(world.host, SEND, key='send-duplicates').json() == response.json()
        assert rows(world.runtime) == frozen


def test_boarded_clue_is_excluded_from_duplicate_threshold_and_is_never_sent(world):
    setup(world)
    occupied = own(world, world.host, 'on-board', 'AUTH_A1')
    own(world, world.host, 'keep-unboarded', 'AUTH_A2')
    command(world.runtime, lambda ctx: board.put(ctx, occupied.id), world.host.id)
    assert post(world.host, SEND, key='only-one-unboarded').json()['count'] == 0
    third = own(world, world.host, 'later-unboarded', 'AUTH_A1')
    assert post(world.host, SEND, key='two-unboarded').json()['count'] == 1
    saved = state(world.host)
    assert saved.board.values == {'AUTH_A': occupied.id}
    assert occupied.id not in saved.sent_ids and len(saved.stock.own) == 2
    assert saved.sent_ids <= {'keep-unboarded', third.id}


def test_recipient_possession_away_from_board_prevents_automatic_duplicate_delivery(world):
    setup(world)
    own(world, world.guest, 'recipient-holds-a', 'AUTH_A2')
    own(world, world.host, 'a1', 'AUTH_A1')
    own(world, world.host, 'a2', 'AUTH_A2')
    assert card(world.host, world.guest)['board'] == ['AUTH_A']
    response = post(world.host, SEND, key='already-owned')
    assert response.status_code == 200 and response.json()['count'] == response.json()['soptAdd'] == 0
    assert len(state(world.host).stock.own) == 2 and not state(world.host).gifts.outgoing


def test_today_delivery_marker_survives_receive_and_exchange_until_the_next_day(world):
    setup(world)
    for index in range(3):
        own(world, world.host, 'a' + str(index), 'AUTH_A1')
    assert post(world.host, SEND, key='first').json()['count'] == 1
    delivered = state(world.guest).stock.waiting[0]
    assert card(world.host, world.guest)['clueReceiveFromMe'] == ['AUTH_A']
    claim(world, world.guest, delivered)
    other = own(world, world.guest, 'b', 'AUTH_B2')
    for item in (delivered, other):
        command(world.runtime, lambda ctx, item=item: board.put(ctx, item.id), world.guest.id)
    command(world.runtime, exchange.start, world.guest.id)
    assert card(world.host, world.guest)['board'] == []
    assert card(world.host, world.guest)['clueReceiveFromMe'] == ['AUTH_A']
    assert post(world.host, SEND, key='same-day-after-consumption').json()['count'] == 0
    advance(world, 86400)
    assert card(world.host, world.guest)['clueReceiveFromMe'] == []
    assert post(world.host, SEND, key='next-day').json()['count'] == 1


def test_two_concurrent_auto_sends_cannot_repeat_the_recipient_type_today(world):
    setup(world)
    for index in range(3):
        own(world, world.host, 'a' + str(index), 'AUTH_A1')
    before = credit(world.host)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda key: post(world.host, SEND, key=key), ['first', 'second']))
    assert all(response.status_code == 200 for response in responses)
    assert sorted(response.json()['count'] for response in responses) == [0, 1]
    assert len(state(world.host).gifts.outgoing) == len(state(world.guest).stock.waiting) == 1
    assert credit(world.host) == before + 9


@pytest.mark.parametrize('path,body', [(EQUIP, {'clueId': 'client-choice'}), (SEND, {'friendId': 'client-choice'}),
    (SEND, {'count': 10}), (EQUIP, {'type': 'AUTH_A'}), (SEND, {'soptAdd': 10000})])
def test_shortcut_requests_do_not_accept_client_selected_sources_or_rewards(world, path, body):
    rooms(world, world.host)
    frozen = rows(world.runtime)
    assert post(world.host, path, body, 'invalid').status_code == 422
    assert rows(world.runtime) == frozen
