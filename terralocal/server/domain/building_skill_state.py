"""Canonical v4 fixed-skill sources, preserving the underlying ordinary queues."""
import copy
from fractions import Fraction
from types import SimpleNamespace

from terralocal.server.domain import building_control_group_state as control_groups
from terralocal.server.domain import building_control_lda_state as control_lda
from terralocal.server.domain import building_control_support_state as control_support
from terralocal.server.domain import building_control_trade_state as control_trade
from terralocal.server.domain import building_control_training_state as control_training
from terralocal.server.domain import building_dorm_single_state as dorm
from terralocal.server.domain import building_hire_state as hire
from terralocal.server.domain import building_meeting_work as meeting
from terralocal.server.domain import building_power_state as power
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_trading_state as trading
from terralocal.server.domain import building_training_state as training
from terralocal.server.domain import building_workshop_state as workshop
from terralocal.server.domain import building_worldly_state as worldly
from terralocal.server.domain import building_zero_normalization as zero_normalization
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

MANUFACTURE_SCHEMA = 'building-fixed-skill-manufacture-v1'
TRADING_SCHEMA = 'building-fixed-skill-trade-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v4'
POWER_MANUFACTURE_SCHEMA = 'building-power-skill-manufacture-v1'
POWER_TRADING_SCHEMA = 'building-power-skill-trade-v1'
POWER_TRAJECTORY_SCHEMA = 'building-production-morale-v5'
HIRE_MANUFACTURE_SCHEMA = 'building-office-skill-manufacture-v1'
HIRE_TRADING_SCHEMA = 'building-office-skill-trade-v1'
HIRE_TRAJECTORY_SCHEMA = 'building-production-morale-v6'
MEETING_MANUFACTURE_SCHEMA = 'building-meeting-skill-manufacture-v1'
MEETING_TRADING_SCHEMA = 'building-meeting-skill-trade-v1'
MEETING_TRAJECTORY_SCHEMA = 'building-production-morale-v7'
POLICY = {'scope': 'fixed-skills-joint-manufacture-trading-ap', 'new_operator_ap': 'explicit-zero',
    'new_facility': 'inactive-until-declared', 'choice_source': 'local-per-station-stdlib-v1',
    'skill_effects_included': True, 'all_catalog_skills_supported': False,
    'missing_consumers': 'reject', 'positive_work_ap_regime': 'unverified-reject',
    'coincident_order_start': 'after-endpoint-ap-and-capacity'}
POWER_POLICY = {**POLICY, 'scope': 'fixed-skills-joint-manufacture-trading-power-ap',
    'drone_wallet': 'shared-construction-ledger', 'charging_phase': 'exact-rational-always-running'}
HIRE_POLICY = {**POWER_POLICY, 'scope': 'fixed-skills-joint-manufacture-trading-power-office-ap',
    'office_initial_balance': 'zero-at-explicit-adoption', 'office_full': 'stop-work-and-ap-without-banked-time'}
MEETING_POLICY = {**HIRE_POLICY, 'scope': 'fixed-skills-joint-manufacture-trading-power-office-meeting-ap',
    'meeting_initial_progress': 'zero-at-explicit-adoption', 'meeting_full': 'one-pending-without-banked-time',
    'meeting_extra_rates': 'explicit-qualification-bound-source', 'meeting_draw': 'separate-source-required'}


def is_state(value):
    return type(value) is dict and value.get('schema') in {
        MANUFACTURE_SCHEMA, TRADING_SCHEMA, POWER_MANUFACTURE_SCHEMA, POWER_TRADING_SCHEMA,
        HIRE_MANUFACTURE_SCHEMA, HIRE_TRADING_SCHEMA, MEETING_MANUFACTURE_SCHEMA, MEETING_TRADING_SCHEMA}


def is_power(value):
    return type(value) is dict and value.get('schema') in {
        POWER_MANUFACTURE_SCHEMA, POWER_TRADING_SCHEMA, HIRE_MANUFACTURE_SCHEMA, HIRE_TRADING_SCHEMA,
        MEETING_MANUFACTURE_SCHEMA, MEETING_TRADING_SCHEMA}


def is_hire(value):
    return type(value) is dict and value.get('schema') in {
        HIRE_MANUFACTURE_SCHEMA, HIRE_TRADING_SCHEMA, MEETING_MANUFACTURE_SCHEMA, MEETING_TRADING_SCHEMA}


def is_meeting(value):
    return type(value) is dict and value.get('schema') in {MEETING_MANUFACTURE_SCHEMA, MEETING_TRADING_SCHEMA}


