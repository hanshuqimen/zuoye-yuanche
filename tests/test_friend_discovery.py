"""Discovery, assist request availability and native input edge cases."""

import pytest
from test_building_staffing import NOW
from test_friend_relations import accept, full, make_world, post, send, values
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import advance, pair, player
from test_social_shop import rows

from terralocal.server.persistence import models as m

world = friend_world


def test_name_number_and_uid_discovery_exclude_self_and_keep_batch_results_aligned(world):
    before = rows(world.runtime)
    for query in ({'nickName': world.host.uid}, {'nickName': 'Doctor#0001'}, {'nickName': 'Doc', 'nickNumber': '0001'}):
        result = post(world.guest, '/social/getSortListInfo', {'type': 0, 'sortKeyList': [], 'param': query})
        assert result.status_code == 200
        assert [row['uid'] for row in result.json()['result']] == [world.host.uid]
    own = post(world.host, '/social/getSortListInfo', {'type': 0, 'sortKeyList': [], 'param': {'nickName': 'Doctor'}})
    assert own.json()['result'] == []
    missing = post(world.guest, '/social/getSortListInfo', {'type': 0, 'sortKeyList': [], 'param': {'nickName': 'Doctor#9999'}})
    assert missing.json()['result'] == []
    batch = post(world.guest, '/social/searchPlayer', {'idList': ['missing', world.host.uid, world.guest.uid]}).json()
    assert batch['resultIdList'] == [world.host.uid] and batch['friendStatusList'] == [0]
    assert batch['players'][0]['uid'] == world.host.uid
    assert rows(world.runtime) == before


def test_pending_status_and_outgoing_lists_follow_actual_direction_and_resolution(world):
    assert send(world.host, world.guest).status_code == 200
    before = rows(world.runtime)
    status = post(world.host, '/social/searchPlayer', {'idList': [world.guest.uid]}).json()
    assert status['friendStatusList'] == [1]
    assert post(world.guest, '/social/searchPlayer', {'idList': [world.host.uid]}).json()['friendStatusList'] == [0]
    assert post(world.host, '/social/getFriendAndRequestSendList').json() == {'friendsList': [], 'requestSendIdList': [world.guest.uid]}
    assert post(world.guest, '/social/getFriendAndRequestSendList').json() == {'friendsList': [], 'requestSendIdList': []}
    assert rows(world.runtime) == before
    assert accept(world.guest, world.host, action=0).status_code == 200
    assert post(world.host, '/social/searchPlayer', {'idList': [world.guest.uid]}).json()['friendStatusList'] == [0]
    assert post(world.host, '/social/getFriendAndRequestSendList').json()['requestSendIdList'] == []


def test_friend_batch_order_and_alias_parallel_arrays_are_stable_and_read_only(world):
    third = player(world, 'Third')
    pair(world.host, world.guest, 'one')
    pair(world.host, third, 'two')
    for person, alias in [(world.guest, 'first'), (third, 'second')]:
        assert post(world.host, '/social/setFriendAlias', {'friendId': person.uid, 'alias': alias}, alias).status_code == 200
    before = rows(world.runtime)
    result = post(world.host, '/social/getFriendList', {'idList': [third.uid, world.guest.uid]}).json()
    assert result['resultIdList'] == [third.uid, world.guest.uid]
    assert result['friendAlias'] == ['second', 'first']
    assert [row['uid'] for row in result['friends']] == [third.uid, world.guest.uid]
    assert rows(world.runtime) == before


def test_assist_cards_offer_friend_requests_only_when_relationship_and_cooldown_allow(tmp_path):
    data = values()
    data['gamedata_const'].update(friendAssistRarityLimit=[4, -1, -1], maxSquadAssistDisplayNum=9,
        charAssistRefreshTime=[{'Hour': 4, 'Minute': 0}, {'Hour': 16, 'Minute': 0}])
    for world in make_world(tmp_path, data=data):
        units = full(world.guest)['troop']['chars']
        operator = min(units.values(), key=lambda value: world.runtime.data.rarity(world.runtime.data.character(value['charId'])))
        assert post(world.guest, '/social/setAssistCharList', {'assistCharList': [
            {'charInstId': operator['instId'], 'skillIndex': 0, 'currentEquip': None}]}, 'publish').status_code == 200

        def candidate(label):
            response = post(world.host, '/quest/getAssistList', {'profession': 'NONE', 'askRefresh': False,
                'currSquadId': '0'}, label)
            assert response.status_code == 200
            return next(value for value in response.json()['assistList'] if value['uid'] == world.guest.uid)

        assert candidate('before')['canRequestFriend'] is True
        assert send(world.host, world.guest).status_code == 200
        assert candidate('pending')['canRequestFriend'] is False
        assert accept(world.guest, world.host).status_code == 200
        friend = candidate('accepted')
        assert friend['isFriend'] is True and friend['canRequestFriend'] is False
        with world.runtime.database.transaction(write=False) as session:
            assert session.query(m.AssistOffer).filter_by(account_id=world.host.id, provider_uid=world.guest.uid,
                is_friend=True).count() >= 1
        assert post(world.host, '/social/deleteFriend', {'friendId': world.guest.uid}, 'remove').status_code == 200
        former = candidate('deleted')
        assert former['isFriend'] is False and former['canRequestFriend'] is False
        advance(world, 14400)
        assert candidate('cooldown-finished')['canRequestFriend'] is True


