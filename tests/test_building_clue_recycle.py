"""Real retirements over authored QA inventory, never natural clue generation."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from meeting_save_fixture import clue, offer
from natural_building_fixture import command
from test_building_clue_gifts import credit, send_clue, setup, state
from test_friend_clue_projection import card, gift, own, rooms
from test_friend_relations import full, post
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_clue_recycle as recycle
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply

world = friend_world


def reclaim(person, clue_id, key=None, *, seqnum=None):
    return post(person, '/building/deleteOwnClue', {'clueId': clue_id}, key, seqnum=seqnum)


@pytest.mark.parametrize('origin', ['DAILY', 'SEARCH'])
def test_recycle_retires_own_source_pays_matched_credit_and_preserves_original_receipts(world, origin):
    rooms(world, world.host)
    item = clue(world.runtime, 'recyclable', origin=origin)
    offer(world.runtime, item)
    command(world.runtime, lambda ctx: meeting.claim_self(ctx, origin.lower()))
    before, old_credit, original = full(world.host), credit(world.host), rows(world.runtime)
    result = reclaim(world.host, item.id, 'recycle')
    assert result.status_code == 200
    assert apply(before, result.json()['playerDataDelta']) == full(world.host)
    saved = state(world.host)
    assert saved.stock.own == () and saved.recycled_ids == {item.id}
    assert len(saved.claims) == len(saved.grants) == len(saved.recycles) == 1
    assert saved.recycles[0].amount == 2 and credit(world.host) == old_credit + 2
    current = rows(world.runtime)
    assert current['building_clue_grants'] == original['building_clue_grants']
    assert current['building_clue_claims'] == original['building_clue_claims']
    with world.runtime.database.transaction(write=False) as session:
        row = session.query(m.BuildingClueRecycle).one()
        event = session.get(m.DomainEvent, row.event_id)
        assert event.event_type == recycle.EVENT and event.payload == recycle.payload(saved, row)
        assert session.query(m.BuildingClueReceiveReward).count() == 0
        assert session.query(m.SocialCreditClaim).count() == 0
    frozen = rows(world.runtime)
    assert reclaim(world.host, item.id, 'recycle').json() == result.json()
    assert rows(world.runtime) == frozen
    assert reclaim(world.host, item.id, 'distinct').status_code == 409
    assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'resurrect').status_code == 409
    assert post(world.host, '/building/putClueToTheBoardAuto', key='auto').json()['count'] == 0


def test_recycle_releases_capacity_at_claim_cut_even_in_the_same_second(world):
    rooms(world, world.host)
    items = [own(world, world.host, 'capacity-' + str(i)) for i in range(3)]
    assert reclaim(world.host, items[1].id, 'release').status_code == 200
    fourth = own(world, world.host, 'fourth')
    saved = state(world.host)
    assert {v.id for v in saved.stock.own} == {items[0].id, items[2].id, fourth.id}
    assert saved.recycles[0].claim_cut == 3 and len(saved.claims) == 4
    assert len({v.claimed_at for v in saved.claims.values()}) == 1


def test_placed_clue_requires_take_back_and_received_pending_foreign_and_missing_are_not_recyclable(world):
    setup(world)
    item = own(world, world.host, 'placed')
    assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'put').status_code == 200
    frozen = rows(world.runtime)
    for person, ident in [(world.host, item.id), (world.guest, item.id), (world.host, 'missing')]:
        assert reclaim(person, ident, 'invalid-' + ident).status_code == 409
        assert rows(world.runtime) == frozen
    assert post(world.host, '/building/takeClueFromBoard', {'type': item.type}, 'take').status_code == 200
    assert reclaim(world.host, item.id, 'take-then-recycle').status_code == 200
    waiting = gift(world, world.host, world.guest, 'not-own')
    pending = clue(world.runtime, 'unclaimed')
    offer(world.runtime, pending)
    frozen = rows(world.runtime)
    for ident in (waiting.id, pending.id):
        assert reclaim(world.host, ident, 'pending-' + ident).status_code == 409
        assert rows(world.runtime) == frozen
    assert post(world.host, '/building/receiveClueToStock', {'clues': [waiting.id]}, 'receive').status_code == 200
    frozen = rows(world.runtime)
    assert reclaim(world.host, waiting.id, 'received').status_code == 409 and rows(world.runtime) == frozen


@pytest.mark.parametrize('body', [{'clueId': 1}, {'clueId': True}, {'clueId': ''}, {'id': 'x'},
    {'clueId': 'x', 'amount': 999}, {'clueId': 'x' * 129}])
def test_native_contract_rejects_coercion_aliases_and_caller_selected_rewards(world, body):
    frozen = rows(world.runtime)
    assert post(world.host, '/building/deleteOwnClue', body, 'invalid').status_code == 422
    assert rows(world.runtime) == frozen


@pytest.mark.parametrize('kind', ['recycle-recycle', 'send-recycle'])
def test_concurrent_retirement_commands_have_one_winner_and_one_credit_source(world, kind):
    setup(world)
    item = own(world, world.host, 'race')
    old_credit = credit(world.host)
    def execute(index):
        if kind == 'send-recycle' and index == 0:
            return send_clue(world.host, world.guest, item.id, 'send-race').status_code
        return reclaim(world.host, item.id, 'recycle-race-' + str(index)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(execute, [0, 1])) == [200, 409]
    saved = state(world.host)
    assert len(saved.recycles) + len(saved.gifts.outgoing) == 1 and saved.stock.own == ()
    assert credit(world.host) == old_credit + (2 if saved.recycles else 9)


@pytest.mark.parametrize('failure', ['overflow', 'after-command'])
def test_credit_failure_or_later_failure_rolls_back_every_table_and_both_users(world, monkeypatch, failure):
    rooms(world, world.host)
    item = own(world, world.host, 'rollback')
    if failure == 'overflow':
        command(world.runtime, lambda ctx: ctx.change_item('SOCIAL_PT', 2_000_000_000 - ctx.balance('SOCIAL_PT')))
    else:
        original = recycle.own
        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise DomainError('INJECTED_RECYCLE_FAILURE', 'Injected whole recycle rollback', 409)
        monkeypatch.setattr(recycle, 'own', fail)
    before = full(world.host), full(world.guest)
    frozen = rows(world.runtime)
    assert reclaim(world.host, item.id, 'failed').status_code == (400 if failure == 'overflow' else 409)
    assert rows(world.runtime) == frozen and (full(world.host), full(world.guest)) == before


def test_held_peer_types_and_auto_gift_do_not_resurrect_a_recycled_instance(world):
    setup(world)
    item = own(world, world.host, 'peer-held')
    assert card(world.guest, world.host)['board'] == [item.type]
    assert reclaim(world.host, item.id, 'retire').status_code == 200
    assert card(world.guest, world.host)['board'] == []
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'retired-send').status_code == 409
    assert rows(world.runtime) == frozen
    assert post(world.host, '/building/sendClueAuto', key='auto-empty').json()['count'] == 0


def test_idempotency_is_stable_across_login_but_new_native_session_sequence_is_not_repaid(world):
    rooms(world, world.host)
    item = own(world, world.host, 'login')
    result = reclaim(world.host, item.id, 'account-key')
    assert result.status_code == 200
    with world.runtime.database.transaction() as session:
        world.host.token = accounts.login(session, world.runtime.settings, uid=world.host.uid)['secret']
    frozen = rows(world.runtime)
    assert reclaim(world.host, item.id, 'account-key').json() == result.json() and rows(world.runtime) == frozen
    assert reclaim(world.host, item.id, seqnum=1).status_code == 409 and rows(world.runtime) == frozen


def test_board_exchange_and_interleaved_gift_recycle_cuts_survive_shared_timestamps(world):
    setup(world)
    first = own(world, world.host, 'a', 'AUTH_A1')
    second = own(world, world.host, 'b', 'AUTH_B1')
    for item in (first, second):
        assert post(world.host, '/building/putClueToTheBoard', {'clueId': item.id}, 'put-' + item.id).status_code == 200
    extra = own(world, world.host, 'recycle-before')
    assert reclaim(world.host, extra.id, 'r1').status_code == 200
    extra = own(world, world.host, 'send-before')
    assert send_clue(world.host, world.guest, extra.id, 's1').status_code == 200
    assert post(world.host, '/building/startInfoShare', key='exchange').status_code == 200
    extra = own(world, world.host, 'send-after')
    assert send_clue(world.host, world.guest, extra.id, 's2').status_code == 200
    extra = own(world, world.host, 'recycle-after')
    assert reclaim(world.host, extra.id, 'r2').status_code == 200
    saved = state(world.host)
    assert saved.stock.own == () and saved.board.values == {}
    assert [r.exchange_cut for r in saved.recycles] == [0, 1]
    assert saved.exchange.consumed == {first.id, second.id}
    frozen = rows(world.runtime)
    for item in (first, second):
        assert reclaim(world.host, item.id, 'consumed-' + item.id).status_code == 409
        assert rows(world.runtime) == frozen


def test_new_recycle_rejects_clock_rewind_while_cached_success_remains_valid(world):
    rooms(world, world.host)
    first = own(world, world.host, 'first')
    second = own(world, world.host, 'second')
    advance(world, 10)
    result = reclaim(world.host, first.id, 'before-rewind')
    assert result.status_code == 200
    advance(world, -1)
    frozen = rows(world.runtime)
    assert reclaim(world.host, first.id, 'before-rewind').json() == result.json()
    assert reclaim(world.host, second.id, 'rewound').status_code == 409 and rows(world.runtime) == frozen
