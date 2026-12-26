"""Only source-backed eligible sends count; receive credit is not shop credit."""
import copy
from types import SimpleNamespace

import pytest
from natural_building_fixture import STAGE, qualify
from periodic_fixture import mission_table
from test_building_clue_gifts import send_clue, setup, state
from test_friend_clue_projection import own
from test_friend_relations import full, make_world, post, values
from test_social_shop import rows

from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain import guide_missions as guide
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    data, missions = values(), mission_table()
    info = {}
    for group, members, gate, previous in [
            ('send_open', ['send_count', 'send_after', 'credit_shop'], None, None),
            ('send_gated', ['send_gate'], STAGE, None), ('send_future', ['send_later'], None, 'send_open')]:
        missions['missionGroups'][group] = {'id': group, 'type': 'GUIDE', 'missionIds': members,
            'period': None, 'preMissionGroup': previous, 'startTs': -1, 'endTs': -1,
            'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
        info[group] = {'groupId': group, 'sortId': len(info) + 1}
        for ident in members:
            template, params = ('ReceiveSocialPoint', ['0', '100']) if ident == 'credit_shop' else ('SendClue', ['0', '3'])
            missions['missions'][ident] = {'id': ident, 'type': 'GUIDE', 'template': template,
                'templateType': '0', 'param': params, 'missionGroup': group, 'periodicalPoint': 0, 'countEndTs': -1,
                'preMissionIds': ['send_count'] if ident == 'send_after' else None,
                'unlockCondition': 'StageCondition' if gate else None, 'unlockParam': ['2', gate] if gate else None,
                'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
    missions['guideMissionGroupInfo'] = info
    data['mission_table'] = missions
    yield from make_world(tmp_path, data=data)


def progress(person, ident):
    with person.runtime.database.transaction(write=False) as session:
        value = session.get(m.MissionProgress, (person.id, ident, 'permanent'))
        return value.progress if value is not None else None


def test_real_send_advances_eligible_guide_once_and_receive_does_not_count_as_shop_credit(world):
    setup(world)
    item = own(world, world.host, 'guide-send')
    before = full(world.host)
    response = send_clue(world.host, world.guest, item.id, 'send')
    assert response.status_code == 200
    assert apply(before, response.json()['playerDataDelta']) == full(world.host)
    assert progress(world.host, 'send_count') == 1
    assert progress(world.host, 'send_after') == progress(world.host, 'credit_shop') == 0
    frozen = rows(world.runtime)
    assert send_clue(world.host, world.guest, item.id, 'send').json() == response.json()
    assert send_clue(world.host, world.guest, item.id, 'new-key').status_code == 409
    assert rows(world.runtime) == frozen
    ident = state(world.guest).stock.waiting[0].id
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, 'receive').status_code == 200
    assert progress(world.guest, 'send_count') == progress(world.guest, 'credit_shop') == 0


def test_locked_group_and_stage_do_not_receive_backfilled_sends_when_opened(world):
    setup(world)
    item = own(world, world.host, 'before-gate')
    assert send_clue(world.host, world.guest, item.id, 'before-gate').status_code == 200
    assert progress(world.host, 'send_gate') is progress(world.host, 'send_later') is None
    qualify(world.runtime, stars=2)
    full(world.host)
    assert progress(world.host, 'send_gate') == 0
    item = own(world, world.host, 'after-gate')
    assert send_clue(world.host, world.guest, item.id, 'after-gate').status_code == 200
    assert progress(world.host, 'send_gate') == 1 and progress(world.host, 'send_later') is None


@pytest.mark.parametrize('damage', ['missing', 'payload', 'account', 'time'])
def test_changed_or_fabricated_send_event_cannot_advance_a_guide_counter(world, damage):
    setup(world)
    item = own(world, world.host, 'real-source')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    frozen = rows(world.runtime)
    with world.runtime.database.transaction() as session:
        row = session.get(m.DomainEvent, session.query(m.BuildingClueTransfer).one().event_id)
        event = SimpleNamespace(id=row.id, account_id=row.account_id, event_type=row.event_type,
            occurred_at=row.occurred_at, payload=copy.deepcopy(row.payload))
        if damage == 'missing':
            event.id = '00000000-0000-4000-8000-000000000001'
        elif damage == 'payload':
            event.payload['value'] = True
        elif damage == 'account':
            event.account_id = world.guest.id
        else:
            event.occurred_at += 1
        with pytest.raises(DomainError):
            guide.record(Context(session, world.runtime.data, world.host.id), event)
        session.rollback()
    assert rows(world.runtime) == frozen and progress(world.host, 'send_count') == 1


def test_failure_after_guide_counter_rolls_back_delivery_credit_and_both_accounts(world, monkeypatch):
    setup(world)
    item = own(world, world.host, 'rollback-guide')
    frozen = rows(world.runtime)
    original = guide.record

    def fail(ctx, event):
        original(ctx, event)
        if event.event_type == gifts.SENT:
            raise DomainError('QA_GIFT_GUIDE_FAILURE', 'Injected failure after eligible send counter', 503)

    monkeypatch.setattr(guide, 'record', fail)
    assert send_clue(world.host, world.guest, item.id, 'failed').status_code == 503
    assert rows(world.runtime) == frozen and progress(world.host, 'send_count') == 0


def test_saved_send_counter_survives_cold_without_replaying_old_transfers(world):
    setup(world)
    item = own(world, world.host, 'cold-guide')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    expected, frozen = full(world.host), rows(world.runtime)
    world.runtime.database.close()
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.host.token)['user'] == expected and rows(cold) == frozen
        assert progress(SimpleNamespace(runtime=cold, id=world.host.id), 'send_count') == 1
    finally:
        cold.database.close()
