"""Explicit authored rates test one-clue/AP boundaries, not official draw odds."""
import copy
from fractions import Fraction as F

import pytest
from meeting_fixture import tables as meeting_tables
from test_building_skill_effects import QUALIFICATIONS, data, frame, room
from test_building_skill_simulation import edit

from terralocal.server.domain import building_hire_math as hire
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_meeting_math as meeting
from terralocal.server.domain import building_power_math as power
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_hire import HireRules
from terralocal.server.gamedata.building_meeting import MeetingRules
from terralocal.server.gamedata.building_power import PowerRules


def source(assignments=None):
    def inputs(values):
        edit(values)
        table, original = values['building_data'], meeting_tables()
        table['meetingSlotId'] = original['building_data']['meetingSlotId']
        table['meetingData'] = {'basicSpeedBuff': 0.1, 'phases': [
            {'gatheringSpeed': 10, 'friendSlotInc': 1, 'maxVisitorNum': 2} for _ in table['rooms']['MEETING']['phases']]}
        for phase in table['rooms']['MEETING']['phases']:
            phase['maxStationedNum'] = 2
        table['hireData'] = {'basicSpeedBuff': 0.1, 'phases': [
            {'economizeRate': 0, 'refreshTimes': 2, 'resSpeed': 10} for _ in table['rooms']['HIRE']['phases']]}
        table['humanResourceLimit'] = 100
        table['powerData'], table['laborRecoverTime'] = {'basicSpeedBuff': 0.05, 'phases': None}, 10
        values['clue_data'] = copy.deepcopy(original['clue_data'])
        values['clue_data']['cluePointLimit'] = 100
    assignments = [[('MEETING', '进驻会客室时，线索搜集速度提升20%', [])], [], []] if assignments is None else assignments
    value = data(assignments, edit=inputs)
    identity = value.building_morale_rules.data_hash
    value.building_meeting_rules = MeetingRules(value.raw_tables['building_data'], value.raw_tables['clue_data'],
        value.raw_tables['item_table']['items'], data_hash=identity)
    value.building_hire_rules = HireRules(value.raw_tables['building_data'], data_hash=identity)
    value.building_power_rules = PowerRules(value.raw_tables['building_data'], data_hash=identity)
    return value


def meeting_frame(ap=1000):
    return frame({'meeting': room('MEETING')}, ['meeting', '', ''], balances=(ap, 1000, 1000))


def declared(state, *, allow_tired=True, extra=F(0)):
    return {'policy': 'explicit-authored-extra-and-tired-eligibility-not-official', 'room_bonus': extra,
        'worker_bonuses': {ident: F(0) for ident, worker in state['workers'].items() if worker['slot_id'] == 'meeting'},
        'allow_tired': allow_tired}


def run(value, state, seconds, *, pool=meeting.CollectionPool(F(0)), enabled=True, extra=None, **kwargs):
    return clock.advance(value, state, kwargs.pop('queues', {}), kwargs.pop('stations', {}), seconds, QUALIFICATIONS,
        enabled=kwargs.pop('factory_enabled', {}), trading_enabled=kwargs.pop('trading_enabled', {}),
        meeting_pools={'meeting': pool}, meeting_enabled={'meeting': enabled},
        meeting_sources={'meeting': (declared(state) if extra is None else extra) if pool is not None else None}, **kwargs)


def test_exact_single_clue_cap_stops_collection_and_ap_at_one_fraction():
    value, state = source(), meeting_frame()
    frozen = copy.deepcopy(state)
    result = run(value, state, 1000)
    assert result.meeting_pools == {'meeting': meeting.CollectionPool(F(100), True)}
    assert result.clues_completed == {'meeting': 1} and result.clue_deadlines == {'meeting': F(100, 13)}
    assert result.frame['workers']['1']['ap'] == 1000 - F(100, 13)
    assert result.boundaries[0].duration == F(100, 13) and result.boundaries[0].stopped_rooms == ('meeting',)
    assert result.meeting_rates == {'meeting': 0} and result.rates['1'] == 0 and state == frozen