def _meeting(value):
    if is_meeting(value) and 'meeting_context' not in value:
        raise _bad()
    return value['meeting_context'] if is_meeting(value) else None


def _hire(value):
    if is_hire(value) and 'hire_context' not in value:
        raise _bad()
    return value['hire_context'] if is_hire(value) else None


def _power(value):
    if is_power(value) and 'power_context' not in value:
        raise _bad()
    return value['power_context'] if is_power(value) else None


def _workshop(value):
    return value['workshop_context'] if workshop.enabled(value) else None


def _training(value):
    return value['training_context'] if training.enabled(value) else None


def _worldly(value):
    return value['worldly_context'] if worldly.enabled(value) else None


def _control_support(value):
    return value['control_support_context'] if control_support.enabled(value) else None


def _control_lda(value):
    return value['control_lda_context'] if control_lda.enabled(value) else None


def _dorm(value):
    return value['dorm_single_context'] if dorm.enabled(value) else None


def _control_trade(value):
    return value['control_trade_context'] if control_trade.enabled(value) else None


def _control_groups(value):
    return value['control_group_context'] if control_groups.enabled(value) else None


def _control_training(value):
    return value['control_training_context'] if control_training.enabled(value) else None


def _bad():
    return DomainError('BUILDING_SKILL_SOURCE_INVALID', '技能联合来源、养成资格或队列状态不匹配', 503)


def _catalog(data):
    source = getattr(data, 'building_skill_effects_catalog', None)
    if source is None:
        raise DomainError('BUILDING_SKILLS_UNAVAILABLE', '当前数据没有匹配的技能效果目录', 501)
    return source


def context(data, members):
    if type(members) is not dict:
        raise _bad()
    qualifications = {}
    for ident, member in members.items():
        if type(member) is not dict or member.get('template') is not None:
            raise _bad()
        qualifications[ident] = {key: member[key] for key in ('char_id', 'phase', 'level')}
    return _context(data, {'catalog_hash': _catalog(data).hash, 'qualifications': qualifications})


def _context(data, value):
    source = _catalog(data)
    if (type(value) is not dict or set(value) != {'catalog_hash', 'qualifications'}
            or value['catalog_hash'] != source.hash or type(value['qualifications']) is not dict):
        raise _bad()
    for ident, qualification in value['qualifications'].items():
        if (type(ident) is not str or not ident.isascii() or not ident.isdigit() or str(int(ident)) != ident
                or not 1 <= int(ident) <= 2_147_483_647 or type(qualification) is not dict
                or set(qualification) != {'char_id', 'phase', 'level'}):
            raise _bad()
        source.staff.validate_qualification(qualification['char_id'], phase=qualification['phase'], level=qualification['level'])
    return copy.deepcopy(value)


def pack(data, base, binding, *, power_context=None, hire_context=None, meeting_context=None, workshop_context=None,
         training_context=None, worldly_context=None, control_training_context=None, control_group_context=None, control_trade_context=None, dorm_single_context=None, control_lda_context=None, control_support_context=None):
    if type(base) is not dict or base.get('schema') not in {production.SCHEMA, trading.SCHEMA}:
        raise _bad()
    production.unpack(data, base)
    value = copy.deepcopy(base)
    value['schema'] = TRADING_SCHEMA if base['schema'] == trading.SCHEMA else MANUFACTURE_SCHEMA
    value['skill_context'] = _context(data, binding)
    if power_context is not None:
        power.unpack(data, power_context)
        value['schema'] = POWER_TRADING_SCHEMA if base['schema'] == trading.SCHEMA else POWER_MANUFACTURE_SCHEMA
        value['power_context'] = copy.deepcopy(power_context)
    if hire_context is not None:
        if power_context is None:
            raise _bad()
        hire.unpack(data, hire_context)
        value['schema'] = HIRE_TRADING_SCHEMA if base['schema'] == trading.SCHEMA else HIRE_MANUFACTURE_SCHEMA
        value['hire_context'] = copy.deepcopy(hire_context)
    if meeting_context is not None:
        if hire_context is None:
            raise _bad()
        meeting.bindings(data, meeting_context, value['skill_context']['qualifications'])
        value['schema'] = MEETING_TRADING_SCHEMA if base['schema'] == trading.SCHEMA else MEETING_MANUFACTURE_SCHEMA
        value['meeting_context'] = copy.deepcopy(meeting_context)
    if workshop_context is not None:
        value['workshop_context'] = workshop.bindings(data, workshop_context, value['skill_context']['qualifications'])
    if training_context is not None:
        value['training_context'] = training.bindings(data, training_context, value['skill_context']['qualifications'])
    if worldly_context is not None:
        value['worldly_context'] = worldly.bindings(data, worldly_context)
    if training.worldly_enabled(value) and not worldly.enabled(value):
        raise worldly.bad()
    if control_training_context is not None:
        value['control_training_context'] = control_training.bindings(data, control_training_context)
    if control_group_context is not None:
        value['control_group_context'] = control_groups.bindings(data, control_group_context)
    if control_trade_context is not None:
        if not production.is_trading(value):
            raise control_trade.bad()
        value['control_trade_context'] = control_trade.bindings(data, control_trade_context, _control_groups(value))
    if dorm_single_context is not None:
        value['dorm_single_context'] = dorm.bindings(data, dorm_single_context, value['skill_context']['qualifications'])
    if control_lda_context is not None:
        value['control_lda_context'] = control_lda.bindings(data, control_lda_context)
    if control_support_context is not None:
        value['control_support_context'] = control_support.bindings(data, control_support_context)
    return value