def test_star_limit_and_nonfriend_selection_reject_without_writes(world):
    contacts = [world.guest, player(world, 'Third'), player(world, 'Fourth')]
    for index, person in enumerate(contacts):
        pair(world.host, person, str(index))
    before = rows(world.runtime)
    assert post(world.host, '/social/setStarFriendList', {'idList': [person.uid for person in contacts]}, 'too-many').status_code == 409
    assert rows(world.runtime) == before
    assert post(world.host, '/social/setStarFriendList', {'idList': ['not-a-friend']}, 'foreign-star').status_code == 404
    assert rows(world.runtime) == before


def test_star_hint_tracking_timestamp_does_not_create_an_unproven_availability_gate(tmp_path):
    data = values()
    data['gamedata_const']['friendStarEditTrackTs'] = NOW + 1
    for world in make_world(tmp_path, data=data):
        pair(world.host, world.guest, 'friend')
        body = {'idList': [world.guest.uid]}
        assert post(world.host, '/social/setStarFriendList', body, 'before-hint-tracking-time').status_code == 200
        assert full(world.host)['social']['starFriendFlag'] == 0
        assert post(world.host, '/social/setStarFriendList', {'idList': []}, 'acknowledge-hint').status_code == 200
        assert full(world.host)['social']['starFriendFlag'] == 1


@pytest.mark.parametrize('payload', [
    {'friendId': ' padded '}, {'friendId': 'bad\x00uid'},
    {'friendId': 'target', 'battleOrigin': 'bad\x00origin'}, {'friendId': True},
])
def test_malformed_uid_or_origin_is_a_client_validation_error_without_writes(world, payload):
    before = rows(world.runtime)
    assert post(world.host, '/social/sendFriendRequest', payload, 'invalid-origin').status_code == 422
    assert rows(world.runtime) == before


def test_opaque_legacy_request_flags_are_not_adopted_as_verified_new_requests(world):
    with world.runtime.database.transaction() as session:
        profile = session.get(m.PlayerProfile, world.host.id)
        profile.flags = {**profile.flags, 'friendRequests': ['legacy-without-source']}
    before = rows(world.runtime)
    response = post(world.host, '/account/syncStatus', {'modules': 2})
    assert response.status_code == 501
    assert rows(world.runtime) == before


def test_old_assist_data_without_new_social_rules_stays_usable_and_does_not_invent_request_defaults(tmp_path):
    data = values()
    for key in ('requestSameFriendCD', 'maxStarFriendNum', 'friendStarEditTrackTs'):
        del data['gamedata_const'][key]
    data['gamedata_const'].update(friendAssistRarityLimit=[4, -1, -1], maxSquadAssistDisplayNum=9,
        charAssistRefreshTime=[{'Hour': 4, 'Minute': 0}, {'Hour': 16, 'Minute': 0}])
    for world in make_world(tmp_path, data=data):
        operator = min(full(world.guest)['troop']['chars'].values(),
            key=lambda value: world.runtime.data.rarity(world.runtime.data.character(value['charId'])))
        assert post(world.guest, '/social/setAssistCharList', {'assistCharList': [
            {'charInstId': operator['instId'], 'skillIndex': 0, 'currentEquip': None}]}, 'publish-old-data').status_code == 200
        listed = post(world.host, '/quest/getAssistList', {'profession': 'NONE', 'askRefresh': False,
            'currSquadId': '0'}, 'old-list')
        assert listed.status_code == 200 and listed.json()['assistList'][0]['canRequestFriend'] is False
        before = rows(world.runtime)
        assert send(world.host, world.guest).status_code == 503
        assert rows(world.runtime) == before
