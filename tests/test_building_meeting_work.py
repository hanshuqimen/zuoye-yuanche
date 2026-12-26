"""Authored explicit rates exercise the codec, not natural clue generation."""
import copy
import json
from fractions import Fraction as F

import pytest
from test_building_meeting_clock import QUALIFICATIONS, declared, meeting_frame, source
from test_building_skill_effects import CHARS, frame, room

from terralocal.server.domain import building_hire_state as hire
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_meeting_math as math
from terralocal.server.domain import building_meeting_work as work
from terralocal.server.domain import building_power_math as charging
from terralocal.server.domain import building_power_state as power
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_trade_simulation as trading_clock
from terralocal.server.domain import building_trading_state as trade
from terralocal.server.domain.errors import DomainError

MEMBERS = {str(i): {'char_id': char, 'phase': 0, 'level': 1, 'template': None} for i, char in enumerate(CHARS, 1)}


def context(data, state):
    return work.initial(data, state, {'meeting': declared(state)}, QUALIFICATIONS)


def state_value(data, state, *, queues=None, stations=None):
    queues = {} if queues is None else queues
    base = production.pack(data, queues, {slot: True for slot in queues})
    if stations is not None:
        base = trade.pack(data, base, stations, {slot: True for slot in stations})
    return skills.pack(data, base, skills.context(data, MEMBERS),
        power_context=power.pack(data, charging.Battery(10, F(1, 7), 100), room_cut=0, clearing_cut=0, debit_cut=0),
        hire_context=hire.initial(data, state), meeting_context=context(data, state))


def test_exact_progress_and_named_rates_roundtrip_without_mutating_or_defaulting():
    data, state = source(), meeting_frame()
    raw = context(data, state)
    rooms = work.unpack(data, raw)
    rooms['meeting']['pool'] = math.CollectionPool(F(97, 13))
    rooms['meeting']['extra']['worker_bonuses']['1'] = F(-1, 7)
    packed = work.pack(data, rooms)
    frozen = copy.deepcopy(packed)
    assert work.pack(data, work.unpack(data, json.loads(json.dumps(packed)))) == packed == frozen
    args = work.clock_inputs(data, packed, state, QUALIFICATIONS)
    assert args['meeting_pools']['meeting'].progress == F(97, 13)
    assert args['meeting_sources']['meeting']['worker_bonuses'] == {'1': F(-1, 7)}
    assert args['meeting_enabled'] == {'meeting': True}


@pytest.mark.parametrize('trading', [False, True])
def test_v7_descriptor_roundtrip_and_exact_partition_keep_all_contexts(trading):
    data, state = source(), meeting_frame(ap=1)
    value = state_value(data, state, stations={} if trading else None)
    assert production.descriptor(value) == (production.MEETING_TRAJECTORY_SCHEMA, skills.MEETING_POLICY)
    assert production.is_meeting(value) and production.is_hire(value) and production.is_power(value)
    assert production.is_trading(value) == trading
    base, binding = skills.unpack(data, value)
    assert skills.pack(data, base, binding, power_context=value['power_context'],
        hire_context=value['hire_context'], meeting_context=value['meeting_context']) == value
    frozen = copy.deepcopy((state, value))
    whole = production.forecast(data, state, value, 100)
    first = production.forecast(data, state, value, 7)
    second = production.forecast(data, first.frame, first.production, 93)
    assert whole == second and (state, value) == frozen
    assert work.unpack(data, whole.production['meeting_context'])['meeting']['pool'] == math.CollectionPool(F(100), True)
    assert whole.frame['workers']['1']['ap'] == 0
    assert production.input_signature(whole.production) == production.input_signature(value)


@pytest.mark.parametrize('damage', ['catalog', 'source', 'missing-progress', 'noncanonical', 'bool-numerator',
    'bool-denominator', 'negative', 'over-cap', 'wrong-ready', 'ready-int', 'enabled-int', 'level-bool',
    'extra-key', 'missing-worker', 'unknown-worker', 'worker-float', 'policy-empty', 'allow-tired-int', 'char', 'qualification'])
