"""Shortcut batch rollback, recipient eligibility and durable source reuse."""
import copy

import pytest
from natural_building_fixture import command
from test_building_clue_gift_missions import progress
from test_building_clue_gift_missions import world as authored_guide_fixture
from test_building_clue_gifts import credit, setup, state
from test_building_meeting_shortcuts import EQUIP, SEND, add_peer
from test_friend_clue_projection import own, rooms
from test_friend_relations import full, make_world, post, values
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import pair
from test_social_shop import rows

from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

world = friend_world
guide_world = authored_guide_fixture


def prepare_two_receivers(world):
    other = add_peer(world, 'Second receiver')
    pair(world.host, world.guest, 'first')
    pair(world.host, other, 'second')
    rooms(world, world.host, world.guest, other)
    for index in range(3):
        own(world, world.host, 'dup-' + str(index), 'AUTH_A1')
    return other


@pytest.mark.parametrize('failure_at', [1, 2])
def test_failure_during_auto_send_rolls_back_every_delivery_credit_and_peer(world, monkeypatch, failure_at):
    other = prepare_two_receivers(world)
    original, called = gifts.send, []

    def fail(*args, **kwargs):
        result = original(*args, **kwargs)
        called.append(1)
        if len(called) == failure_at:
            raise DomainError('QA_AUTO_SEND_FAILURE', 'Injected multi-account delivery rollback', 409)
        return result

    monkeypatch.setattr(gifts, 'send', fail)
    frozen = rows(world.runtime)
    users = {person.uid: full(person) for person in (world.host, world.guest, other)}
    assert post(world.host, SEND, key='failed').status_code == 409
    assert rows(world.runtime) == frozen
    assert {person.uid: full(person) for person in (world.host, world.guest, other)} == users


def test_second_sender_credit_overflow_rolls_back_the_first_delivery_too(world):
    prepare_two_receivers(world)
    command(world.runtime, lambda ctx: ctx.change_item('SOCIAL_PT', 2_000_000_000 - 10 - ctx.balance('SOCIAL_PT')), world.host.id)
    frozen = rows(world.runtime)
    assert post(world.host, SEND, key='second-overflow').status_code == 400
    assert rows(world.runtime) == frozen
    assert len(state(world.host).stock.own) == 3 and not state(world.host).gifts.outgoing


def test_no_room_peer_is_skipped_and_real_eligible_peer_receives_a_duplicate(world):
    other = add_peer(world, 'Peer without room')
    setup(world)
    pair(world.host, other, 'no-room-friend')
    for index in range(3):
        own(world, world.host, 'a' + str(index), 'AUTH_A1')
    response = post(world.host, SEND, key='only-one-eligible')
    assert response.status_code == 200 and response.json()['count'] == 1
    assert [row.recipient_uid for row in state(world.host).gifts.outgoing] == [world.guest.uid]


def test_corrupt_peer_clue_source_is_not_silently_treated_as_missing_possession(world):
    setup(world)
    own(world, world.host, 'a1', 'AUTH_A1')
    own(world, world.host, 'a2', 'AUTH_A2')
    item = own(world, world.guest, 'peer-a', 'AUTH_A1')
    with world.runtime.database.transaction() as session:
        grant = session.get(m.BuildingClueGrant, (world.guest.id, item.id))
        value = copy.deepcopy(grant.definition)
        value['record_id'] = 'AUTH_B2'
        grant.definition = value
    frozen = rows(world.runtime)
    assert post(world.host, SEND, key='corrupt-peer').status_code == 503
    assert rows(world.runtime) == frozen


def test_shortcut_sources_and_full_users_survive_cold_without_replaying_actions(world):
    setup(world)
    for index in range(3):
        own(world, world.host, 'a' + str(index), 'AUTH_A1')
    assert post(world.host, SEND, key='send').json()['count'] == 1
    assert post(world.host, EQUIP, key='equip').json()['count'] == 1
    expected, frozen = (full(world.host), full(world.guest)), rows(world.runtime)
    world.runtime.database.close()
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert (cold.sync(world.host.token)['user'], cold.sync(world.guest.token)['user']) == expected
        assert rows(cold) == frozen
    finally:
        cold.database.close()


def test_every_real_auto_delivery_advances_an_eligible_send_guide_once(guide_world):
    world = guide_world
    prepare_two_receivers(world)
    response = post(world.host, SEND, key='two-guide-deliveries')
    assert response.status_code == 200 and response.json()['count'] == 2
    assert progress(world.host, 'send_count') == 2 and progress(world.host, 'credit_shop') == 0
    assert credit(world.host) == 18


def test_only_received_duplicates_are_never_retransmitted(tmp_path):
    data = values()
    data['clue_data']['inventoryLimit'] = 10
    for world in make_world(tmp_path, data=data):
        setup(world)
        # Natural sends retire three distinct sender sources; receiver cannot re-gift them.
        from test_building_clue_gifts import send_clue

        for index in range(3):
            item = own(world, world.host, 'send-' + str(index), 'AUTH_A1')
            assert send_clue(world.host, world.guest, item.id, 'manual-' + str(index)).status_code == 200
        identifiers = [item.id for item in state(world.guest).stock.waiting]
        assert post(world.guest, '/building/receiveClueToStock', {'clues': identifiers}, 'receive').status_code == 200
        before = credit(world.guest)
        response = post(world.guest, SEND, key='cannot-regift')
        assert response.status_code == 200 and response.json()['count'] == response.json()['soptAdd'] == 0
        assert len(state(world.guest).stock.received) == 3 and credit(world.guest) == before
