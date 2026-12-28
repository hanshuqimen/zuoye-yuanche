"""Exact recovery/fatigue boundaries, source gates and unchanged legacy clock behavior."""

import copy
from dataclasses import replace
from fractions import Fraction as F

import pytest
from building_r6_fixture import CHARACTERS, IDS, PEOPLE, UNIT, data, frame, tables
from meeting_fixture import tables as meeting_tables

from terralocal.server.domain import building_hire_math as hire
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_meeting_math as meeting
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_hire import HireRules
from terralocal.server.gamedata.building_meeting import MeetingRules

FACTOR, THRESHOLD = 20 * UNIT, 100
HOURLY = F(FACTOR, 3600)
CONTROL = ('ash', 'blitz', 'tachanka', 'frost', 'doc')


def source(edit=None):
    values = tables()
    building = values['building_data']
    building['manpowerDisplayFactor'] = FACTOR
    building['controlData']['basicCostBuff'] = -1
    building['tiredApThreshold'] = THRESHOLD
    for row in building['chars'].values():
        row['maxManpower'] = 24 * FACTOR
    for row in building['workshopFormulas'].values():
        row['apCost'] *= 20
    if edit is not None:
        edit(values)
    result = data(values)
    result.authored_tables = values
    return result


def control_frame(*, ap=None):
    balances = {key: 10 * FACTOR for key in PEOPLE}
    balances.update(ap or {})
    current, qualified = frame(('ash', 'blitz', 'tachanka', 'doc'), ap=balances)
    current['workers'][IDS['frost']].update(slot_id='c', index=4)
    return current, qualified


def fixed(values, key, description, kind='CONTROL'):
    ident = 'authored-control-clock-' + key
    building = values['building_data']
    building['buffs'][ident] = {'buffId': ident, 'buffName': 'Authored fixed clock skill',
        'roomType': kind, 'buffCategory': 'FUNCTION', 'description': description, 'efficiency': 0, 'targets': []}
    building['chars'][CHARACTERS[key]]['buffChar'].append({'buffData': [
        {'buffId': ident, 'cond': {'phase': 0, 'level': 1}}]})


def run(subject, current, qualified, seconds, *, r6=True, queues=None):
    queues = queues or {}
    return clock.advance(subject, current, queues, {}, seconds, qualified,
        enabled={slot: True for slot in queues}, trading_enabled={}, workshop_enabled=True, workshop_r6_enabled=r6)


def test_positive_control_recovers_exactly_without_changing_input():
    subject = source()
    current, qualified = control_frame()
    original = copy.deepcopy((current, qualified))
    result = run(subject, current, qualified, 3600)
    for key in CONTROL:
        assert result.frame['workers'][IDS[key]]['ap'] == 10 * FACTOR + FACTOR // 4
        assert result.rates[IDS[key]] == HOURLY / 4
    assert result.frame['workers'][IDS['outside']]['ap'] == 10 * FACTOR
    assert result.policy.endswith('-workshop-r6-v1')
    assert (current, qualified) == original