def unpack(data, value):
    if not is_state(value) or 'skill_context' not in value:
        raise _bad()
    binding = _context(data, value['skill_context'])
    base = {key: copy.deepcopy(item) for key, item in value.items()
        if key not in {'skill_context', 'power_context', 'hire_context', 'meeting_context', 'workshop_context', 'training_context', 'worldly_context', 'control_training_context', 'control_group_context', 'control_trade_context', 'dorm_single_context', 'control_lda_context', 'control_support_context'}}
    base['schema'] = trading.SCHEMA if value['schema'] in {
        TRADING_SCHEMA, POWER_TRADING_SCHEMA, HIRE_TRADING_SCHEMA, MEETING_TRADING_SCHEMA} else production.SCHEMA
    production.unpack(data, base)
    if not same_json_value(pack(data, base, binding, power_context=_power(value), hire_context=_hire(value),
            meeting_context=_meeting(value), workshop_context=_workshop(value), training_context=_training(value),
            worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)), value):
        raise _bad()
    return base, binding


def with_members(data, value, members):
    base, before = unpack(data, value)
    binding = context(data, members)
    instant = workshop.rebind(data, _workshop(value), binding['qualifications']) if workshop.enabled(value) else None
    return pack(data, base, binding, power_context=_power(value), hire_context=_hire(value),
        meeting_context=_meeting(value), workshop_context=instant,
        training_context=training.with_members(data, _training(value), before['qualifications'], binding['qualifications']),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value))


def _inputs(data, frame, value):
    base, binding = unpack(data, value)
    qualifications = binding['qualifications']
    if (set(qualifications) != set(frame['workers'])
            or any(worker['char_id'] != qualifications[ident]['char_id'] for ident, worker in frame['workers'].items())):
        raise _bad()
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in qualifications.items()}
    queues, enabled = production.unpack(data, base)
    if base['schema'] == trading.SCHEMA:
        _, stations, trading_enabled = trading.unpack(data, base)
    else:
        slots = trading.slots(frame)
        stations, trading_enabled = {slot: None for slot in slots}, {slot: False for slot in slots}
    return base, binding, qualified, queues, enabled, stations, trading_enabled


def details(data, frame, value, seconds):
    _, binding, qualified, queues, enabled, stations, trading_enabled = _inputs(data, frame, value)
    return clock.advance(data, frame, queues, stations, seconds, qualified,
        enabled=enabled, trading_enabled=trading_enabled,
        labor=power.unpack(data, value['power_context']) if is_power(value) else None,
        **(hire.clock_inputs(data, _hire(value), frame) if is_hire(value) else {}),
        **(meeting.clock_inputs(data, _meeting(value), frame, qualified) if is_meeting(value) else {}),
        workshop_enabled=workshop.enabled(value), workshop_selection_enabled=workshop.selection_enabled(value),
        workshop_family_enabled=workshop.family_enabled(value), workshop_environment_enabled=workshop.environment_enabled(value),
        workshop_outcome_enabled=workshop.outcome_enabled(value), workshop_original_cost_enabled=workshop.original_cost_enabled(value),
        workshop_r6_enabled=workshop.r6_enabled(value), workshop_bonus_enabled=workshop.bonus_enabled(value),
        training_station=training.clock_inputs(data, frame, _training(value), binding['qualifications']),
        worldly_enabled=worldly.enabled(value), control_training_enabled=control_training.enabled(value), control_groups_enabled=control_groups.enabled(value), control_trade_enabled=control_trade.enabled(value), control_lda_enabled=control_lda.enabled(value), control_support_enabled=control_support.enabled(value),
        dorm_state=dorm.clock_inputs(data, frame, _dorm(value), binding['qualifications']))


