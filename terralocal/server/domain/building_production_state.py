"""Canonical joint state and replayable queue commands for AP trajectory v2."""
import copy
from dataclasses import dataclass

from terralocal.server.domain import building_base_simulation as simulation
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_zero_normalization as zero_normalization
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-manufacture-state-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v2'
TRADING_TRAJECTORY_SCHEMA = 'building-production-morale-v3'
SKILL_TRAJECTORY_SCHEMA = 'building-production-morale-v4'
POWER_TRAJECTORY_SCHEMA = 'building-production-morale-v5'
HIRE_TRAJECTORY_SCHEMA = 'building-production-morale-v6'
MEETING_TRAJECTORY_SCHEMA = 'building-production-morale-v7'
WORKSHOP_TRAJECTORY_SCHEMA = 'building-production-morale-v8'
TRAINING_TRAJECTORY_SCHEMA = 'building-production-morale-v9'
TRAINING_CARRY_TRAJECTORY_SCHEMA = 'building-production-morale-v10'
TRAINING_GROUP_TRAJECTORY_SCHEMA = 'building-production-morale-v11'
WORLDLY_TRAJECTORY_SCHEMA = 'building-production-morale-v12'
WORLDLY_TRAINING_TRAJECTORY_SCHEMA = 'building-production-morale-v13'
CONTROL_TRAINING_TRAJECTORY_SCHEMA = 'building-production-morale-v14'
CONTROL_GROUP_TRAJECTORY_SCHEMA = 'building-production-morale-v15'
CONTROL_TRADE_TRAJECTORY_SCHEMA = 'building-production-morale-v16'
DORM_SINGLE_TRAJECTORY_SCHEMA = 'building-production-morale-v17'
CONTROL_LDA_TRAJECTORY_SCHEMA = 'building-production-morale-v18'
CONTROL_SUPPORT_TRAJECTORY_SCHEMA = 'building-production-morale-v19'
TRADING_STATE_SCHEMA = 'building-manufacture-trading-state-v1'
POLICY = {'scope': 'base-only-joint-manufacture', 'new_operator_ap': 'explicit-zero',
          'new_facility': 'inactive-until-declared', 'skill_effects_included': False}


def is_joint(definition):
    return type(definition) is dict and definition.get('schema') in {
        TRAJECTORY_SCHEMA, TRADING_TRAJECTORY_SCHEMA, SKILL_TRAJECTORY_SCHEMA, POWER_TRAJECTORY_SCHEMA,
        HIRE_TRAJECTORY_SCHEMA, MEETING_TRAJECTORY_SCHEMA, WORKSHOP_TRAJECTORY_SCHEMA, TRAINING_TRAJECTORY_SCHEMA,
        TRAINING_CARRY_TRAJECTORY_SCHEMA, TRAINING_GROUP_TRAJECTORY_SCHEMA, WORLDLY_TRAJECTORY_SCHEMA,
        WORLDLY_TRAINING_TRAJECTORY_SCHEMA, CONTROL_TRAINING_TRAJECTORY_SCHEMA, CONTROL_GROUP_TRAJECTORY_SCHEMA,
        CONTROL_TRADE_TRAJECTORY_SCHEMA, DORM_SINGLE_TRAJECTORY_SCHEMA, CONTROL_LDA_TRAJECTORY_SCHEMA, CONTROL_SUPPORT_TRAJECTORY_SCHEMA}


def is_meeting(state):
    from terralocal.server.domain.building_skill_state import is_meeting as collecting

    return collecting(state)


def is_hire(state):
    from terralocal.server.domain.building_skill_state import is_hire as office

    return office(state)


def is_power(state):
    from terralocal.server.domain.building_skill_state import is_power as powered

    return powered(state)


def is_skilled(state):
    from terralocal.server.domain.building_skill_state import is_state

    return is_state(state)


def is_trading(state):
    from terralocal.server.domain.building_skill_state import (
        HIRE_TRADING_SCHEMA,
        MEETING_TRADING_SCHEMA,
        POWER_TRADING_SCHEMA,
    )
    from terralocal.server.domain.building_skill_state import TRADING_SCHEMA as skilled_trading

    return type(state) is dict and state.get('schema') in {
        TRADING_STATE_SCHEMA, skilled_trading, POWER_TRADING_SCHEMA, HIRE_TRADING_SCHEMA, MEETING_TRADING_SCHEMA}


