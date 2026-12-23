"""A real exchange start counts once; exchange credit is not shop credit collection."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_fixture import tables
from natural_building_fixture import STAGE, command
from natural_building_fixture import start as start_runtime
from periodic_fixture import mission_table
from test_building_meeting_exchange import at, complete, reward, start
from test_building_meeting_save import full, history
from test_social_shop import rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain import guide_missions as guide
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    values, missions = tables(), mission_table()
    info = {}
    for group_id, members, gate, previous in [
            ('meeting_open', ['guide_start', 'guide_after', 'guide_credit'], None, None),
            ('meeting_gated', ['guide_gated'], STAGE, None),
            ('meeting_later', ['guide_later'], None, 'meeting_open')]:
        missions['missionGroups'][group_id] = {'id': group_id, 'type': 'GUIDE', 'missionIds': members,
            'period': None, 'preMissionGroup': previous, 'startTs': -1, 'endTs': -1,
            'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
        info[group_id] = {'groupId': group_id, 'sortId': len(info) + 1}
        for ident in members:
            template, params = ('ReceiveSocialPoint', ['0', '200']) if ident == 'guide_credit' else ('StartInfoShare', ['0', '1'])
            missions['missions'][ident] = {'id': ident, 'type': 'GUIDE', 'template': template,
                'templateType': params[0], 'param': params, 'missionGroup': group_id, 'periodicalPoint': 0,
                'countEndTs': -1, 'preMissionIds': ['guide_start'] if ident == 'guide_after' else None,
                'unlockCondition': 'StageCondition' if gate else None, 'unlockParam': ['2', gate] if gate else None,
                'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
    missions['guideMissionGroupInfo'] = info
    values['mission_table'] = missions
    runtime = start_runtime(tmp_path, values)

    def prepare(ctx):
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_c': {'room_id': 'MEETING', 'level': 1}},
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Original meeting mission QA baseline, not natural progression')
    command(runtime, prepare)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def progress(room, ident):
    with room.runtime.database.transaction(write=False) as session:
        row = session.get(m.MissionProgress, (1, ident, 'permanent'))
        return row.progress if row is not None else None


def test_complete_exchange_start_advances_one_guide_unit_and_the_complete_delta(room):
    complete(room)
    before = full(room)
    assert progress(room, 'guide_start') == 0
    response = start(room)
    assert response.status_code == 200
    after = full(room)
    assert apply(before, response.json()['playerDataDelta']) == after
    assert progress(room, 'guide_start') == 1
    assert progress(room, 'guide_after') == progress(room, 'guide_credit') == 0


def test_cached_retries_and_rejected_new_keys_do_not_add_another_guide_count(room):
    complete(room)
    response = start(room)
    assert response.status_code == 200
    frozen = rows(room.runtime)
    assert start(room).json() == response.json()
    assert start(room, 'another-start').status_code == 409
    assert rows(room.runtime) == frozen and progress(room, 'guide_start') == 1


def test_concurrent_start_keys_produce_one_exchange_and_one_guide_count(room):
    complete(room)
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda key: start(room, key), ['one', 'two', 'three']))
    assert sorted(response.status_code for response in results) == [200, 409, 409]
    assert progress(room, 'guide_start') == 1 and len(history(room).exchange.records) == 1


def test_exchange_rewards_do_not_increment_shop_credit_amount_or_receipt_counters(room):
    complete(room)
    assert start(room).status_code == 200
    at(room, history(room).exchange.records[0].ends_at)
    before = full(room)
    assert reward(room).status_code == 200
    after = full(room)
    assert after['status']['socialPoint'] == before['status']['socialPoint'] + 40
    assert progress(room, 'guide_credit') == 0
    for category in ('DAILY', 'WEEKLY'):
        credit = next(value for ident, value in after['mission']['missions'][category].items() if ident.endswith('_credit'))
        assert credit['progress'][0]['value'] == 0
    with room.runtime.database.transaction(write=False) as session:
        assert not session.query(m.PeriodicMissionEvent).filter_by(account_id=1).all()
        assert not session.query(m.DomainEvent).filter_by(account_id=1, event_type='SocialCreditReceived').all()


def test_start_does_not_allocate_future_groups_or_bypass_the_stage_gate(room):
    complete(room)
    assert start(room).status_code == 200
    assert progress(room, 'guide_gated') is progress(room, 'guide_later') is None


def test_claimed_predecessor_allows_only_a_later_real_exchange_to_count(room):
    complete(room)
    assert start(room).status_code == 200 and progress(room, 'guide_after') == 0
    response = room.client.post('/mission/confirmMission', json={'missionId': 'guide_start'},
        headers={'secret': room.token, 'seqnum': 'claim-start-guide'})
    assert response.status_code == 200
    at(room, history(room).exchange.records[0].ends_at)
    assert reward(room).status_code == 200
    complete(room, 'later-round')
    assert start(room, 'later-real-start').status_code == 200
    assert progress(room, 'guide_start') == progress(room, 'guide_after') == 1


def test_failure_after_guide_progress_rolls_back_consumption_and_every_table(room, monkeypatch):
    complete(room)
    full(room)
    frozen = rows(room.runtime)
    original = guide.record

    def fail(ctx, event):
        original(ctx, event)
        if event.event_type == exchange.STARTED:
            raise DomainError('QA_AFTER_MEETING_GUIDE', 'Original GUIDE rollback QA', 503)
    with monkeypatch.context() as patch:
        patch.setattr(guide, 'record', fail)
        assert start(room, 'guide-failure').status_code == 503
    assert rows(room.runtime) == frozen and progress(room, 'guide_start') == 0
    assert start(room, 'guide-failure').status_code == 200 and progress(room, 'guide_start') == 1


@pytest.mark.parametrize('damage', ['missing', 'payload', 'account', 'time'])
def test_a_fabricated_or_changed_start_event_cannot_advance_guide_progress(room, damage):
    complete(room)
    assert start(room).status_code == 200
    frozen = rows(room.runtime)
    with room.runtime.database.transaction() as session:
        ctx = Context(session, room.runtime.data, 1)
        row = session.get(m.DomainEvent, meeting.history(ctx).exchange.records[0].event_id)
        event = SimpleNamespace(id=row.id, account_id=row.account_id, event_type=row.event_type,
            payload=copy.deepcopy(row.payload), occurred_at=row.occurred_at)
        if damage == 'missing':
            event.id = '00000000-0000-4000-8000-000000000001'
        elif damage == 'payload':
            event.payload['value'] = True
        elif damage == 'account':
            event.account_id = 999999
        else:
            event.occurred_at += 1
        with pytest.raises(DomainError):
            guide.record(ctx, event)
        session.rollback()
    assert rows(room.runtime) == frozen and progress(room, 'guide_start') == 1


def test_guide_progress_and_exchange_source_survive_cold_without_replaying_the_event(room):
    complete(room)
    assert start(room).status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    runtime = room.runtime
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(room.token)['user'] == expected and rows(cold) == frozen
        assert progress(SimpleNamespace(runtime=cold), 'guide_start') == 1
    finally:
        cold.database.close()