def forecast(data, frame, value, seconds):
    ticket = zero_normalization.begin(data, frame, value, seconds)
    base, binding, qualified, queues, enabled, stations, trading_enabled = _inputs(data, frame, value)
    result = clock.advance(data, frame, queues, stations, seconds, qualified,
        enabled=enabled, trading_enabled=trading_enabled,
        labor=power.unpack(data, value['power_context']) if is_power(value) else None,
        **(hire.clock_inputs(data, _hire(value), frame) if is_hire(value) else {}),
        **(meeting.clock_inputs(data, _meeting(value), frame, qualified) if is_meeting(value) else {}),
        workshop_enabled=workshop.enabled(value), workshop_selection_enabled=workshop.selection_enabled(value),
        workshop_family_enabled=workshop.family_enabled(value), workshop_environment_enabled=workshop.environment_enabled(value),
        workshop_outcome_enabled=workshop.outcome_enabled(value), workshop_original_cost_enabled=workshop.original_cost_enabled(value),
        workshop_r6_enabled=workshop.r6_enabled(value), workshop_bonus_enabled=workshop.bonus_enabled(value),
        training_station=training.clock_inputs(data, frame, _training(value), binding['qualifications']),
        worldly_enabled=worldly.enabled(value), control_training_enabled=control_training.enabled(value), control_groups_enabled=control_groups.enabled(value), control_trade_enabled=control_trade.enabled(value), control_lda_enabled=control_lda.enabled(value), control_support_enabled=control_support.enabled(value),
        dorm_state=dorm.clock_inputs(data, frame, _dorm(value), binding['qualifications']))
    manufacturing = production.pack(data, result.queues, enabled)
    underlying = (trading.pack(data, manufacturing, result.trading, trading_enabled)
        if base['schema'] == trading.SCHEMA else manufacturing)
    charging = power.replace(data, value['power_context'], result.labor.battery) if is_power(value) else None
    office = hire.projected(data, _hire(value), result.hire_pools) if is_hire(value) else None
    collection = meeting.projected(data, _meeting(value), result.meeting_pools) if is_meeting(value) else None
    projected = production.Projection(result.frame, result.rates,
        pack(data, underlying, binding, power_context=charging, hire_context=office, meeting_context=collection,
            workshop_context=_workshop(value),
            training_context=training.projected(data, _training(value), result.training, binding['qualifications']),
            worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=dorm.projected(data, _dorm(value), result.dorm, binding['qualifications']), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))
    return zero_normalization.finish(ticket, projected)


def rebind(data, frame, value, *, staff_steps=()):
    base, binding = unpack(data, value)
    office = hire.rebind(data, _hire(value), frame) if is_hire(value) else None
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in binding['qualifications'].items()}
    collection = meeting.rebind(data, _meeting(value), frame, qualified) if is_meeting(value) else None
    return pack(data, production.rebind(data, frame, base), binding, power_context=_power(value),
        hire_context=office, meeting_context=collection, workshop_context=_workshop(value),
        training_context=training.rebind(data, _training(value), frame, binding['qualifications']),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=dorm.rebind(data, frame, _dorm(value), binding['qualifications'], steps=staff_steps), control_lda_context=_control_lda(value), control_support_context=_control_support(value))


def normalize(data, frame, value, *, staff_steps=()):
    return forecast(data, frame, rebind(data, frame, value, staff_steps=staff_steps), 0)


def input_signature(value):
    base = {key: copy.deepcopy(item) for key, item in value.items()
        if key not in {'skill_context', 'power_context', 'hire_context', 'meeting_context', 'workshop_context', 'training_context', 'worldly_context', 'control_training_context', 'control_group_context', 'control_trade_context', 'dorm_single_context', 'control_lda_context', 'control_support_context'}}
    base['schema'] = trading.SCHEMA if value['schema'] in {
        TRADING_SCHEMA, POWER_TRADING_SCHEMA, HIRE_TRADING_SCHEMA, MEETING_TRADING_SCHEMA} else production.SCHEMA
    result = {'schema': value['schema'], 'skill_context': copy.deepcopy(value['skill_context']),
        'base': production.input_signature(base)}
    if is_power(value):
        result['power_context'] = power.inputs(value['power_context'])
    if is_hire(value):
        result['hire_context'] = hire.inputs(value['hire_context'])
    if is_meeting(value):
        result['meeting_context'] = meeting.inputs(value['meeting_context'])
    if workshop.enabled(value):
        result['workshop_context'] = copy.deepcopy(_workshop(value))
    if training.enabled(value):
        result['training_context'] = training.inputs(_training(value))
    if worldly.enabled(value):
        result['worldly_context'] = copy.deepcopy(_worldly(value))
    if control_training.enabled(value):
        result['control_training_context'] = copy.deepcopy(_control_training(value))
    if control_groups.enabled(value):
        result['control_group_context'] = copy.deepcopy(_control_groups(value))
    if control_trade.enabled(value):
        result['control_trade_context'] = copy.deepcopy(_control_trade(value))
    if dorm.enabled(value):
        result['dorm_single_context'] = dorm.input_signature(_dorm(value))
    if control_lda.enabled(value):
        result['control_lda_context'] = copy.deepcopy(_control_lda(value))
    if control_support.enabled(value):
        result['control_support_context'] = copy.deepcopy(_control_support(value))
    return result