def descriptor(state):
    from terralocal.server.domain import building_control_group_state as control_groups
    from terralocal.server.domain import building_control_lda_state as control_lda
    from terralocal.server.domain import building_control_support_state as control_support
    from terralocal.server.domain import building_control_trade_state as control_trade
    from terralocal.server.domain import building_control_training_state as control_training
    from terralocal.server.domain import building_dorm_single_state as dorm
    from terralocal.server.domain import building_training_state as training
    from terralocal.server.domain import building_workshop_state as workshop
    from terralocal.server.domain import building_worldly_state as worldly

    if control_support.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'control_support_context'}
        _, policy = descriptor(underlying)
        return CONTROL_SUPPORT_TRAJECTORY_SCHEMA, {**policy, 'control_support_consumer': copy.deepcopy(control_support.POLICY)}
    if control_lda.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'control_lda_context'}
        _, policy = descriptor(underlying)
        return CONTROL_LDA_TRAJECTORY_SCHEMA, {**policy, 'control_lda_consumer': copy.deepcopy(control_lda.POLICY)}
    if dorm.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'dorm_single_context'}
        _, policy = descriptor(underlying)
        return DORM_SINGLE_TRAJECTORY_SCHEMA, {**policy, 'dorm_single_consumer': copy.deepcopy(dorm.POLICY)}
    if control_trade.enabled(state):
        if not is_skilled(state) or not is_trading(state) or not control_groups.enabled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'control_trade_context'}
        _, policy = descriptor(underlying)
        return CONTROL_TRADE_TRAJECTORY_SCHEMA, {**policy, 'control_trade_consumer': copy.deepcopy(control_trade.POLICY)}
    if control_groups.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'control_group_context'}
        _, policy = descriptor(underlying)
        return CONTROL_GROUP_TRAJECTORY_SCHEMA, {**policy, 'control_group_consumer': copy.deepcopy(control_groups.POLICY)}
    if control_training.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'control_training_context'}
        _, policy = descriptor(underlying)
        return CONTROL_TRAINING_TRAJECTORY_SCHEMA, {**policy, 'control_training_consumer': dict(control_training.POLICY)}
    if training.worldly_enabled(state):
        if not is_skilled(state) or not worldly.enabled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key not in {'training_context', 'worldly_context'}}
        _, policy = descriptor(underlying)
        return WORLDLY_TRAINING_TRAJECTORY_SCHEMA, {**policy, 'training_consumer': dict(training.WORLDLY_POLICY),
            'worldly_consumer': copy.deepcopy(worldly.POLICY)}
    if worldly.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'worldly_context'}
        _, policy = descriptor(underlying)
        return WORLDLY_TRAJECTORY_SCHEMA, {**policy, 'worldly_consumer': copy.deepcopy(worldly.POLICY)}

    if training.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'training_context'}
        _, policy = descriptor(underlying)
        if training.group_enabled(state):
            return TRAINING_GROUP_TRAJECTORY_SCHEMA, {**policy, 'training_consumer': dict(training.GROUP_POLICY)}
        if training.carry_enabled(state):
            return TRAINING_CARRY_TRAJECTORY_SCHEMA, {**policy, 'training_consumer': dict(training.CARRY_POLICY)}
        return TRAINING_TRAJECTORY_SCHEMA, {**policy, 'training_consumer': dict(training.POLICY)}
    if workshop.enabled(state):
        if not is_skilled(state):
            raise _bad()
        underlying = {key: value for key, value in state.items() if key != 'workshop_context'}
        _, policy = descriptor(underlying)
        return WORKSHOP_TRAJECTORY_SCHEMA, {**policy, 'workshop_consumer': dict(workshop.POLICY)}
    if is_meeting(state):
        from terralocal.server.domain.building_skill_state import MEETING_POLICY

        return MEETING_TRAJECTORY_SCHEMA, MEETING_POLICY
    if is_hire(state):
        from terralocal.server.domain.building_skill_state import HIRE_POLICY

        return HIRE_TRAJECTORY_SCHEMA, HIRE_POLICY
    if is_power(state):
        from terralocal.server.domain.building_skill_state import POWER_POLICY

        return POWER_TRAJECTORY_SCHEMA, POWER_POLICY
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import POLICY as skill_policy

        return SKILL_TRAJECTORY_SCHEMA, skill_policy
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import POLICY as trading_policy

        return TRADING_TRAJECTORY_SCHEMA, trading_policy
    if type(state) is dict and state.get('schema') == SCHEMA:
        return TRAJECTORY_SCHEMA, POLICY
    raise _bad()