def test_tired_boundary_removes_skill_and_worker_rate_before_finishing():
    result = run(source(), meeting_frame(ap=1), 100)
    assert result.boundaries[0].duration == 1 and result.boundaries[0].became_tired == ('1',)
    assert result.clue_deadlines == {'meeting': F(97, 10)}
    assert result.clues_completed == {'meeting': 1} and result.frame['workers']['1']['ap'] == 0


def test_explicit_no_tired_work_policy_stops_without_completing_or_inventing_extra_time():
    state = meeting_frame(ap=1)
    result = run(source(), state, 100, extra=declared(state, allow_tired=False))
    assert result.meeting_pools['meeting'] == meeting.CollectionPool(F(13), False)
    assert result.clues_completed.get('meeting', 0) == 0 and result.clue_deadlines == {}
    assert result.frame['rooms']['meeting']['status'] == 'STOPPED' and result.meeting_rates['meeting'] == 0


def test_ready_pool_never_banks_idle_time_and_collect_restarts_from_zero():
    value = source()
    result = run(value, meeting_frame(), 1000, pool=meeting.CollectionPool(F(100), True))
    assert result.frame['workers']['1']['ap'] == 1000 and result.clues_completed == {}
    reset = meeting.collect(value.building_meeting_rules, result.meeting_pools['meeting'])
    later = run(value, result.frame, 1, pool=reset)
    assert later.meeting_pools['meeting'] == meeting.CollectionPool(F(13))
    assert later.frame['workers']['1']['ap'] == 999


def test_partitioned_offline_forecasts_preserve_exact_progress_ap_and_completion():
    value, state = source(), meeting_frame(ap=1)
    whole = run(value, state, 100)
    first = run(value, state, 7)
    second = run(value, first.frame, 93, pool=first.meeting_pools['meeting'])
    assert whole.frame == second.frame and whole.meeting_pools == second.meeting_pools
    assert whole.clues_completed['meeting'] == first.clues_completed.get('meeting', 0) + second.clues_completed['meeting']
    assert second.clue_deadlines['meeting'] + 7 == whole.clue_deadlines['meeting']


@pytest.mark.parametrize('case', ['empty', 'disabled', 'uninitialized'])
def test_empty_disabled_and_uninitialized_meeting_do_not_consume_ap_or_progress(case):
    value, state = source(), meeting_frame()
    if case == 'empty':
        state['workers']['1']['slot_id'], state['workers']['1']['index'] = '', -1
    pool = None if case == 'uninitialized' else meeting.CollectionPool(F(1, 3))
    result = run(value, state, 1000, pool=pool, enabled=case not in {'disabled', 'uninitialized'})
    assert result.meeting_pools['meeting'] == pool and result.clues_completed == {}
    assert result.meeting_rates['meeting'] == 0 and result.frame['workers']['1']['ap'] == 1000


@pytest.mark.parametrize('case', ['missing-source', 'wrong-version', 'missing-pool', 'extra-pool',
    'non-bool', 'missing-flags', 'missing-extras', 'missing-worker', 'uninitialized-enabled', 'unknown-extra'])
def test_unbound_source_flags_or_worker_extras_cannot_enter_the_clock(case):
    value, state = source(), meeting_frame()
    pools, flags, extras = {'meeting': meeting.CollectionPool(F(0))}, {'meeting': True}, {'meeting': declared(state)}
    if case == 'missing-source':
        value.building_meeting_rules = None
    elif case == 'wrong-version':
        value.building_meeting_rules = copy.copy(value.building_meeting_rules)
        object.__setattr__(value.building_meeting_rules, 'data_hash', 'different-data')
    elif case == 'missing-pool':
        pools.clear()
    elif case == 'extra-pool':
        pools['phantom'] = meeting.CollectionPool(F(0))
    elif case == 'non-bool':
        flags['meeting'] = 1
    elif case == 'missing-flags':
        flags = None
    elif case == 'missing-extras':
        extras = None
    elif case == 'missing-worker':
        extras['meeting']['worker_bonuses'] = {}
    elif case == 'uninitialized-enabled':
        pools['meeting'], extras['meeting'] = None, None
    else:
        extras['meeting']['guessed_bonus'] = 0
    with pytest.raises(DomainError):
        clock.advance(value, state, {}, {}, 1, QUALIFICATIONS, enabled={}, trading_enabled={},
            meeting_pools=pools, meeting_enabled=flags, meeting_sources=extras)


