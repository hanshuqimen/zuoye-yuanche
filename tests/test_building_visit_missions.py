"""Visit facts advance visit counters; participation rewards are not shop collections."""
import copy
import uuid

import pytest
from meeting_fixture import tables
from natural_building_fixture import STAGE
from periodic_fixture import mission_table
from test_building_meeting_exchange import complete, start
from test_building_meeting_save import full, post
from test_building_visits import make_house, visit
from test_social_shop import rows

from terralocal.server.domain import building_visits as visits
from terralocal.server.domain import guide_missions as guide
from terralocal.server.domain import periodic_missions as periodic
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def house(tmp_path):
    values, table = tables(), mission_table()
    for name in ('weekday', 'weekend', 'week'):
        ident = name + '_visit'
        raw = copy.deepcopy(table['missions'][name + '_credit'])
        raw.update(id=ident, template='VisitBuilding', templateType='0', param=['0', '2'])
        table['missions'][ident] = raw
        table['missionGroups'][name]['missionIds'].append(ident)
    info = {}
    for number, (group, members, gate) in enumerate([
            ('visit_open', ['guide_visit', 'guide_credit'], None), ('visit_locked', ['guide_visit_locked'], STAGE)], 1):
        table['missionGroups'][group] = {'id': group, 'type': 'GUIDE', 'missionIds': members,
            'period': None, 'preMissionGroup': None, 'startTs': -1, 'endTs': -1,
            'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
        info[group] = {'groupId': group, 'sortId': number}
        for ident in members:
            template, params = ('ReceiveSocialPoint', ['0', '200']) if ident == 'guide_credit' else ('VisitBuilding', ['0', '2'])
            table['missions'][ident] = {'id': ident, 'type': 'GUIDE', 'template': template,
                'templateType': params[0], 'param': params, 'missionGroup': group, 'periodicalPoint': 0,
                'countEndTs': -1, 'preMissionIds': None, 'unlockCondition': 'StageCondition' if gate else None,
                'unlockParam': ['2', gate] if gate else None, 'rewards': [{'id': '4001', 'type': 'GOLD', 'count': 3}]}
    table['guideMissionGroupInfo'] = info
    values['mission_table'] = table
    yield from make_house(tmp_path, values)


def progress(house, ident):
    with house.runtime.database.transaction(write=False) as session:
        row = session.get(m.MissionProgress, (house.guest_id, ident, 'permanent'))
        return row.progress if row else None


def periodic_value(user, kind, suffix):
    return next(value['progress'][0]['value'] for ident, value in user['mission']['missions'][kind].items()
        if ident.endswith('_' + suffix))


def test_ordinary_and_return_visits_count_both_periods_and_guide_once_per_actual_command(house):
    before = full(house.guest)
    first = visit(house)
    assert first.status_code == 200 and first.json()['rewards'] == []
    after = full(house.guest)
    assert apply(before, first.json()['playerDataDelta']) == after
    assert progress(house, 'guide_visit') == 1 and progress(house, 'guide_visit_locked') is None
    assert all(periodic_value(after, kind, 'visit') == 1 for kind in ('DAILY', 'WEEKLY'))
    frozen = rows(house.runtime)
    assert visit(house).json() == first.json() and rows(house.runtime) == frozen
    assert visit(house, 'second-actual-command').status_code == 200
    final = full(house.guest)
    assert progress(house, 'guide_visit') == 2
    assert all(periodic_value(final, kind, 'visit') == 2 for kind in ('DAILY', 'WEEKLY'))


def test_participation_credit_does_not_advance_credit_shop_collection_missions(house):
    complete(house.host)
    assert start(house.host).status_code == 200
    before = full(house.guest)
    assert visit(house).status_code == 200
    after = full(house.guest)
    assert after['status']['socialPoint'] == before['status']['socialPoint'] + 8
    assert progress(house, 'guide_visit') == 1 and progress(house, 'guide_credit') == 0
    assert all(periodic_value(after, kind, 'credit') == 0 for kind in ('DAILY', 'WEEKLY'))


@pytest.mark.parametrize('subscriber', ['guide', 'periodic'])
def test_a_subscriber_failure_rolls_back_credit_visit_and_both_account_changes(house, monkeypatch, subscriber):
    complete(house.host)
    assert start(house.host).status_code == 200
    full(house.guest)
    full(house.host)
    frozen = rows(house.runtime)
    module = guide if subscriber == 'guide' else periodic
    original = module.record

    def fail(ctx, event):
        original(ctx, event)
        if event.event_type == visits.EVENT:
            raise DomainError('QA_VISIT_SUBSCRIBER', 'Original visit counter rollback QA', 503)
    with monkeypatch.context() as patch:
        patch.setattr(module, 'record', fail)
        assert visit(house, 'counter-failure').status_code == 503
    assert rows(house.runtime) == frozen
    assert visit(house, 'counter-failure').status_code == 200 and progress(house, 'guide_visit') == 1


def test_existing_foreign_visit_event_cannot_increment_another_accounts_counters(house):
    assert visit(house).status_code == 200
    frozen = rows(house.runtime)
    with house.runtime.database.transaction() as session:
        event = session.query(m.DomainEvent).filter_by(event_type=visits.EVENT).one()
        ctx = Context(session, house.runtime.data, 1)
        for subscriber in (guide.record, periodic.record):
            with pytest.raises(DomainError):
                subscriber(ctx, event)
        session.rollback()
    assert rows(house.runtime) == frozen


def test_an_orphan_visit_event_is_rejected_even_when_the_visit_table_is_empty(house):
    with house.runtime.database.transaction() as session:
        session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=house.guest_id, event_type=visits.EVENT,
            payload={}, occurred_at=Context(session, house.runtime.data, house.guest_id).now))
    frozen = rows(house.runtime)
    assert post(house.host, '/building/getRecentVisitors').status_code == 503
    assert rows(house.runtime) == frozen


def test_visit_task_sources_survive_cold_and_missing_visit_table_is_rejected_before_consumer_reads(house):
    assert visit(house).status_code == 200
    expected, frozen = full(house.guest), rows(house.runtime)
    runtime = house.runtime
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(house.guest.token)['user'] == expected and rows(cold) == frozen
    finally:
        cold.database.close()
    import sqlite3

    with sqlite3.connect(runtime.database.path) as db:
        db.execute('DROP TABLE building_visits')
    damaged = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == damaged
