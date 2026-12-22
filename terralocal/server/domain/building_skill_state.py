"""Canonical v4 fixed-skill sources, preserving the underlying ordinary queues."""
import copy
from fractions import Fraction
from types import SimpleNamespace

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain import building_trading_state as trading
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

MANUFACTURE_SCHEMA = 'building-fixed-skill-manufacture-v1'
TRADING_SCHEMA = 'building-fixed-skill-trade-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v4'
POLICY = {'scope': 'fixed-skills-joint-manufacture-trading-ap', 'new_operator_ap': 'explicit-zero',
    'new_facility': 'inactive-until-declared', 'choice_source': 'local-per-station-stdlib-v1',
    'skill_effects_included': True, 'all_catalog_skills_supported': False,
    'missing_consumers': 'reject', 'positive_work_ap_regime': 'unverified-reject',
    'coincident_order_start': 'after-endpoint-ap-and-capacity'}


def is_state(value):
    return type(value) is dict and value.get('schema') in {MANUFACTURE_SCHEMA, TRADING_SCHEMA}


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
        source.staff.active_buffs(qualification['char_id'], phase=qualification['phase'], level=qualification['level'])
    return copy.deepcopy(value)


def pack(data, base, binding):
    if type(base) is not dict or base.get('schema') not in {production.SCHEMA, trading.SCHEMA}:
        raise _bad()
    production.unpack(data, base)
    value = copy.deepcopy(base)
    value['schema'] = TRADING_SCHEMA if base['schema'] == trading.SCHEMA else MANUFACTURE_SCHEMA
    value['skill_context'] = _context(data, binding)
    return value


def unpack(data, value):
    if not is_state(value) or 'skill_context' not in value:
        raise _bad()
    binding = _context(data, value['skill_context'])
    base = {key: copy.deepcopy(item) for key, item in value.items() if key != 'skill_context'}
    base['schema'] = trading.SCHEMA if value['schema'] == TRADING_SCHEMA else production.SCHEMA
    production.unpack(data, base)
    if not same_json_value(pack(data, base, binding), value):
        raise _bad()
    return base, binding


def with_members(data, value, members):
    base, _ = unpack(data, value)
    return pack(data, base, context(data, members))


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
    _, _, qualified, queues, enabled, stations, trading_enabled = _inputs(data, frame, value)
    return clock.advance(data, frame, queues, stations, seconds, qualified,
        enabled=enabled, trading_enabled=trading_enabled)


def forecast(data, frame, value, seconds):
    base, binding, qualified, queues, enabled, stations, trading_enabled = _inputs(data, frame, value)
    result = clock.advance(data, frame, queues, stations, seconds, qualified,
        enabled=enabled, trading_enabled=trading_enabled)
    manufacturing = production.pack(data, result.queues, enabled)
    underlying = (trading.pack(data, manufacturing, result.trading, trading_enabled)
        if base['schema'] == trading.SCHEMA else manufacturing)
    return production.Projection(result.frame, result.rates, pack(data, underlying, binding))


def rebind(data, frame, value):
    base, binding = unpack(data, value)
    return pack(data, production.rebind(data, frame, base), binding)


def normalize(data, frame, value):
    return forecast(data, frame, rebind(data, frame, value), 0)


def input_signature(value):
    base = {key: copy.deepcopy(item) for key, item in value.items() if key != 'skill_context'}
    base['schema'] = trading.SCHEMA if value['schema'] == TRADING_SCHEMA else production.SCHEMA
    return {'schema': value['schema'], 'skill_context': copy.deepcopy(value['skill_context']),
        'base': production.input_signature(base)}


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
    return normalize(data, frame, pack(data, base, binding))


def adopt(data, frame, value, members, action):
    if (is_state(value) or not production.is_joint({'schema': production.descriptor(value)[0]})
            or type(action) is not dict or set(action) != {'op', 'reason', 'catalog_hash'} or action['op'] != 'ADOPT'
            or type(action['reason']) is not str or not action['reason'].strip() or len(action['reason']) > 500
            or action['catalog_hash'] != _catalog(data).hash):
        raise _bad()
    return normalize(data, frame, pack(data, value, context(data, members)))


def manufacture_action(data, frame, value, action):
    base, binding = unpack(data, value)
    capacity = 0
    if action.get('op') == 'ACCELERATE':
        projected = details(data, frame, value, 0)
        slot = action.get('slot_id')
        if slot in projected.effects.rooms:
            capacity = projected.effects.rooms[slot].manufacture_capacity
    def normalizer(data, after, underlying):
        return normalize(data, after, pack(data, underlying, binding))
    return production.transition(data, frame, base, action, normalizer=normalizer, capacity_bonus=capacity)


def trading_action(data, frame, value, action):
    base, binding = unpack(data, value)
    capacity = 0
    if action.get('op') == 'ACCELERATE':
        projected = details(data, frame, value, 0)
        slot = action.get('slot_id')
        if slot in projected.effects.rooms:
            capacity = projected.effects.rooms[slot].trading_limit
    def normalizer(data, after, underlying):
        return normalize(data, after, pack(data, underlying, binding))
    return trading.transition(data, frame, base, action, normalizer=normalizer, capacity_bonus=capacity)


def unchanged(data, frame, state):
    return SimpleNamespace(frame=frame, production=state, rates={})


def bonuses(data, frame, value):
    return details(data, frame, value, 0).effects


def deadlines(data, frame, value):
    """Conservative finite bound, then exact first-stop events from this same clock."""
    _, binding, _, queues, _, _, _ = _inputs(data, frame, value)
    source = _catalog(data)
    # Validate the active context before enumerating its individual modifiers.
    details(data, frame, value, 0)
    def worker_effects(ident, kind):
        qualification = binding['qualifications'][ident]
        buffs = source.staff.active_buffs(qualification['char_id'], phase=qualification['phase'],
            level=qualification['level'], room_id=kind)
        return [effect for buff in buffs for effect in source.supported[buff['buffId']]]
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
