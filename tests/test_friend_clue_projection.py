"""Meeting peer clue categories are derived from actual saved clue facts."""

from meeting_save_fixture import clue, offer
from natural_building_fixture import command
from test_friend_relations import make_world, post, values
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance, pair
from test_social_shop import rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_exchange as exchange

world = friend_world


def rooms(world, *people):
    for person in people:
        def build(ctx):
            construction.prepare(ctx, list(world.runtime.construction_catalog.slot_ids), {
                'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
                'function_c': {'room_id': 'MEETING', 'level': 1}},
                labor_value=world.runtime.construction_catalog.capacity(world.runtime.construction_catalog.slot_ids),
                reason='Explicit authored room/stock QA for peer field semantics, not natural clue supply')
        command(world.runtime, build, person.id)


def own(world, person, ident, record='AUTH_A2'):
    item = clue(world.runtime, ident, account=person.id, record=record)
    offer(world.runtime, item, account=person.id)
    command(world.runtime, lambda ctx: meeting.claim_self(ctx, 'daily'), person.id)
    return item


def gift(world, recipient, sender, ident, *, record='AUTH_A2', expires_at=None):
    item = clue(world.runtime, ident, account=recipient.id, origin='GIFT', record=record,
        uid=int(sender.uid), expires_at=expires_at)
    offer(world.runtime, item, account=recipient.id)
    return item


def card(viewer, owner):
    response = post(viewer, '/social/getFriendList', {'idList': [owner.uid]})
    assert response.status_code == 200
    return response.json()['friends'][0]


def test_peer_possession_is_claimed_clue_types_and_does_not_invent_operator_factions(tmp_path):
    data = values()
    data['character_table']['char_synthetic']['groupId'] = 'not-a-clue-group'
    for world in make_world(tmp_path, data=data):
        pair(world.host, world.guest, 'friends')
        rooms(world, world.host)
        assert card(world.guest, world.host)['board'] == []
        item = own(world, world.host, 'owned-card')
        assert card(world.guest, world.host)['board'] == [item.type]
        command(world.runtime, lambda ctx: board.put(ctx, item.id), world.host.id)
        before = rows(world.runtime)
        result = card(world.guest, world.host)
        assert result['board'] == [item.type]
        assert 'NOT-A-CLUE-GROUP' not in result['board'] and item.id not in result['board']
        assert rows(world.runtime) == before
        command(world.runtime, lambda ctx: board.take(ctx, item.type), world.host.id)
        assert card(world.guest, world.host)['board'] == [item.type]


def test_waiting_and_received_gifts_project_type_names_without_claiming_or_exposing_instance_ids(world):
    pair(world.host, world.guest, 'friends')
    rooms(world, world.host, world.guest)
    first = gift(world, world.host, world.guest, 'private-instance-one')
    second = gift(world, world.host, world.guest, 'private-instance-two')
    before = rows(world.runtime)
    assert card(world.guest, world.host)['clueReceiveFromMe'] == [first.type]
    assert card(world.host, world.guest)['clueSendToMe'] == 2
    assert rows(world.runtime) == before
    command(world.runtime, lambda ctx: meeting.claim_gifts(ctx, [first.id]), world.host.id)
    assert card(world.guest, world.host)['clueReceiveFromMe'] == [first.type]
    assert card(world.host, world.guest)['clueSendToMe'] == 2
    assert first.id != first.type and second.id != first.type


def test_expired_gifts_are_not_advertised_at_the_exact_expiry_boundary(world):
    pair(world.host, world.guest, 'friends')
    rooms(world, world.host, world.guest)
    item = gift(world, world.host, world.guest, 'expiring')
    assert card(world.guest, world.host)['clueReceiveFromMe'] == [item.type]
    advance(world, item.expires_at - item.created_at)
    before = rows(world.runtime)
    assert card(world.guest, world.host)['clueReceiveFromMe'] == []
    assert card(world.host, world.guest)['clueSendToMe'] == 0
    assert rows(world.runtime) == before


def test_consuming_a_gift_in_an_exchange_clears_the_peer_type_flag_without_rewriting_its_source(world):
    pair(world.host, world.guest, 'friends')
    rooms(world, world.host, world.guest)
    item = gift(world, world.host, world.guest, 'exchange-gift')
    command(world.runtime, lambda ctx: meeting.claim_gifts(ctx, [item.id]), world.host.id)
    used = [item]
    rules = world.runtime.data.building_meeting_rules
    for kind in rules.types:
        if kind != item.type:
            definition = next(value for value in rules.clues.values() if value.type == kind)
            used.append(own(world, world.host, 'other-' + kind, definition.id))
    for selected in used:
        command(world.runtime, lambda ctx, selected=selected: board.put(ctx, selected.id), world.host.id)
    assert set(card(world.guest, world.host)['board']) == set(rules.types)
    command(world.runtime, exchange.start, world.host.id)
    before = rows(world.runtime)
    assert card(world.guest, world.host)['board'] == []
    assert card(world.guest, world.host)['clueReceiveFromMe'] == []
    assert card(world.host, world.guest)['clueSendToMe'] == 0
    assert rows(world.runtime) == before