def test_old_clock_still_rejects_an_unbound_meeting_skill():
    with pytest.raises(DomainError) as error:
        clock.advance(source(), meeting_frame(), {}, {}, 1, QUALIFICATIONS, enabled={}, trading_enabled={})
    assert error.value.code == 'BUILDING_SKILL_CONSUMER_UNAVAILABLE'


def test_zero_speed_resumes_only_after_tired_boundary_and_negative_rate_rejects():
    value = source([[('MEETING', '进驻会客室时，线索搜集速度-110%', [])], [], []])
    result = run(value, meeting_frame(ap=1), 100)
    assert result.clue_deadlines == {'meeting': F(11)}
    negative = source([[('MEETING', '进驻会客室时，线索搜集速度-200%', [])], [], []])
    with pytest.raises(DomainError) as error:
        run(negative, meeting_frame(), 1)
    assert error.value.code == 'BUILDING_MEETING_RATE_UNVERIFIED'


@pytest.mark.parametrize('pool', [meeting.CollectionPool(F(-1)), meeting.CollectionPool(F(101)),
    meeting.CollectionPool(F(100), False), meeting.CollectionPool(F(99), True),
    meeting.CollectionPool(True), meeting.CollectionPool(0.5), meeting.CollectionPool(F(0), 1)])
def test_invalid_ready_or_progress_never_becomes_an_extra_completion(pool):
    with pytest.raises(DomainError):
        meeting.advance(source().building_meeting_rules, pool, 100, 10)


def test_declared_worker_extras_follow_the_actual_active_staff_set():
    value, state = source([[], [], []]), meeting_frame(ap=1)
    extra = declared(state, extra=F(1, 5))
    extra['worker_bonuses']['1'] = F(3, 10)
    result = run(value, state, 2, extra=extra)
    # First second: 10*(1+.1+.2+.3)=16; second: tired worker loses .1+.3.
    assert result.meeting_pools['meeting'] == meeting.CollectionPool(F(28))
    assert result.meeting_rates['meeting'] == 12 and result.frame['workers']['1']['ap'] == 0


def test_extra_rates_require_an_explicit_policy_and_exact_bounded_numbers():
    state, value = meeting_frame(), source()
    for key, invalid in [('policy', ''), ('policy', '   '), ('room_bonus', 0.1), ('room_bonus', F(1001)), ('allow_tired', 1)]:
        extra = declared(state)
        extra[key] = invalid
        with pytest.raises(DomainError):
            run(value, state, 1, extra=extra)


def test_meeting_cap_shares_one_clock_with_office_factory_and_power_without_charging_ap_twice():
    value = source()
    state = frame({'meeting': room('MEETING'), 'office': room('HIRE'), 'factory': room('MANUFACTURE'),
        'power': room('POWER')}, ['meeting', 'office', 'factory'], balances=(1000, 1000, 1000))
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    result = run(value, state, 20, queues={'factory': queue}, factory_enabled={'factory': True},
        hire_pools={'office': hire.ContactPool(0, F(0))}, hire_enabled={'office': True}, labor=power.Battery(0, F(0), 100))
    assert result.clue_deadlines == {'meeting': F(100, 13)} and result.meeting_pools['meeting'].ready
    assert result.hire_pools['office'] == hire.ContactPool(2, F(0))
    assert result.frame['workers']['1']['ap'] == 1000 - F(100, 13)
    assert result.frame['workers']['2']['ap'] == 1000 - F(200, 11)
    assert result.frame['workers']['3']['ap'] == 980 and result.queues['factory'].progress == F(101, 5)
    assert result.labor.battery == power.Battery(2, F(0), 100)
