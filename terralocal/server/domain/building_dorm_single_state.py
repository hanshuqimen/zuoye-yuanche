"""Explicit v17 dorm locks; legacy production state keeps its prior meaning."""
import copy

from terralocal.server.domain import building_dorm_single_clock as clock
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-dorm-single-consumer-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v17'
POLICY = clock.POLICY


def enabled(value):
    return type(value) is dict and 'dorm_single_context' in value


def context(data, board):
    catalog, rules = clock.source(data)
    return {'schema': SCHEMA, 'data_hash': catalog.data_hash, 'catalog_hash': catalog.hash,
        'fixed_catalog_hash': data.building_skill_effects_catalog.hash, 'morale_catalog_hash': rules.hash,
        'policy': copy.deepcopy(POLICY), 'rooms': board.definition()}


def bindings(data, value, members):
    expected = context(data, clock.Board(()))
    if (type(value) is not dict or set(value) != set(expected)
            or not same_json_value({key: item for key, item in value.items() if key != 'rooms'},
                {key: item for key, item in expected.items() if key != 'rooms'})):
        raise clock.bad()
    return context(data, clock.unpack(data, value['rooms'], members))


def clock_inputs(data, frame, value, members):
    if value is None:
        return None
    value = bindings(data, value, members)
    board = clock.unpack(data, value['rooms'], members)
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in members.items()}
    return clock.validate(data, frame, qualified, board)


def rebind(data, frame, value, members, *, steps=()):
    if value is None:
        return None
    value = bindings(data, value, members)
    board = clock.unpack(data, value['rooms'], members)
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in members.items()}
    return context(data, clock.rebind(data, frame, qualified, board, steps=steps))


def projected(data, value, board, members):
    if value is None:
        if board is not None:
            raise clock.bad()
        return None
    bindings(data, value, members)
    if type(board) is not clock.Board:
        raise clock.bad()
    return context(data, board)


def staff_steps(records):
    return [{'source_slot': row.definition['source_slot_id'], 'layout': copy.deepcopy(row.definition['layout']),
        'members': {ident: {key: value[key] for key in ('char_id', 'phase', 'level')}
            for ident, value in row.definition['members'].items()}} for row in records]


def input_signature(value):
    result = copy.deepcopy(value)
    for room in result['rooms'].values():
        room.pop('target')  # A full-AP retarget belongs to observation, not a new input.
    return result


def action(data, frame, value, members, command):
    from terralocal.server.domain import building_production_state as production
    from terralocal.server.domain import building_skill_state as skills

    if (enabled(value) or type(command) is not dict or set(command) != {'op', 'reason', 'catalog_hash'}
            or command['op'] != 'ADOPT' or type(command['reason']) is not str or not command['reason'].strip()
            or len(command['reason']) > 500 or '\x00' in command['reason']
            or command['catalog_hash'] != clock.source(data)[0].hash):
        raise clock.bad()
    binding = skills.context(data, members)
    if value is None:
        initial, delta = production.transition(data, frame, None, {'op': 'ADOPT', 'reason': command['reason']})
        if delta:
            raise clock.bad()
        frame, value = initial.frame, initial.production
    if skills.is_state(value):
        base, before = skills.unpack(data, value)
        if not same_json_value(before, binding):
            raise clock.bad()
    else:
        base = value
    qualified = {ident: {key: member[key] for key in ('phase', 'level')} for ident, member in binding['qualifications'].items()}
    board = clock.initial(data, frame, qualified)
    wrapped = skills.pack(data, base, binding, power_context=skills._power(value), hire_context=skills._hire(value),
        meeting_context=skills._meeting(value), workshop_context=skills._workshop(value),
        training_context=skills._training(value), worldly_context=skills._worldly(value),
        control_training_context=skills._control_training(value), control_group_context=skills._control_groups(value),
        control_trade_context=skills._control_trade(value), dorm_single_context=context(data, board), control_lda_context=skills._control_lda(value), control_support_context=skills._control_support(value))
    return skills.normalize(data, frame, wrapped)
