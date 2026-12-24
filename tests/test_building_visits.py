"""Actual local-account base visits, participant credit and inbound projections."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_save_fixture import make_runtime
from test_building_meeting_exchange import at, complete, reward, start
from test_building_meeting_save import full, history, node, post
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain import building_visits as visits
from terralocal.server.domain.building_meeting_inventory import Clue
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def make_house(tmp_path, values=None, *, guest_uid=None):
    runtime = make_runtime(tmp_path, values)
    with runtime.database.transaction() as session:
        host = session.get(m.Account, 1)
        with pytest.MonkeyPatch.context() as prepared_identity:
            if guest_uid is not None:
                prepared_identity.setattr(accounts, '_new_uid', lambda session: guest_uid)
            guest = accounts.create_account(session, runtime.data, 'Visitor')
        guest_token = accounts.login(session, runtime.settings, uid=guest.uid)['secret']
        host_uid, guest_uid, guest_id = host.uid, guest.uid, guest.id
        session.add_all([m.Friend(account_id=guest.id, friend_uid=host.uid, synthetic=False,
            profile={'aliasName': 'Prepared host'}), m.Friend(account_id=host.id, friend_uid=guest.uid,
            synthetic=False, profile={'aliasName': 'Prepared visitor'})])
        ctx = Context(session, runtime.data, guest.id)
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_c': {'room_id': 'MEETING', 'level': 1}},
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit local friend/visitor QA baseline, not a natural friendship or unlock')
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, host_uid=host_uid, guest_uid=guest_uid, guest_id=guest_id,
            host=SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token),
            guest=SimpleNamespace(runtime=runtime, client=client, token=guest_token))
    runtime.database.close()


@pytest.fixture
def house(tmp_path):
    yield from make_house(tmp_path)


@pytest.fixture
def legacy_house(tmp_path):
    yield from make_house(tmp_path, guest_uid='legacy-visitor-uid')


def visit(house, key='first-visit', uid=None):
    return post(house.guest, '/building/visitBuilding', {'friendId': house.host_uid if uid is None else uid}, key)


def visitor_rows(house):
    with house.runtime.database.transaction(write=False) as session:
        return [row.definition for row in session.query(m.BuildingVisit).order_by(m.BuildingVisit.sequence)]


def count(house):
    return post(house.host, '/building/getInfoShareVisitorsNum').json()['num']


def test_ordinary_visit_returns_a_real_public_base_without_granting_participation_credit(house):
    before = full(house.guest)
    frozen_host = full(house.host)
    response = visit(house)
    assert response.status_code == 200
    value = response.json()
    after = full(house.guest)
    assert apply(before, value['playerDataDelta']) == after
    assert value['snapshot']['owner']['uid'] == house.host_uid
    assert value['snapshot']['roomSlots'] == frozen_host['building']['roomSlots']
    assert set(value['snapshot']) == {'owner', 'chars', 'roomSlots', 'rooms', 'music'}
    assert 'inventory' not in value['snapshot'] and 'status' not in value['snapshot']
    meeting = value['snapshot']['rooms']['MEETING']['function_c']
    assert not {'visitedUser', 'ownStock', 'receiveStock', 'dailyReward'} & set(meeting)
    assert value['rewards'] == [] and value['notice'] == 0
    assert after['status']['socialPoint'] == before['status']['socialPoint'] and count(house) == 0
    assert node(after)['visitedUser'] == [] and len(visitor_rows(house)) == 1
    assert value['visitorList'][0]['uid'] == house.guest_uid


def test_active_exchange_pays_once_and_projects_outgoing_incoming_and_owner_reward_visitors(house):
    complete(house.host)
    assert start(house.host).status_code == 200
    before, host_before = full(house.guest), full(house.host)
    response = visit(house)
    assert response.status_code == 200
    after, host_after = full(house.guest), full(house.host)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert response.json()['rewards'] == [{'id': 'SOCIAL_PT', 'type': 'SOCIAL_PT', 'count': 8}]
    assert after['status']['socialPoint'] == before['status']['socialPoint'] + 8
    assert host_after['status']['socialPoint'] == host_before['status']['socialPoint']
    assert node(after)['visitedUser'] == [house.host_uid] and count(house) == 1
    record = history(house.host).exchange.records[0]
    at(house.host, record.ends_at)
    response = reward(house.host)
    assert response.status_code == 200 and len(response.json()['list']) == 1
    person = response.json()['list'][0]
    assert person['uid'] == house.guest_uid and person['alias'] == 'Prepared visitor'
    assert person['avatar'] == after['status']['avatar']


def test_cached_retries_do_not_write_and_distinct_return_visits_do_not_pay_twice(house):
    complete(house.host)
    assert start(house.host).status_code == 200
    response = visit(house)
    assert response.status_code == 200
    frozen = rows(house.runtime)
    assert visit(house).json() == response.json() and rows(house.runtime) == frozen
    later = visit(house, 'return-visit')
    assert later.status_code == 200 and later.json()['rewards'] == []
    assert [row['amount'] for row in visitor_rows(house)] == [8, 0] and count(house) == 1
    recent = post(house.host, '/building/getRecentVisitors')
    assert recent.status_code == 200 and len(recent.json()['visitors']) == 1


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_visits_have_one_payment_and_one_inbound_person(house, same_key):
    complete(house.host)
    assert start(house.host).status_code == 200
    before = full(house.guest)
    keys = ['concurrent-visit'] * 3 if same_key else ['visit-' + str(index) for index in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda key: visit(house, key), keys))
    assert [response.status_code for response in results] == [200, 200, 200]
    assert full(house.guest)['status']['socialPoint'] == before['status']['socialPoint'] + 8
    assert len(visitor_rows(house)) == (1 if same_key else 3) and count(house) == 1


def test_same_exchange_across_the_daily_boundary_is_not_a_second_reward(house):
    with house.runtime.database.transaction(write=False) as session:
        now = Context(session, house.runtime.data, 1).now
    boundary = ((now + 4 * 3600) // 86400 + 1) * 86400 - 4 * 3600
    at(house.host, boundary - 5)
    complete(house.host)
    assert start(house.host).status_code == 200 and visit(house).status_code == 200
    at(house.host, boundary)
    response = visit(house, 'new-day-same-exchange')
    assert response.status_code == 200 and response.json()['rewards'] == []
    assert [row['amount'] for row in visitor_rows(house)] == [8, 0]


def test_deadline_visit_has_no_reward_and_does_not_change_the_finished_exchange_participant_card(house):
    complete(house.host)
    assert start(house.host).status_code == 200
    assert visit(house).status_code == 200
    first_at = visitor_rows(house)[0]['visited_at']
    record = history(house.host).exchange.records[0]
    at(house.host, record.ends_at)
    response = visit(house, 'deadline-visit')
    assert response.status_code == 200 and response.json()['rewards'] == []
    assert count(house) == 1
    result = reward(house.host)
    assert result.status_code == 200 and result.json()['list'][0]['ts'] == first_at


def test_a_failure_after_visit_payment_rolls_back_both_accounts_and_every_table(house):
    complete(house.host)
    assert start(house.host).status_code == 200
    full(house.guest)
    full(house.host)
    frozen = rows(house.runtime)

    def fail(ctx):
        visits.visit(ctx, house.host_uid)
        raise DomainError('QA_AFTER_VISIT', 'Original visit rollback QA', 409)
    with pytest.raises(DomainError):
        house.runtime.mutate(house.guest.token, None, 'visit-rollback', 'qa-visit-rollback', {}, fail, account_scoped=True)
    assert rows(house.runtime) == frozen


@pytest.mark.parametrize('kind', ['self', 'not-friend', 'missing', 'virtual'])
def test_ineligible_targets_are_rejected_before_any_write(house, kind):
    uid = house.guest_uid if kind == 'self' else 'missing-local-uid' if kind in {'missing', 'not-friend'} else house.host_uid
    with house.runtime.database.transaction() as session:
        if kind == 'missing':
            session.add(m.Friend(account_id=house.guest_id, friend_uid=uid, synthetic=False, profile={}))
        elif kind == 'virtual':
            session.get(m.Friend, (house.guest_id, uid)).synthetic = True
    full(house.guest)
    frozen = rows(house.runtime)
    expected = {'self': 409, 'not-friend': 403, 'missing': 404, 'virtual': 501}[kind]
    assert visit(house, 'ineligible-target', uid).status_code == expected and rows(house.runtime) == frozen


@pytest.mark.parametrize('body', [{'friendId': True}, {'friendId': 1}, {'friendId': ''}, {'friendId': 'x' * 33},
    {'friendId': 'host', 'amount': 999}])
def test_client_cannot_choose_money_or_send_malformed_friend_ids(house, body):
    frozen = rows(house.runtime)
    assert post(house.guest, '/building/visitBuilding', body, 'bad-visit').status_code == 422
    assert rows(house.runtime) == frozen


def test_tenth_and_eleventh_rewards_and_next_day_resume_use_durable_real_host_sources(house):
    with house.runtime.database.transaction(write=False) as session:
        now = Context(session, house.runtime.data, house.guest_id).now
    boundary = ((now + 4 * 3600) // 86400 + 1) * 86400 - 4 * 3600
    at(house.host, boundary - 5)
    peers = []
    with house.runtime.database.transaction() as session:
        rules, identity = meeting.source(house.runtime.data)
        for index in range(11):
            owner = accounts.create_account(session, house.runtime.data, 'LimitHost' + str(index))
            ctx = Context(session, house.runtime.data, owner.id)
            construction.prepare(ctx, list(house.runtime.construction_catalog.slot_ids), {
                'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
                'function_c': {'room_id': 'MEETING', 'level': 1}},
                labor_value=house.runtime.construction_catalog.capacity(house.runtime.construction_catalog.slot_ids),
                reason='Explicit independent host sources for the daily limit boundary, not natural supply')
            clues = [Clue(rules, identity, f'limit-{index}-{kind}',
                next(row.id for row in rules.clues.values() if row.type == kind), 'GIFT', f'limit-source-{index}-{kind}',
                int(house.guest_uid), '0001', 'Authored quota source', (), ctx.now, ctx.now + 3600)
                for kind in rules.types]
            meeting.prepare(ctx, clues, reason='Explicit authored participation-limit clue sources')
            meeting.claim_gifts(ctx, [row.id for row in clues])
            for row in clues:
                board.put(ctx, row.id)
            exchange.start(ctx)
            session.add(m.Friend(account_id=house.guest_id, friend_uid=owner.uid, synthetic=False, profile={}))
            peers.append(owner.uid)
    # Nine genuine domain visits prepare the boundary without repeating HTTP coverage.
    with house.runtime.database.transaction() as session:
        ctx = Context(session, house.runtime.data, house.guest_id)
        for uid in peers[:9]:
            visits.visit(ctx, uid)
    before = full(house.guest)
    tenth = visit(house, 'tenth', peers[9])
    assert tenth.status_code == 200 and tenth.json()['rewards'][0]['count'] == 8
    eleventh = visit(house, 'eleventh', peers[10])
    assert eleventh.status_code == 200 and eleventh.json()['rewards'] == []
    assert full(house.guest)['status']['socialPoint'] == before['status']['socialPoint'] + 8
    at(house.host, boundary)
    resumed = visit(house, 'next-day-eleventh', peers[10])
    assert resumed.status_code == 200 and resumed.json()['rewards'][0]['count'] == 8
    definitions = visitor_rows(house)
    assert len(definitions) == 12 and [row['amount'] for row in definitions] == [8] * 10 + [0, 8]


def test_legacy_nonnumeric_visitor_identity_is_preserved_in_real_visit_cards(legacy_house):
    house = legacy_house
    complete(house.host)
    assert start(house.host).status_code == 200
    before = full(house.guest)
    response = visit(house)
    assert response.status_code == 200
    assert apply(before, response.json()['playerDataDelta']) == full(house.guest)
    assert response.json()['visitorList'][0]['uid'] == 'legacy-visitor-uid'
    assert visitor_rows(house)[0]['source']['visitor']['uid'] == 'legacy-visitor-uid'


def test_native_sequence_reset_on_login_records_a_new_visit_without_repeating_credit(house):
    complete(house.host)
    assert start(house.host).status_code == 200

    def native():
        return house.client.post('/building/visitBuilding', json={'friendId': house.host_uid},
            headers={'secret': house.guest.token, 'seqnum': '0'})
    first = native()
    assert first.status_code == 200 and first.json()['rewards'][0]['count'] == 8
    with house.runtime.database.transaction() as session:
        house.guest.token = accounts.login(session, house.runtime.settings, uid=house.guest_uid)['secret']
    second = native()
    assert second.status_code == 200 and second.json()['rewards'] == []
    assert len(visitor_rows(house)) == 2 and count(house) == 1


def test_a_real_friend_without_a_base_does_not_receive_a_fabricated_snapshot(house):
    with house.runtime.database.transaction() as session:
        account = accounts.create_account(session, house.runtime.data, 'NoVisitBase')
        uid = account.uid
        session.add(m.Friend(account_id=house.guest_id, friend_uid=uid, synthetic=False, profile={}))
    frozen = rows(house.runtime)
    assert visit(house, 'no-base', uid).status_code == 409 and rows(house.runtime) == frozen