def test_recovery_clamps_without_banking_and_is_exact_when_time_is_split():
    subject = source()
    maximum = 24 * FACTOR
    current, qualified = control_frame(ap={key: maximum - FACTOR // 8 for key in CONTROL})
    whole = run(subject, current, qualified, 10800)
    first = run(subject, current, qualified, 1799)
    cap = run(subject, first.frame, qualified, 1)
    rest = run(subject, cap.frame, qualified, 9000)
    assert whole.frame == rest.frame
    assert all(cap.frame['workers'][IDS[key]]['ap'] == maximum for key in CONTROL)
    assert all(whole.frame['workers'][IDS[key]]['ap'] == maximum for key in CONTROL)
    spent = copy.deepcopy(whole.frame)
    spent['workers'][IDS['ash']]['ap'] -= FACTOR
    later = run(subject, spent, qualified, 1)
    assert later.frame['workers'][IDS['ash']]['ap'] == maximum - FACTOR + HOURLY / 4


def test_exact_tired_threshold_uses_right_limit_but_never_grants_probe_AP():
    subject = source()
    current, qualified = control_frame(ap={'doc': THRESHOLD})
    original = copy.deepcopy(current)
    instant = run(subject, current, qualified, 0)
    assert instant.frame == original and current == original
    assert instant.rates[IDS['doc']] == HOURLY / 4
    result = run(subject, current, qualified, 3600)
    resumed = run(subject, instant.frame, qualified, 3600)
    assert result.frame == resumed.frame
    assert result.frame['workers'][IDS['doc']]['ap'] == THRESHOLD + FACTOR // 4


def test_provider_recovers_from_below_threshold_and_reactivates_at_exact_instant():
    subject = source(lambda values: fixed(values, 'doc', '进驻控制中枢时，控制中枢内所有干员的心情每小时恢复+0.5'))
    current, qualified = control_frame(ap={'frost': THRESHOLD - 9})
    whole = run(subject, current, qualified, 3)
    boundary = run(subject, current, qualified, 1)
    later = run(subject, boundary.frame, qualified, 2)
    assert whole.boundaries[0].duration == 1
    assert boundary.frame['workers'][IDS['frost']]['ap'] == THRESHOLD
    assert boundary.rates[IDS['frost']] == 3 * HOURLY / 4
    assert whole.frame == later.frame
    assert whole.frame['workers'][IDS['frost']]['ap'] == THRESHOLD + 30
    assert whole.frame['workers'][IDS['ash']]['ap'] == 10 * FACTOR + 39


def test_provider_fatigue_changes_all_rates_at_the_exact_boundary():
    subject = source(lambda values: fixed(values, 'ash', '进驻控制中枢时，心情每小时消耗+2'))
    current, qualified = control_frame(ap={'ash': THRESHOLD + 35})
    whole = run(subject, current, qualified, 3)
    boundary = run(subject, current, qualified, 1)
    later = run(subject, boundary.frame, qualified, 2)
    assert whole.boundaries[0].duration == 1 and whole.boundaries[0].became_tired == (IDS['ash'],)
    assert boundary.frame['workers'][IDS['ash']]['ap'] == THRESHOLD
    assert boundary.rates[IDS['ash']] == -HOURLY / 20
    assert whole.frame == later.frame
    assert whole.frame['workers'][IDS['ash']]['ap'] == THRESHOLD - 2
    assert whole.frame['workers'][IDS['doc']]['ap'] == 10 * FACTOR + 3


def test_all_tired_providers_do_not_restart_each_other_or_receive_free_AP():
    current, qualified = control_frame(ap={key: THRESHOLD for key in CONTROL})
    result = run(source(), current, qualified, 1)
    assert all(result.frame['workers'][IDS[key]]['ap'] == THRESHOLD - HOURLY for key in CONTROL)


def test_stopped_control_neither_recovers_nor_enables_providers():
    current, qualified = control_frame()
    current['rooms']['c']['status'] = 'STOPPED'
    result = run(source(), current, qualified, 3600)
    assert result.frame == current
    assert all(result.rates[IDS[key]] == 0 for key in CONTROL)


@pytest.mark.parametrize('cost', ['0.25', '2'])
def test_conflicting_on_off_boundary_is_rejected_without_epsilon_or_AP_grant(cost):
    subject = source(lambda values: fixed(values, 'doc', '进驻控制中枢时，心情每小时消耗+' + cost))
    current, qualified = control_frame(ap={'doc': THRESHOLD})
    original = copy.deepcopy(current)
    with pytest.raises(DomainError) as error:
        run(subject, current, qualified, 1)
    assert error.value.code == 'BUILDING_R6_CONTROL_BOUNDARY_UNVERIFIED'
    assert current == original


def test_r6_source_presence_does_not_implicitly_enable_new_clock_regime():
    current, qualified = control_frame()
    with pytest.raises(DomainError) as error:
        run(source(), current, qualified, 1, r6=False)
    assert error.value.code == 'BUILDING_SKILL_RULE_UNAVAILABLE'


@pytest.mark.parametrize('flag', [None, 0, 1, 'yes'])
def test_r6_clock_flag_is_an_explicit_boolean(flag):
    current, qualified = control_frame()
    with pytest.raises(DomainError) as error:
        run(source(), current, qualified, 1, r6=flag)
    assert error.value.code == 'BUILDING_SKILL_INPUT'


def test_positive_manufacture_AP_is_still_rejected_with_r6_enabled():
    subject = source(lambda values: fixed(values, 'fuze', '进驻制造站时，心情每小时消耗-2', 'MANUFACTURE'))
    current, qualified = control_frame()
    current['rooms']['m'] = {'kind': 'MANUFACTURE', 'level': 1, 'status': 'WORKING', 'comfort': 0}
    current['workers'][IDS['fuze']].update(slot_id='m', index=0)
    queue = factory.create(subject.building_manufacture_catalog, 'made-gold', 10).queue
    with pytest.raises(DomainError) as error:
        run(subject, current, qualified, 1, queues={'m': queue})
    assert error.value.code == 'BUILDING_SKILL_POSITIVE_WORK_AP_UNVERIFIED'


def joint_source(*, capacity=100):
    def inputs(values):
        building, original = values['building_data'], meeting_tables()
        building['meetingSlotId'] = original['building_data']['meetingSlotId']
        building['meetingData'] = {'basicSpeedBuff': 0.1, 'phases': [
            {'gatheringSpeed': 10, 'friendSlotInc': 1, 'maxVisitorNum': 2} for _ in building['rooms']['MEETING']['phases']]}
        for phase in building['rooms']['MEETING']['phases']:
            phase['maxStationedNum'] = 2
        values['item_table']['items']['SOCIAL_PT'] = copy.deepcopy(original['item_table']['items']['SOCIAL_PT'])
        values['clue_data'] = copy.deepcopy(original['clue_data'])
        values['clue_data']['cluePointLimit'] = 10000
        building['hireData'] = {'basicSpeedBuff': 0.1, 'phases': [
            {'economizeRate': 0, 'refreshTimes': 2, 'resSpeed': 10} for _ in building['rooms']['HIRE']['phases']]}
        building['humanResourceLimit'] = 10000
        for name in ('manufactManpowerCostByNum', 'tradingManpowerCostByNum'):
            building[name] = [0] * len(building[name])
        building['manufactData']['basicSpeedBuff'] = 0.1
        for phase in building['manufactData']['phases']:
            phase.update(outputCapacity=capacity, speed=1)
        building['manufactFormulas']['made-gold'].update(costPoint=10000, weight=1)
    subject = source(inputs)
    values, identity = subject.authored_tables, subject.building_morale_rules.data_hash
    subject.building_hire_rules = HireRules(values['building_data'], data_hash=identity)
    subject.building_meeting_rules = MeetingRules(values['building_data'], values['clue_data'],
        values['item_table']['items'], data_hash=identity)
    return subject


def consumer_frame():
    current, qualified = frame(('ash', 'tachanka', 'zima', 'istina', 'gummy'), consumers=True,
        ap={key: 10 * FACTOR for key in PEOPLE})
    current['workers'][IDS['tachanka']]['ap'] = THRESHOLD + 11
    return current, qualified


def joint_run(subject, current, qualified, seconds, *, queue=None, contacts=None, clues=None):
    queue = factory.create(subject.building_manufacture_catalog, 'made-gold', 20).queue if queue is None else queue
    return clock.advance(subject, current, {'m': queue}, {}, seconds, qualified, enabled={'m': True}, trading_enabled={},
        hire_pools={'h': contacts or hire.ContactPool(0, F(0))}, hire_enabled={'h': True},
        meeting_pools={'q': clues or meeting.CollectionPool(F(0))}, meeting_enabled={'q': True},
        meeting_sources={'q': {'policy': 'explicit-authored-zero-extras-and-no-tired-collection',
            'room_bonus': F(0), 'worker_bonuses': {IDS['iana']: F(0)}, 'allow_tired': False}},
        workshop_enabled=True, workshop_r6_enabled=True)


def test_provider_fatigue_updates_manufacture_office_and_meeting_in_one_interval():
    subject = joint_source()
    current, qualified = consumer_frame()
    frozen = copy.deepcopy((current, qualified))
    whole = joint_run(subject, current, qualified, 3)
    assert whole.boundaries[0].duration == 1
    assert whole.boundaries[0].became_tired == (IDS['tachanka'],)
    assert whole.queues['m'].progress == F(39, 10)
    assert whole.hire_pools['h'].progress == F(87, 2)
    assert whole.meeting_pools['q'].progress == F(75, 2)
    assert whole.effects.rooms['m'].manufacture_capacity == 0
    assert whole.effects.rooms['h'].hire_speed == F(3, 10)
    assert whole.effects.rooms['q'].meeting_speed == F(3, 20)
    assert whole.frame['workers'][IDS['fuze']]['ap'] == 10 * FACTOR - 47
    first = joint_run(subject, current, qualified, 1)
    second = joint_run(subject, first.frame, qualified, 2, queue=first.queues['m'],
        contacts=first.hire_pools['h'], clues=first.meeting_pools['q'])
    assert whole.frame == second.frame and whole.queues == second.queues
    assert whole.hire_pools == second.hire_pools and whole.meeting_pools == second.meeting_pools
    assert (current, qualified) == frozen


def test_drink_capacity_loss_preserves_existing_stock_and_stops_further_AP_cost():
    subject = joint_source(capacity=1)
    current, qualified = consumer_frame()
    queue = replace(factory.create(subject.building_manufacture_catalog, 'made-gold', 20).queue, output=4, remaining=16)
    result = joint_run(subject, current, qualified, 100, queue=queue)
    assert result.queues['m'].output == 4 and result.queues['m'].remaining == 16
    assert result.queues['m'].progress == F(13, 10)
    assert result.frame['rooms']['m']['status'] == 'STOPPED'
    assert result.frame['workers'][IDS['fuze']]['ap'] == 10 * FACTOR - 15
    assert result.rates[IDS['fuze']] == 0
    assert result.boundaries[0].stopped_rooms == ('m',)


@pytest.mark.parametrize('kind,key,slot', [('HIRE', 'blitz', 'h'), ('MEETING', 'iana', 'q')])
def test_r6_effects_still_require_their_continuous_consumer(kind, key, slot):
    current, qualified = control_frame()
    current['rooms'][slot] = {'kind': kind, 'level': 1, 'status': 'WORKING', 'comfort': 0}
    current['workers'][IDS[key]].update(slot_id=slot, index=0)
    if key == 'blitz':
        current['workers'][IDS['doc']]['index'] = 1
    with pytest.raises(DomainError) as error:
        run(source(), current, qualified, 1)
    assert error.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'