def test_malformed_context_cannot_enter_v7_forecasts(damage):
    data, state = source(), meeting_frame()
    value = state_value(data, state)
    raw, row = value['meeting_context'], value['meeting_context']['rooms']['meeting']
    if damage in {'catalog', 'source'}:
        raw['catalog_hash' if damage == 'catalog' else 'source_identity'] = 'unbound-source'
    elif damage == 'missing-progress':
        row['pool'].pop('progress')
    elif damage == 'noncanonical':
        row['pool']['progress']['denominator'] = 2
    elif damage in {'bool-numerator', 'bool-denominator'}:
        row['pool']['progress'][damage.removeprefix('bool-')] = True
    elif damage in {'negative', 'over-cap'}:
        row['pool']['progress']['numerator'] = -1 if damage == 'negative' else 101
    elif damage in {'wrong-ready', 'ready-int'}:
        row['pool']['ready'] = True if damage == 'wrong-ready' else 0
    elif damage == 'enabled-int':
        row['enabled'] = 1
    elif damage == 'level-bool':
        row['level'] = True
    elif damage == 'extra-key':
        raw['unverified'] = 0
    elif damage == 'missing-worker':
        row['extra']['worker_bonuses'].clear()
    elif damage == 'unknown-worker':
        row['extra']['worker_bonuses']['2'] = {'numerator': 0, 'denominator': 1}
    elif damage == 'worker-float':
        row['extra']['worker_bonuses']['1']['numerator'] = 0.0
    elif damage == 'policy-empty':
        row['extra']['policy'] = ''
    elif damage == 'allow-tired-int':
        row['extra']['allow_tired'] = 1
    elif damage == 'char':
        row['qualifications']['1']['char_id'] = 'char_unavailable'
    else:
        row['qualifications']['1']['level'] = 2
    with pytest.raises(DomainError):
        production.forecast(data, state, value, 1)


@pytest.mark.parametrize('damage', ['missing-meeting', 'missing-hire', 'missing-power', 'v6-downgrade', 'v5-downgrade'])
def test_context_cannot_be_silently_omitted_or_downgraded(damage):
    data, state = source(), meeting_frame()
    value = state_value(data, state)
    if damage.startswith('missing-'):
        value.pop(damage.removeprefix('missing-') + '_context')
    else:
        value['schema'] = skills.HIRE_MANUFACTURE_SCHEMA if damage == 'v6-downgrade' else skills.POWER_MANUFACTURE_SCHEMA
    with pytest.raises(DomainError):
        skills.unpack(data, value)


def test_pause_resume_preserves_progress_and_spends_no_idle_ap():
    data, state = source(), meeting_frame()
    first = production.forecast(data, state, state_value(data, state), 1)
    paused = production.activity(data, first.frame, first.production, {'meeting': 'STOPPED'})
    idle = production.forecast(data, paused.frame, paused.production, 100)
    assert idle.production['meeting_context'] == first.production['meeting_context'] | {
        'rooms': {'meeting': first.production['meeting_context']['rooms']['meeting'] | {'enabled': False}}}
    assert idle.frame['workers']['1']['ap'] == first.frame['workers']['1']['ap']
    resumed = production.activity(data, idle.frame, idle.production, {'meeting': 'WORKING'})
    end = production.forecast(data, resumed.frame, resumed.production, 1)
    assert work.unpack(data, end.production['meeting_context'])['meeting']['pool'].progress == 26
    assert end.frame['workers']['1']['ap'] == 998


@pytest.mark.parametrize('change', ['move', 'swap', 'qualification', 'level', 'removed'])
def test_room_or_worker_source_changes_require_explicit_rebinding(change):
    data, state = source(), meeting_frame()
    raw = context(data, state)
    modified, qualified = copy.deepcopy(state), copy.deepcopy(QUALIFICATIONS)
    if change == 'move':
        modified['workers']['1']['slot_id'], modified['workers']['1']['index'] = '', -1
    elif change == 'swap':
        modified['workers']['1']['slot_id'], modified['workers']['1']['index'] = '', -1
        modified['workers']['2']['slot_id'], modified['workers']['2']['index'] = 'meeting', 0
    elif change == 'qualification':
        qualified['1']['level'] = 2
    elif change == 'level':
        modified['rooms']['meeting']['level'] = 2
    else:
        modified['rooms'].pop('meeting')
        modified['workers']['1']['slot_id'], modified['workers']['1']['index'] = '', -1
    frozen = copy.deepcopy(raw)
    with pytest.raises(DomainError) as error:
        work.rebind(data, raw, modified, qualified)
    assert error.value.code == ('BUILDING_MEETING_ROOM_IN_USE' if change == 'removed' else 'BUILDING_MEETING_RATE_REBIND_REQUIRED')
    assert raw == frozen