def activity(data, frame, value, changes):
    base, binding = unpack(data, value)
    factory_flags = base['manufacture']['enabled'] if base['schema'] == trading.SCHEMA else base['enabled']
    for slot, status in changes.items():
        if slot in factory_flags:
            if status not in {'WORKING', 'STOPPED'}:
                raise _bad()
            factory_flags[slot] = status == 'WORKING'
        elif base['schema'] == trading.SCHEMA and slot in base['enabled']:
            if status not in {'WORKING', 'STOPPED'}:
                raise _bad()
            base['enabled'][slot] = status == 'WORKING'
    office = hire.activity(data, _hire(value), changes) if is_hire(value) else None
    collection = meeting.activity(data, _meeting(value), changes) if is_meeting(value) else None
    return normalize(data, frame, pack(data, base, binding, power_context=_power(value),
        hire_context=office, meeting_context=collection, workshop_context=_workshop(value), training_context=_training(value),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def adopt(data, frame, value, members, action):
    if (is_state(value) or not production.is_joint({'schema': production.descriptor(value)[0]})
            or type(action) is not dict or set(action) != {'op', 'reason', 'catalog_hash'} or action['op'] != 'ADOPT'
            or type(action['reason']) is not str or not action['reason'].strip() or len(action['reason']) > 500
            or action['catalog_hash'] != _catalog(data).hash):
        raise _bad()
    return normalize(data, frame, pack(data, value, context(data, members)))


def workshop_action(data, frame, value, members, action):
    selected = type(action) is dict and action.get('op') == 'ADOPT_SELECTION'
    family = type(action) is dict and action.get('op') == 'ADOPT_FAMILY'
    environment = type(action) is dict and action.get('op') == 'ADOPT_ENVIRONMENT'
    outcome = type(action) is dict and action.get('op') == 'ADOPT_OUTCOME'
    original_cost = type(action) is dict and action.get('op') == 'ADOPT_ORIGINAL_COST'
    r6 = type(action) is dict and action.get('op') == 'ADOPT_R6'
    bonus = type(action) is dict and action.get('op') == 'ADOPT_BONUS'
    keys = ({'op', 'reason', 'catalog_hash'} | ({'selection_catalog_hash'} if selected else set())
        | ({'family_catalog_hash'} if family else set()) | ({'environment_catalog_hash'} if environment else set())
        | ({'outcome_catalog_hash'} if outcome else set()) | ({'original_cost_catalog_hash'} if original_cost else set())
        | ({'r6_catalog_hash'} if r6 else set()) | ({'bonus_catalog_hash'} if bonus else set()))
    adopting_extension = selected or family or environment or outcome or original_cost or r6 or bonus
    already_bound = (workshop.selection_enabled(value) if selected else workshop.family_enabled(value) if family
        else workshop.environment_enabled(value) if environment else workshop.outcome_enabled(value) if outcome
        else workshop.original_cost_enabled(value) if original_cost else workshop.r6_enabled(value) if r6
        else workshop.bonus_enabled(value) if bonus else False)
    if (not is_state(value) or type(action) is not dict or set(action) != keys
            or action['op'] not in {'ADOPT', 'ADOPT_SELECTION', 'ADOPT_FAMILY', 'ADOPT_ENVIRONMENT', 'ADOPT_OUTCOME', 'ADOPT_ORIGINAL_COST', 'ADOPT_R6', 'ADOPT_BONUS'}
            or (not workshop.enabled(value) or already_bound if adopting_extension else workshop.enabled(value))
            or type(action['reason']) is not str or not action['reason'].strip()
            or '\x00' in action['reason'] or len(action['reason']) > 500
            or action['catalog_hash'] != workshop.source(data).hash):
        raise workshop.bad()
    if selected and action['selection_catalog_hash'] != workshop.selection_source(data).hash:
        raise workshop.bad()
    if family and action['family_catalog_hash'] != workshop.family_source(data).hash:
        raise workshop.bad()
    if environment and action['environment_catalog_hash'] != workshop.environment_source(data).hash:
        raise workshop.bad()
    if outcome and action['outcome_catalog_hash'] != workshop.outcome_source(data).hash:
        raise workshop.bad()
    if original_cost and action['original_cost_catalog_hash'] != workshop.original_cost_source(data).hash:
        raise workshop.bad()
    if r6 and action['r6_catalog_hash'] != workshop.r6_source(data).hash:
        raise workshop.bad()
    if bonus and action['bonus_catalog_hash'] != workshop.bonus_source(data).hash:
        raise workshop.bad()
    base, binding = unpack(data, value)
    if not same_json_value(binding, context(data, members)):
        raise workshop.bad()
    instant = workshop.context(data, binding['qualifications'],
        selection=selected or workshop.selection_enabled(value), family=family or workshop.family_enabled(value),
        environment=environment or workshop.environment_enabled(value), outcome=outcome or workshop.outcome_enabled(value),
        original_cost=original_cost or workshop.original_cost_enabled(value), r6=r6 or workshop.r6_enabled(value),
        bonus=bonus or workshop.bonus_enabled(value),
        bonus_state=workshop.bonus_source(data).initial() if bonus else value['workshop_context']['bonus']
            if workshop.bonus_enabled(value) else None)
    return normalize(data, frame, pack(data, base, binding, power_context=_power(value),
        hire_context=_hire(value), meeting_context=_meeting(value), workshop_context=instant, training_context=_training(value),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def adopt_power(data, frame, value, members, action):
    office = type(action) is dict and action.get('op') == 'ADOPT_OFFICE'
    keys = {'op', 'reason', 'context'} | ({'office_catalog_hash'} if office else set())
    if (is_power(value) or not production.is_joint({'schema': production.descriptor(value)[0]})
            or type(action) is not dict or set(action) != keys or action['op'] not in {'ADOPT', 'ADOPT_OFFICE'}
            or type(action['reason']) is not str or not action['reason'].strip() or len(action['reason']) > 500):
        raise _bad()
    if office and action['office_catalog_hash'] != hire.source(data).hash:
        raise _bad()
    power.unpack(data, action['context'])
    base, binding = unpack(data, value) if is_state(value) else (value, context(data, members))
    if not same_json_value(binding, context(data, members)):
        raise _bad()
    return normalize(data, frame, pack(data, base, binding, power_context=action['context'],
        hire_context=hire.initial(data, frame) if office else None, workshop_context=_workshop(value), training_context=_training(value),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def hire_action(data, frame, value, action, *, get=None, account_id=None, at=None):
    if type(action) is not dict or type(action.get('op')) is not str:
        raise _bad()
    base, binding = unpack(data, value)
    if action['op'] == 'ADOPT':
        if (not is_power(value) or is_hire(value) or set(action) != {'op', 'reason', 'catalog_hash'}
                or type(action['reason']) is not str or not action['reason'].strip() or len(action['reason']) > 500
                or action['catalog_hash'] != hire.source(data).hash):
            raise _bad()
        office = hire.initial(data, frame)
    else:
        if not is_hire(value) or get is None or account_id is None or at is None:
            raise _bad()
        if action['op'] == 'INITIALIZE':
            office = hire.initialize(data, _hire(value), frame, action, get=get, account_id=account_id, at=at)
        elif action['op'] == 'REFRESH':
            if set(action) != {'op', 'event_id'}:
                raise _bad()
            from terralocal.server.domain.building_hire import refresh_event

            event = refresh_event(data, action['event_id'], get=get, account_id=account_id, at=at)
            office = hire.debit(data, _hire(value), event['office_slot'])
        else:
            raise _bad()
    return normalize(data, frame, pack(data, base, binding, power_context=_power(value), hire_context=office,
        meeting_context=_meeting(value), workshop_context=_workshop(value), training_context=_training(value), worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def meeting_action(data, frame, value, action):
    if (not is_hire(value) or is_meeting(value) or type(action) is not dict
            or set(action) != {'op', 'reason', 'context'} or action['op'] != 'ADOPT'
            or type(action['reason']) is not str or not action['reason'].strip()
            or '\x00' in action['reason'] or len(action['reason']) > 500):
        raise _bad()
    base, binding = unpack(data, value)
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in binding['qualifications'].items()}
    declared = meeting.unpack(data, action['context'])
    if set(declared) != {meeting.source(data)[0].slot_id}:
        raise meeting.bad()
    expected = meeting.initial(data, frame, {slot: row['extra'] for slot, row in declared.items()}, qualified)
    if not same_json_value(expected, action['context']):
        raise meeting.bad()
    return normalize(data, frame, pack(data, base, binding, power_context=_power(value),
        hire_context=_hire(value), meeting_context=expected, workshop_context=_workshop(value), training_context=_training(value),
        worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def labor_action(data, frame, value, action, *, get, account_id, at):
    """Bind room/clearing debits to their existing immutable construction rows."""
    from terralocal.server.domain.building_power_math import Battery
    from terralocal.server.persistence import models as m

    if (not is_power(value) or type(action) is not dict or set(action) != {'op', 'source_id'}
            or action['op'] not in {'ROOM', 'CLEAR'} or type(action['source_id']) is not str):
        raise _bad()
    base, binding = unpack(data, value)
    charging = value['power_context']
    battery = power.unpack(data, charging)
    model = m.BuildingRoomVersion if action['op'] == 'ROOM' else m.BuildingSlotClearing
    row = get(model, action['source_id'])
    if row is None or row.account_id != account_id or row.data_hash != data.building_morale_rules.data_hash:
        raise _bad()
    if action['op'] == 'ROOM':
        if (row.started_at != at or row.sequence != charging['room_cut'] + 1 or row.origin not in {'BUILD', 'UPGRADE'}):
            raise _bad()
        cost, grant, capacity = row.definition['labor'], 0, battery.capacity
        cuts = {'room_cut': row.sequence}
    else:
        if (row.cleared_at != at or row.sequence != charging['clearing_cut'] + 1
                or row.after_version_sequence != charging['room_cut']
                or row.definition['capacity_before'] != battery.capacity):
            raise _bad()
        cost, grant, capacity = row.definition['price']['labor'], row.definition['labor_grant'], row.definition['capacity_after']
        cuts = {'room_cut': row.after_version_sequence + (row.automatic_version_id is not None), 'clearing_cut': row.sequence}
        if row.automatic_version_id is not None:
            automatic = get(m.BuildingRoomVersion, row.automatic_version_id)
            if (automatic is None or automatic.account_id != account_id or automatic.sequence != cuts['room_cut']
                    or automatic.started_at != at or automatic.slot_id != row.slot_id):
                raise _bad()
    if any(type(n) is not int or n < 0 for n in (cost, grant, capacity)) or battery.value < cost:
        raise _bad()
    after = power.replace(data, charging, Battery(battery.value - cost + grant, battery.progress, capacity), **cuts)
    return normalize(data, frame, pack(data, production.rebind(data, frame, base), binding,
        power_context=after, hire_context=_hire(value), meeting_context=_meeting(value), workshop_context=_workshop(value),
        training_context=_training(value), worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))


def manufacture_action(data, frame, value, action):
    base, binding = unpack(data, value)
    capacity = 0
    if action.get('op') == 'ACCELERATE':
        projected = details(data, frame, value, 0)
        slot = action.get('slot_id')
        if slot in projected.effects.rooms:
            capacity = projected.effects.rooms[slot].manufacture_capacity
    charging = power.debit(data, value['power_context'], action['cost']) if is_power(value) and action.get('op') == 'ACCELERATE' else _power(value)
    def normalizer(data, after, underlying):
        return normalize(data, after, pack(data, underlying, binding, power_context=charging, hire_context=_hire(value),
            meeting_context=_meeting(value), workshop_context=_workshop(value), training_context=_training(value), worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))
    return production.transition(data, frame, base, action, normalizer=normalizer, capacity_bonus=capacity)


def trading_action(data, frame, value, action):
    base, binding = unpack(data, value)
    capacity = 0
    if action.get('op') == 'ACCELERATE':
        projected = details(data, frame, value, 0)
        slot = action.get('slot_id')
        if slot in projected.effects.rooms:
            capacity = projected.effects.rooms[slot].trading_limit
    charging = power.debit(data, value['power_context'], action['cost']) if is_power(value) and action.get('op') == 'ACCELERATE' else _power(value)
    def normalizer(data, after, underlying):
        return normalize(data, after, pack(data, underlying, binding, power_context=charging, hire_context=_hire(value),
            meeting_context=_meeting(value), workshop_context=_workshop(value), training_context=_training(value), worldly_context=_worldly(value), control_training_context=_control_training(value), control_group_context=_control_groups(value), control_trade_context=_control_trade(value), dorm_single_context=_dorm(value), control_lda_context=_control_lda(value), control_support_context=_control_support(value)))
    return trading.transition(data, frame, base, action, normalizer=normalizer, capacity_bonus=capacity)


def unchanged(data, frame, state):
    return SimpleNamespace(frame=frame, production=state, rates={})


def bonuses(data, frame, value):
    return details(data, frame, value, 0).effects


def deadlines(data, frame, value):
    """Conservative finite bound, then exact first-stop events from this same clock."""
    _, binding, qualified, queues, _, _, _ = _inputs(data, frame, value)
    source = _catalog(data)
    # Validate the active context before enumerating its individual modifiers.
    details(data, frame, value, 0)
    r6 = workshop.r6_source(data) if workshop.r6_enabled(value) else None
    # A control provider can recover later. The static assigned student count
    # bounds every possible drink state; this is only an ETA horizon, not a grant.
    r6_capacity_bound = 2 * len(r6.state(frame, qualified)['student_worker_ids']) if r6 is not None else 0
    from terralocal.server.gamedata.building_r6_conditions import FUZE

    def worker_buffs(ident, kind):
        qualification = binding['qualifications'][ident]
        return source.staff.active_buffs(qualification['char_id'], phase=qualification['phase'],
            level=qualification['level'], room_id=kind)

    def worker_effects(ident, kind):
        result = []
        for buff in worker_buffs(ident, kind):
            if control_support.enabled(value) and buff['buffId'] in control_support.source(data).rules:
                continue  # Joint validation consumed full meeting/AP terms; neither lowers manufacture rate.
            if control_lda.enabled(value) and buff['buffId'] in control_lda.source(data).rules:
                continue  # Both nonnegative AP terms were validated by the joint clock above.
            if control_trade.enabled(value) and buff['buffId'] in control_trade.source(data).rules:
                continue  # Validated trade-only terms do not lower the manufacture rate bound.
            if control_groups.enabled(value) and buff['buffId'] in control_groups.source(data).rules:
                continue  # Complete source already validated; nonnegative AP cannot lower the proved rate bound.
            if control_training.enabled(value) and buff['buffId'] in control_training.source(data).rules:
                continue  # Current complete scope was already validated above; these only add positive outputs.
            if buff['buffId'] in source.supported:
                result.extend(source.supported[buff['buffId']])
            elif (not worldly.enabled(value) or buff['buffId'] not in (
                    data.building_worldly_catalog.rules.keys() | data.building_worldly_recovery_catalog.rules.keys())) and (
                    r6 is None or buff['buffId'] not in r6.rules):
                raise _bad()
        return result
    global_minimum = min([Fraction(0), *(effect.amount for ident, worker in frame['workers'].items()
        if worker['slot_id'] and frame['rooms'][worker['slot_id']]['kind'] == 'CONTROL'
        for effect in worker_effects(ident, 'CONTROL') if effect.metric == 'global_manufacture_speed')])
    running = [slot for slot in queues if frame['rooms'][slot]['status'] == 'WORKING']
    upper = Fraction(0)
    bounded = set()
    manufacture = production.source(data)
    for slot in running:
        queue = queues[slot]
        recipe = manufacture.recipe(queue.formula_id)
        capacity, speed, _ = manufacture.phase(frame['rooms'][slot]['level'])
        minimum, extra_capacity = speed + global_minimum, 0
        for ident, worker in frame['workers'].items():
            if worker['slot_id'] != slot:
                continue
            for effect in worker_effects(ident, 'MANUFACTURE'):
                if effect.metric == 'manufacture_speed' and recipe.formula_type in effect.targets:
                    minimum += min(Fraction(0), effect.amount)
                elif effect.metric == 'manufacture_capacity':
                    extra_capacity += max(0, int(effect.amount))
            if r6 is not None and any(buff['buffId'] == FUZE for buff in worker_buffs(ident, 'MANUFACTURE')):
                extra_capacity += r6_capacity_bound
        if minimum <= 0:
            continue  # No proved finite ETA; the wire uses its existing -1 sentinel.
        count = min(queue.remaining, max(0, (capacity + extra_capacity) // recipe.weight - queue.output))
        if count:
            upper = max(upper, (count * recipe.cost_point - queue.progress) / minimum)
            bounded.add(slot)
    if not upper:
        return {}
    projected = details(data, frame, value, upper)
    result, elapsed = {}, Fraction(0)
    for boundary in projected.boundaries:
        elapsed += boundary.duration
        for slot in boundary.stopped_rooms:
            if slot in bounded and slot not in result:
                result[slot] = -(-elapsed.numerator // elapsed.denominator)
    return result