def input_signature(state):
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import input_signature as skill_inputs

        return skill_inputs(state)
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import input_signature as trading_inputs

        return trading_inputs(state)
    result = {key: copy.deepcopy(value) for key, value in state.items() if key != 'queues'}
    result['slots'] = sorted(state['queues'])
    return result


def _bad():
    return DomainError('BUILDING_PRODUCTION_STATE_INVALID', '制造队列、联合来源或命令不匹配', 503)


def source(data):
    result = getattr(data, 'building_manufacture_catalog', None)
    if result is None:
        raise DomainError('BUILDING_MANUFACTURE_UNAVAILABLE', '当前版本没有完整制造目录', 501)
    return result


def _slots(frame):
    return {slot for slot, room in frame['rooms'].items() if room['kind'] == 'MANUFACTURE'}


def pack(data, queues, enabled):
    catalog = source(data)
    return {'schema': SCHEMA, 'catalog_hash': catalog.hash,
        'queues': {slot: factory.pack(catalog, q) if q is not None else None for slot, q in sorted(queues.items())},
        'enabled': dict(sorted(enabled.items()))}


def unpack(data, state):
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import unpack as skill_unpack

        return unpack(data, skill_unpack(data, state)[0])
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import unpack as trading_unpack

        manufacturing, _, _ = trading_unpack(data, state)
        return unpack(data, manufacturing)
    catalog = source(data)
    if (type(state) is not dict or set(state) != {'schema', 'catalog_hash', 'queues', 'enabled'}
            or state['schema'] != SCHEMA or state['catalog_hash'] != catalog.hash
            or type(state['queues']) is not dict or type(state['enabled']) is not dict
            or set(state['queues']) != set(state['enabled'])
            or any(type(k) is not str or not k or len(k) > 32 for k in state['queues'])
            or any(type(v) is not bool for v in state['enabled'].values())):
        raise _bad()
    queues = {slot: factory.unpack(catalog, q) if q is not None else None for slot, q in state['queues'].items()}
    if not same_json_value(pack(data, queues, state['enabled']), state):
        raise _bad()
    return queues, copy.deepcopy(state['enabled'])


@dataclass(frozen=True)
class Projection:
    frame: dict
    rates: dict
    production: dict


def forecast(data, frame, state, seconds):
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import forecast as skill_forecast

        return skill_forecast(data, frame, state, seconds)
    ticket = zero_normalization.begin(data, frame, state, seconds)
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import forecast as trading_forecast

        return zero_normalization.finish(ticket, trading_forecast(data, frame, state, seconds))
    queues, enabled = unpack(data, state)
    rules = data.building_morale_rules
    result = simulation.advance(rules, source(data), frame, queues, seconds, enabled=enabled)
    return zero_normalization.finish(ticket,
        Projection(result.frame, morale.base_rates(rules, result.frame), pack(data, result.queues, enabled)))


def empty(data, frame):
    slots = _slots(frame)
    return pack(data, {slot: None for slot in slots}, {slot: False for slot in slots})


def rebind(data, frame, state):
    """New rooms are explicitly inactive; occupied outgoing factories cannot disappear."""
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import rebind as skill_rebind

        return skill_rebind(data, frame, state)
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import rebind as trading_rebind

        return trading_rebind(data, frame, state)
    queues, enabled = unpack(data, state)
    slots = _slots(frame)
    for slot in set(queues) - slots:
        q = queues[slot]
        if q is not None and (q.remaining or q.output or q.progress):
            raise DomainError('BUILDING_MANUFACTURE_ROOM_BUSY', '制造站需处理方案、预留原料和产物后再变更房间', 409)
    return pack(data, {slot: queues.get(slot) for slot in slots}, {slot: enabled.get(slot, False) for slot in slots})


def normalize(data, frame, state, *, staff_steps=None):
    """Derive physical running status, with explicit enable flags and no elapsed time."""
    if staff_steps is not None and is_skilled(state):
        from terralocal.server.domain.building_skill_state import normalize as skill_normalize

        return skill_normalize(data, frame, state, staff_steps=staff_steps)
    return forecast(data, frame, rebind(data, frame, state), 0)