def test_new_rooms_are_uninitialized_and_cannot_implicitly_enable_or_reset_existing_progress():
    data, state = source(), meeting_frame()
    raw = context(data, state)
    rooms = work.unpack(data, raw)
    rooms['meeting']['pool'] = math.CollectionPool(F(1, 7))
    raw = work.pack(data, rooms)
    modified = copy.deepcopy(state)
    modified['rooms']['new'] = room('MEETING')  # Authored codec scope, not a real second-room claim.
    rebound = work.rebind(data, raw, modified, QUALIFICATIONS)
    decoded = work.unpack(data, rebound)
    assert decoded['meeting'] == rooms['meeting']
    assert decoded['new'] == {'level': 1, 'pool': None, 'enabled': False, 'extra': None, 'qualifications': {}}
    with pytest.raises(DomainError):
        work.activity(data, rebound, {'new': 'WORKING'})


def test_qualification_changes_away_from_meeting_preserve_bound_worker_but_bound_changes_reject():
    data, state = source(), meeting_frame()
    value = state_value(data, state)
    members = copy.deepcopy(MEMBERS)
    members['2']['level'] = 2
    updated = skills.with_members(data, value, members)
    assert updated['meeting_context'] == value['meeting_context']
    members['1']['level'] = 2
    with pytest.raises(DomainError) as error:
        skills.with_members(data, updated, members)
    assert error.value.code == 'BUILDING_MEETING_RATE_REBIND_REQUIRED'


def test_factory_and_trade_acceleration_preserve_meeting_source_and_shared_wallet():
    data = source()
    state = frame({'meeting': room('MEETING'), 'factory': room('MANUFACTURE'), 'trade': room('TRADING')},
        ['meeting', 'factory', 'trade'], balances=(1000, 1000, 1000))
    queue = factory.create(data.building_manufacture_catalog, 'made-gold', 10).queue
    station = trading_clock.create_station(data.building_trading_catalog, 'O_GOLD', 1, '02' * 32)
    value = state_value(data, state, queues={'factory': queue}, stations={'trade': station})
    first = production.forecast(data, state, value, 1)
    sped, _ = production.transition(data, first.frame, first.production,
        {'op': 'ACCELERATE', 'slot_id': 'factory', 'cost': 1})
    assert sped.production['meeting_context'] == first.production['meeting_context']
    order = trade.unpack(data, sped.production)[1]['trade'].queue.pending.order.inst_id
    traded, _, _ = trade.transition(data, sped.frame, sped.production,
        {'op': 'ACCELERATE', 'slot_id': 'trade', 'order_id': order, 'cost': 1})
    assert traded.production['meeting_context'] == first.production['meeting_context']
    assert traded.production['hire_context'] == first.production['hire_context']
    assert power.unpack(data, traded.production['power_context']).value == power.unpack(data, first.production['power_context']).value - 2
    assert traded.frame['workers'] == first.frame['workers'] and production.is_meeting(traded.production)


def test_initialization_requires_every_assigned_qualification_and_explicit_rate():
    data, state = source(), meeting_frame()
    with pytest.raises(DomainError):
        work.initial(data, state, {}, QUALIFICATIONS)
    with pytest.raises(DomainError):
        work.initial(data, state, {'meeting': declared(state)}, {})


def test_room_capacity_and_duplicate_worker_claims_reject_before_projection():
    data, state = source(), meeting_frame()
    rooms = work.unpack(data, context(data, state))
    rooms['other'] = copy.deepcopy(rooms['meeting'])
    with pytest.raises(DomainError):
        work.pack(data, rooms)
    rooms.pop('other')
    for ident in ('2', '3'):
        rooms['meeting']['qualifications'][ident] = {'char_id': CHARS[int(ident) - 1], 'phase': 0, 'level': 1}
        rooms['meeting']['extra']['worker_bonuses'][ident] = F(0)
    with pytest.raises(DomainError):
        work.pack(data, rooms)
