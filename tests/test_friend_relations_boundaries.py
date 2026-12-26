"""Capacity races, ownership, two-account rollback and social preferences."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from test_friend_relations import accept, friend_rows, full, make_world, post, request_rows, send
from test_friend_relations import world as friend_world
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import friend_relations as relations
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply

world = friend_world


def player(world, name):
    with world.runtime.database.transaction() as session:
        account = accounts.create_account(session, world.runtime.data, name)
        secret = accounts.login(session, world.runtime.settings, uid=account.uid)['secret']
        return SimpleNamespace(runtime=world.runtime, client=world.client, token=secret, uid=account.uid, id=account.id)


def pair(sender, recipient, prefix):
    assert send(sender, recipient, prefix + '-send').status_code == 200
    assert accept(recipient, sender, prefix + '-accept').status_code == 200


def advance(world, seconds):
    with world.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at += seconds


def test_accept_rechecks_both_capacities_and_keeps_the_pending_request_when_full(world):
    assert send(world.guest, world.host, 'before-fill').status_code == 200
    contacts = [player(world, 'Capacity-' + str(index)) for index in range(3)]
    for index, contact in enumerate(contacts):
        pair(contact, world.host, 'fill-' + str(index))
    before = rows(world.runtime)
    assert accept(world.host, world.guest, 'full').status_code == 409
    assert rows(world.runtime) == before
    assert any(row[1:4] == (world.guest.uid, world.host.uid, 'PENDING') for row in request_rows(world))
    assert post(world.host, '/social/deleteFriend', {'friendId': contacts[0].uid}, 'free-slot').status_code == 200
    assert accept(world.host, world.guest, 'after-free').status_code == 200
    assert (world.host.id, world.guest.uid) in friend_rows(world)
    assert len([key for key in friend_rows(world) if key[0] == world.host.id]) == 3


def test_completed_meeting_source_adds_capacity_to_sync_and_natural_friend_accepts(world):
    with world.runtime.database.transaction() as session:
        ctx = Context(session, world.runtime.data, world.host.id)
        construction.prepare(ctx, list(world.runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_c': {'room_id': 'MEETING', 'level': 1}},
            labor_value=world.runtime.construction_catalog.capacity(world.runtime.construction_catalog.slot_ids),
            reason='Explicit authored room-capacity QA; friendship is created through natural social APIs')
    increment = world.runtime.data.table('building_data')['meetingData']['phases'][0]['friendSlotInc']
    assert increment > 0
    assert full(world.host)['status']['friendNumLimit'] == 3 + increment
    contacts = [world.guest] + [player(world, 'Room-capacity-' + str(index)) for index in range(3)]
    for index, contact in enumerate(contacts):
        pair(contact, world.host, 'room-fill-' + str(index))
    assert len([key for key in friend_rows(world) if key[0] == world.host.id]) == 4
    relations.preflight(world.runtime.data, world.runtime.database.path)


def test_alias_and_star_changes_are_private_and_deleting_preserves_history_and_cooldown(world):
    pair(world.host, world.guest, 'friend')
    before = full(world.host)
    changed = post(world.host, '/social/setFriendAlias', {'friendId': world.guest.uid, 'alias': '线索好友'}, 'alias')
    assert changed.status_code == 200
    assert apply(before, changed.json()['playerDataDelta']) == full(world.host)
    assert post(world.host, '/social/getFriendList', {'idList': [world.guest.uid]}).json()['friendAlias'] == ['线索好友']
    assert post(world.guest, '/social/getFriendList', {'idList': [world.host.uid]}).json()['friendAlias'] == ['']
    starred = post(world.host, '/social/setStarFriendList', {'idList': [world.guest.uid]}, 'star')
    assert starred.status_code == 200 and starred.json()['newIdList'] == [world.guest.uid]
    assert full(world.host)['social']['starFriendFlag'] == 0
    assert full(world.guest)['social']['starFriendFlag'] == 0
    sort = post(world.host, '/social/getSortListInfo', {'type': 1, 'sortKeyList': [], 'param': {}}).json()
    assert sort['starFriendList'] == [world.guest.uid]
    assert post(world.host, '/social/setStarFriendList', {'idList': []}, 'clear-stars').status_code == 200
    assert full(world.host)['social']['starFriendFlag'] == 1
    assert friend_rows(world)[(world.host.id, world.guest.uid)]['isStarFriend'] is False
    assert post(world.host, '/social/deleteFriend', {'friendId': world.guest.uid}, 'delete').status_code == 200
    assert not friend_rows(world)
    assert request_rows(world)[0][3] == 'ACCEPTED'
    before = rows(world.runtime)
    assert send(world.host, world.guest, 'delete-does-not-reset').status_code == 409
    assert rows(world.runtime) == before
    advance(world, 14400)
    assert send(world.host, world.guest, 'new-after-deadline').status_code == 200


def test_simultaneous_opposite_requests_are_closed_by_one_accept_without_duplicate_relations(world):
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda actors: send(*actors).status_code,
            [(world.host, world.guest), (world.guest, world.host)]))
    assert statuses == [200, 200]
    assert len(request_rows(world)) == 2
    assert accept(world.guest, world.host, 'accept-both').status_code == 200
    assert sorted(row[3] for row in request_rows(world)) == ['ACCEPTED', 'SUPERSEDED']
    assert len(friend_rows(world)) == 2
    assert not full(world.host)['pushFlags']['hasFriendRequest']
    assert not full(world.guest)['pushFlags']['hasFriendRequest']


def test_concurrent_distinct_send_keys_create_one_pending_source(world):
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda key: send(world.host, world.guest, key).status_code, ['first', 'second']))
    assert sorted(statuses) == [200, 409]
    assert len(request_rows(world)) == 1
    assert full(world.guest)['pushFlags']['hasFriendRequest'] is True


def test_concurrent_accept_keys_create_one_reciprocal_pair(world):
    assert send(world.host, world.guest).status_code == 200
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda key: accept(world.guest, world.host, key).status_code, ['first', 'second']))
    assert sorted(statuses) == [200, 404]
    assert len(friend_rows(world)) == 2 and len(request_rows(world)) == 1


@pytest.mark.parametrize('operation', ['send', 'process', 'remove', 'alias', 'stars'])
def test_failure_after_each_domain_command_rolls_back_every_table_and_both_players(world, monkeypatch, operation):
    if operation != 'send':
        assert send(world.host, world.guest).status_code == 200
    if operation in {'remove', 'alias', 'stars'}:
        assert accept(world.guest, world.host).status_code == 200
    original = getattr(relations, operation)

    def failed(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError('INJECTED_FRIEND_FAILURE', 'Injected rollback boundary', 409)

    monkeypatch.setattr(relations, operation, failed)
    before = rows(world.runtime)
    if operation == 'send':
        response = send(world.host, world.guest)
    elif operation == 'process':
        response = accept(world.guest, world.host)
    else:
        path, payload = {'remove': ('/social/deleteFriend', {'friendId': world.guest.uid}),
            'alias': ('/social/setFriendAlias', {'friendId': world.guest.uid, 'alias': 'Changed'}),
            'stars': ('/social/setStarFriendList', {'idList': [world.guest.uid]})}[operation]
        response = post(world.host, path, payload, 'injected-failure')
    assert response.status_code == 409
    assert rows(world.runtime) == before


@pytest.mark.parametrize('path,payload,status', [
    ('/social/sendFriendRequest', {'friendId': 123}, 422),
    ('/social/processFriendRequest', {'friendId': 'missing', 'action': True}, 422),
    ('/social/searchPlayer', {'idList': ['x', 'x']}, 422),
    ('/social/getFriendList', {'idList': ['non-friend']}, 403),
    ('/social/getFriendRequestList', {'idList': ['not-an-incoming-request']}, 403),
    ('/social/getSortListInfo', {'type': 99, 'sortKeyList': [], 'param': {}}, 501),
    ('/social/getSortListInfo', {'type': 0, 'sortKeyList': [], 'param': {}}, 400),
    ('/social/getSortListInfo', {'type': 1, 'sortKeyList': ['unknown'], 'param': {}}, 501),
    ('/social/sendFriendRequest', {'friendId': 'missing', 'socialPoint': 300}, 422),
])
def test_foreign_or_unsupported_reads_and_bad_dtos_do_not_change_any_table(world, path, payload, status):
    before = rows(world.runtime)
    assert post(world.host, path, payload, 'bad-request').status_code == status
    assert rows(world.runtime) == before


def test_old_nonnumeric_local_uids_remain_strings_through_the_natural_social_flow(tmp_path):
    for world in make_world(tmp_path, guest_uid='old-hex-local-uid'):
        pair(world.host, world.guest, 'legacy')
        detail = post(world.host, '/social/getFriendList', {'idList': [world.guest.uid]})
        assert detail.status_code == 200
        assert detail.json()['resultIdList'] == ['old-hex-local-uid']
        assert detail.json()['friends'][0]['uid'] == 'old-hex-local-uid'


def test_new_native_session_sequence_zero_does_not_replay_the_old_send_receipt(world):
    body = {'friendId': world.guest.uid}
    assert post(world.host, '/social/sendFriendRequest', body, seqnum=0).status_code == 200
    assert accept(world.guest, world.host).status_code == 200
    assert post(world.host, '/social/deleteFriend', body, 'delete').status_code == 200
    advance(world, 14400)
    with world.runtime.database.transaction() as session:
        world.host.token = accounts.login(session, world.runtime.settings, uid=world.host.uid)['secret']
    assert post(world.host, '/social/sendFriendRequest', body, seqnum=0).status_code == 200
    assert sorted(row[3] for row in request_rows(world)) == ['ACCEPTED', 'PENDING']


def test_full_sender_or_target_self_and_unknown_rejections_preserve_every_table(world):
    before = rows(world.runtime)
    for value, status in [(world.host.uid, 409), ('unknown-local-player', 404)]:
        assert post(world.host, '/social/sendFriendRequest', {'friendId': value}, 'send-' + value).status_code == status
        assert rows(world.runtime) == before