def activity(data, frame, state, changes):
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import activity as skill_activity

        return skill_activity(data, frame, state, changes)
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import activity as trading_activity

        return trading_activity(data, frame, state, changes)
    queues, enabled = unpack(data, state)
    for slot, status in changes.items():
        if slot in enabled:
            if status not in {'WORKING', 'STOPPED'}:
                raise _bad()
            enabled[slot] = status == 'WORKING'
    return normalize(data, frame, pack(data, queues, enabled))


def transition(data, frame, state, action, *, normalizer=None, capacity_bonus=0):
    """Compute the inventory delta; actual wallet changes share the enclosing DB transaction."""
    if type(action) is not dict or type(action.get('op')) is not str:
        raise _bad()
    if is_skilled(state):
        from terralocal.server.domain.building_skill_state import manufacture_action

        return manufacture_action(data, frame, state, action)
    if is_trading(state):
        from terralocal.server.domain.building_trading_state import manufacture_action

        return manufacture_action(data, frame, state, action, normalizer=normalizer, capacity_bonus=capacity_bonus)
    if action['op'] == 'ADOPT':
        if (state is not None or set(action) != {'op', 'reason'} or type(action['reason']) is not str
                or not action['reason'].strip() or len(action['reason']) > 500):
            raise _bad()
        return normalize(data, frame, empty(data, frame)), {}
    queues, enabled = unpack(data, state)
    catalog, delta = source(data), {}

    def merge(changes):
        for ident, count in changes.items():
            delta[ident] = delta.get(ident, 0) + count

    if action['op'] == 'PLAN':
        if set(action) != {'op', 'slot_id', 'formula_id', 'remaining', 'enabled'} or type(action['enabled']) is not bool:
            raise _bad()
        slot = action['slot_id']
        if type(slot) is not str or slot not in queues:
            raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的制造站', 404)
        previous = queues[slot]
        if previous is None:
            change = factory.create(catalog, action['formula_id'], action['remaining'])
        else:
            collected = factory.collect(catalog, previous)
            merge(collected.inventory_delta)
            change = (factory.resize(catalog, collected.queue, action['remaining'])
                if previous.formula_id == action['formula_id']
                else factory.switch(catalog, collected.queue, action['formula_id'], action['remaining']))
        merge(change.inventory_delta)
        queues[slot], enabled[slot] = change.queue, action['enabled']
    elif action['op'] == 'ACCELERATE':
        if (set(action) != {'op', 'slot_id', 'cost'} or type(action['slot_id']) is not str
                or action['slot_id'] not in queues):
            raise _bad()
        slot = action['slot_id']
        if queues[slot] is None or not enabled[slot] or frame['rooms'][slot]['status'] != 'WORKING':
            raise DomainError('BUILDING_MANUFACTURE_ACCEL_BLOCKED', '制造站未运行，不能加速', 409)
        queues[slot] = factory.accelerate(catalog, queues[slot], frame['rooms'][slot]['level'], action['cost'],
            capacity_bonus=capacity_bonus).queue
    elif action['op'] == 'CLEAR':
        if set(action) != {'op', 'slot_id'} or type(action['slot_id']) is not str or action['slot_id'] not in queues:
            raise _bad()
        slot = action['slot_id']
        if queues[slot] is not None:
            collected = factory.collect(catalog, queues[slot])
            merge(collected.inventory_delta)
            merge(factory.resize(catalog, collected.queue, 0).inventory_delta)
        queues[slot], enabled[slot] = None, False
    elif action['op'] == 'COLLECT':
        if (set(action) != {'op', 'slots', 'auto_replenish'} or type(action['auto_replenish']) is not bool
                or type(action['slots']) is not list or not action['slots']
                or any(type(s) is not str or s not in queues for s in action['slots'])
                or len(set(action['slots'])) != len(action['slots'])):
            raise _bad()
        for slot in sorted(action['slots']):
            if queues[slot] is not None:
                change = factory.collect(catalog, queues[slot], auto_replenish=action['auto_replenish'])
                queues[slot] = change.queue
                merge(change.inventory_delta)
    else:
        raise _bad()
    return (normalize if normalizer is None else normalizer)(data, frame, pack(data, queues, enabled)), {k: v for k, v in sorted(delta.items()) if v}
