"""Natural local friendship entry points, separate from prepared visit fixtures."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_fixture import tables
from natural_building_fixture import start
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def values():
    result = tables()
    result['gamedata_const'].update(baseMaxFriendNum=3, requestSameFriendCD=14400,
        maxStarFriendNum=2, friendStarEditTrackTs=0)
    return result


def make_world(tmp_path, *, guest_uid=None, data=None):
    runtime = start(tmp_path, values() if data is None else data)
    with runtime.database.transaction() as session:
        host = session.get(m.Account, 1)
        with pytest.MonkeyPatch.context() as prepared_uid:
            if guest_uid is not None:
                prepared_uid.setattr(accounts, '_new_uid', lambda session: guest_uid)
            guest = accounts.create_account(session, runtime.data, 'Visitor')
        guest_token = accounts.login(session, runtime.settings, uid=guest.uid)['secret']
        host_uid, guest_uid, guest_id = host.uid, guest.uid, guest.id
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client,
            host=SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, uid=host_uid, id=1),
            guest=SimpleNamespace(runtime=runtime, client=client, token=guest_token, uid=guest_uid, id=guest_id))
    runtime.database.close()


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def post(person, path, body=None, key=None, *, seqnum=None):
    headers = {'secret': person.token}
    if key is not None:
        headers['idempotency-key'] = key
    if seqnum is not None:
        headers['seqnum'] = str(seqnum)
    return person.client.post(path, json={} if body is None else body, headers=headers)


def full(person):
    return person.runtime.sync(person.token)['user']


def send(sender, recipient, key='request'):
    return post(sender, '/social/sendFriendRequest', {'friendId': recipient.uid,
        'afterBattle': 0, 'originType': 0, 'battleOrigin': None}, key)


def accept(recipient, sender, key='accept', action=1):
    return post(recipient, '/social/processFriendRequest', {'friendId': sender.uid, 'action': action}, key)


def friend_rows(world):
    with world.runtime.database.transaction(write=False) as session:
        return {(row.account_id, row.friend_uid): dict(row.profile) for row in session.query(m.Friend)}


def request_rows(world):
    with world.runtime.database.transaction(write=False) as session:
        return [(row.id, row.sender_uid, row.recipient_uid, row.state) for row in session.query(m.LocalFriendRequest)
            .order_by(m.LocalFriendRequest.requested_at, m.LocalFriendRequest.id)]


def test_search_send_inbox_accept_and_batched_friend_cards_use_real_accounts(world):
    untouched = full(world.host)
    assert full(world.guest)['pushFlags']['hasFriendRequest'] is False
    search = post(world.host, '/social/getSortListInfo', {'type': 0,
        'sortKeyList': ['level'], 'param': {'nickName': world.guest.uid}})
    assert search.status_code == 200
    assert [row['uid'] for row in search.json()['result']] == [world.guest.uid]
    detail = post(world.host, '/social/searchPlayer', {'idList': [world.guest.uid]}).json()
    assert detail['friendStatusList'] == [0]
    person = detail['players'][0]
    assert person['uid'] == world.guest.uid and person['nickName'] == 'Visitor'
    assert len(person['board']) == 6 and person['birthday'] is None
    assert not {'inventory', 'currency', 'password_hash', 'flags', 'troop'} & set(person)

    before = full(world.host)
    sent = send(world.host, world.guest)
    assert sent.status_code == 200 and sent.json()['result'] == 0
    assert apply(before, sent.json()['playerDataDelta']) == full(world.host)
    assert full(world.guest)['pushFlags']['hasFriendRequest'] is True
    poll = post(world.guest, '/account/syncStatus', {'modules': 2}).json()
    assert poll['playerDataDelta']['modified']['pushFlags']['hasFriendRequest'] is True
    inbox = post(world.guest, '/social/getSortListInfo', {'type': 2, 'sortKeyList': [], 'param': {}}).json()
    assert [row['uid'] for row in inbox['result']] == [world.host.uid]
    incoming = post(world.guest, '/social/getFriendRequestList', {'idList': [world.host.uid]}).json()
    assert incoming['resultIdList'] == [world.host.uid]
    assert incoming['requestList'][0]['uid'] == world.host.uid
    assert 'registerTs' not in incoming['requestList'][0]

    before = full(world.guest)
    decision = accept(world.guest, world.host)
    assert decision.status_code == 200 and decision.json()['result'] == 0
    assert apply(before, decision.json()['playerDataDelta']) == full(world.guest)
    assert full(world.guest)['pushFlags']['hasFriendRequest'] is False
    assert set(friend_rows(world)) == {(world.host.id, world.guest.uid), (world.guest.id, world.host.uid)}
    assert [row[3] for row in request_rows(world)] == ['ACCEPTED']
    friends = post(world.host, '/social/getFriendList', {'idList': [world.guest.uid]}).json()
    assert friends['resultIdList'] == [world.guest.uid] and friends['friendAlias'] == ['']
    assert friends['friends'][0]['charCnt'] == len(full(world.guest)['troop']['chars'])
    assert post(world.host, '/social/searchPlayer', {'idList': [world.guest.uid]}).json()['friendStatusList'] == [2]
    assert full(world.host)['inventory'] == untouched['inventory']
    assert full(world.host)['status']['friendNumLimit'] == 3


def test_exact_send_and_accept_retries_replay_without_changing_any_table(world):
    first = send(world.host, world.guest)
    assert first.status_code == 200
    before = rows(world.runtime)
    retry = send(world.host, world.guest)
    assert retry.json() == first.json() and rows(world.runtime) == before
    assert send(world.host, world.guest, 'second-key').status_code == 409
    assert rows(world.runtime) == before
    first_accept = accept(world.guest, world.host)
    assert first_accept.status_code == 200
    before = rows(world.runtime)
    assert accept(world.guest, world.host).json() == first_accept.json()
    assert rows(world.runtime) == before
    assert accept(world.guest, world.host, 'different-accept').status_code == 404
    assert rows(world.runtime) == before


def test_refusal_keeps_the_send_fact_and_cannot_bypass_the_same_target_cooldown(world):
    assert send(world.host, world.guest).status_code == 200
    assert accept(world.guest, world.host, action=0).status_code == 200
    assert not friend_rows(world)
    assert request_rows(world)[0][3] == 'REFUSED'
    before = rows(world.runtime)
    assert send(world.host, world.guest, 'early-retry').status_code == 409
    assert rows(world.runtime) == before
    with world.runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.fixed_at += 14400
    assert send(world.host, world.guest, 'at-exact-boundary').status_code == 200
    assert sorted(row[3] for row in request_rows(world)) == ['PENDING', 'REFUSED']
    with world.runtime.database.transaction(write=False) as session:
        from terralocal.server.domain.friend_relations import validate

        validate(Context(session, world.runtime.data, world.host.id))
