"""Natural two-account delivery from explicitly prepared owned-clue QA sources."""
from natural_building_fixture import command
from test_friend_clue_projection import gift, own, rooms
from test_friend_relations import full, post
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance, pair
from test_social_shop import rows

from terralocal.server.domain import building_meeting as meeting
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply

world = friend_world


def setup(world):
    pair(world.host, world.guest, 'gift-friends')
    rooms(world, world.host, world.guest)


def credit(person):
    return command(person.runtime, lambda ctx: ctx.balance('SOCIAL_PT'), person.id)


def send_clue(sender, recipient, clue_id, key):
    return post(sender, '/building/sendClue', {'friendId': recipient.uid, 'clueId': clue_id}, key)


def state(person):
    return command(person.runtime, meeting.history, person.id)


def test_send_delivers_complete_instance_retires_original_and_pays_sender_once(world):
    setup(world)
    item = own(world, world.host, 'own-send')
    before, initial_credit = full(world.host), credit(world.host)
    original_guest_credit = credit(world.guest)
    result = send_clue(world.host, world.guest, item.id, 'send')
    assert result.status_code == 200
    assert apply(before, result.json()['playerDataDelta']) == full(world.host)
    source, target = state(world.host), state(world.guest)
    assert source.stock.own == () and source.sent_ids == {item.id}
    assert len(source.grants) == len(source.claims) == 1
    assert len(target.stock.waiting) == 1 and target.stock.received == () and target.stock.own == ()
    delivered = target.stock.waiting[0]
    assert delivered.record_id == item.record_id and delivered.number == item.number and delivered.type == item.type
    assert delivered.chars == item.chars and delivered.uid == int(world.host.uid)
    assert delivered.name == 'Doctor' and delivered.expires_at - delivered.created_at == 4 * 86400
    assert credit(world.host) == initial_credit + 9 and credit(world.guest) == original_guest_credit
    assert full(world.guest)['pushFlags']['hasClues'] is True
    poll = post(world.guest, '/account/syncStatus', {'modules': 2}).json()
    assert poll['playerDataDelta']['modified']['pushFlags']['hasClues'] is True
    before_retry = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'send').json() == result.json()
    assert rows(world.runtime) == before_retry
    assert send_clue(world.host, world.guest, item.id, 'send-again').status_code == 409
    assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 're-put').status_code == 409
    assert rows(world.runtime) == before_retry


def test_batch_receive_uses_source_order_separate_pool_and_persistent_daily_credit_ranks(world):
    setup(world)
    for index in range(4):
        item = own(world, world.host, 'source-' + str(index))
        assert send_clue(world.host, world.guest, item.id, 'send-' + str(index)).status_code == 200
    waiting = [item.id for item in state(world.guest).stock.waiting]
    before, initial = full(world.guest), credit(world.guest)
    result = post(world.guest, '/building/receiveClueToStock', {'clues': list(reversed(waiting))}, 'receive')
    assert result.status_code == 200
    assert apply(before, result.json()['playerDataDelta']) == full(world.guest)
    received = state(world.guest)
    assert [item.id for item in received.stock.received] == waiting
    assert received.stock.own == () and received.stock.waiting == ()
    assert credit(world.guest) == initial + 9 + 3
    assert full(world.guest)['pushFlags']['hasClues'] is False
    with world.runtime.database.transaction(write=False) as session:
        paid = session.query(m.BuildingClueReceiveReward).order_by(m.BuildingClueReceiveReward.claim_sequence).all()
        assert [row.rank for row in paid] == [1, 2, 3, 4]
        assert [row.amount for row in paid] == [9, 3, 0, 0]
    snapshot = rows(world.runtime)
    assert post(world.guest, '/building/receiveClueToStock', {'clues': list(reversed(waiting))}, 'receive').json() == result.json()
    assert rows(world.runtime) == snapshot
    assert post(world.guest, '/building/receiveClueToStock', {'clues': waiting}, 'receive-again').status_code == 409
    assert rows(world.runtime) == snapshot


def test_gifting_frees_capacity_at_claim_cut_even_when_commands_share_a_second(world):
    setup(world)
    items = [own(world, world.host, 'full-' + str(index)) for index in range(3)]
    assert send_clue(world.host, world.guest, items[1].id, 'release').status_code == 200
    fourth = own(world, world.host, 'new-claim')
    current = state(world.host)
    assert {item.id for item in current.stock.own} == {items[0].id, items[2].id, fourth.id}
    assert current.gifts.outgoing[0].claim_cut == 3 and len(current.claims) == 4


def test_on_board_received_nonfriend_and_foreign_instance_reject_without_writes(world):
    setup(world)
    item = own(world, world.host, 'board-source')
    assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'put').status_code == 200
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'on-board').status_code == 409
    assert rows(world.runtime) == frozen
    assert send_clue(world.guest, world.host, item.id, 'foreign-instance').status_code == 409
    assert rows(world.runtime) == frozen
    offered = gift(world, world.host, world.guest, 'received-not-sendable')
    assert post(world.host, '/building/receiveClueToStock', {'clues': [offered.id]}, 'claim').status_code == 200
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, offered.id, 'regift').status_code == 409
    assert rows(world.runtime) == frozen
    assert post(world.host, '/social/deleteFriend', {'friendId': world.guest.uid}, 'remove').status_code == 200
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'not-friend').status_code == 403
    assert rows(world.runtime) == frozen


def test_receive_next_day_resets_award_rank_without_repaying_old_claims(world):
    setup(world)
    first = own(world, world.host, 'day-one')
    assert send_clue(world.host, world.guest, first.id, 'send-one').status_code == 200
    gift_id = state(world.guest).stock.waiting[0].id
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [gift_id]}, 'receive-one').status_code == 200
    first_credit = credit(world.guest)
    advance(world, 86400)
    second = own(world, world.host, 'day-two')
    assert send_clue(world.host, world.guest, second.id, 'send-two').status_code == 200
    gift_id = state(world.guest).stock.waiting[0].id
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [gift_id]}, 'receive-two').status_code == 200
    assert credit(world.guest) == first_credit + 9
    assert [row.rank for row in state(world.guest).gifts.rewards] == [1, 1]
