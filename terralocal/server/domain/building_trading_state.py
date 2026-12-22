"""Versioned trade/manufacture state and replayable ordinary trade commands."""
import copy
from dataclasses import replace

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_trade_simulation as joint
from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-manufacture-trading-state-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v3'
POLICY = {'scope': 'base-only-joint-manufacture-trading', 'new_operator_ap': 'explicit-zero',
    'new_facility': 'inactive-until-declared', 'choice_source': 'local-per-station-stdlib-v1',
    'batch_order': 'requested-room-order-oldest-affordable-order', 'skill_effects_included': False}


def is_state(value):
    return type(value) is dict and value.get('schema') == SCHEMA


def _bad():
    return DomainError('BUILDING_TRADING_STATE_INVALID', '贸易联合状态、选择来源或命令不匹配', 503)


def source(data):
    catalog = getattr(data, 'building_trading_catalog', None)
    if catalog is None:
        raise DomainError('BUILDING_TRADING_UNAVAILABLE', '当前数据没有匹配的贸易目录', 501)
    return catalog


def slots(frame):
    return {slot for slot, room in frame['rooms'].items() if room['kind'] == 'TRADING'}


def pack(data, manufacturing, stations, enabled):
    catalog = source(data)
    production.unpack(data, manufacturing)
    return {'schema': SCHEMA, 'manufacture': copy.deepcopy(manufacturing), 'catalog_hash': catalog.hash,
        'stations': {slot: joint.pack_station(catalog, value) if value is not None else None
                     for slot, value in sorted(stations.items())}, 'enabled': dict(sorted(enabled.items()))}


def unpack(data, value):
    if production.is_skilled(value):
        from terralocal.server.domain.building_skill_state import unpack as skill_unpack

        return unpack(data, skill_unpack(data, value)[0])
    catalog = source(data)
    if (type(value) is not dict or set(value) != {'schema', 'manufacture', 'catalog_hash', 'stations', 'enabled'}
            or value['schema'] != SCHEMA or value['catalog_hash'] != catalog.hash
            or type(value['manufacture']) is not dict or value['manufacture'].get('schema') != production.SCHEMA
            or type(value['stations']) is not dict or type(value['enabled']) is not dict
            or set(value['stations']) != set(value['enabled'])
            or any(type(slot) is not str or not slot or len(slot) > 32 for slot in value['stations'])
            or any(type(flag) is not bool for flag in value['enabled'].values())):
        raise _bad()
    production.unpack(data, value['manufacture'])
    stations = {slot: joint.unpack_station(catalog, row) if row is not None else None
                for slot, row in value['stations'].items()}
    if not same_json_value(pack(data, value['manufacture'], stations, value['enabled']), value):
        raise _bad()
    return copy.deepcopy(value['manufacture']), stations, copy.deepcopy(value['enabled'])


def forecast(data, frame, value, seconds):
    manufacturing, stations, enabled = unpack(data, value)
    queues, factory_enabled = production.unpack(data, manufacturing)
    result = joint.advance(data.building_morale_rules, production.source(data), source(data), frame,
        queues, stations, seconds, enabled=factory_enabled, trading_enabled=enabled)
    state = pack(data, production.pack(data, result.queues, factory_enabled), result.trading, enabled)
    return production.Projection(result.frame, morale.base_rates(data.building_morale_rules, result.frame), state)


def rebind(data, frame, value):
    manufacturing, stations, enabled = unpack(data, value)
    current = slots(frame)
    for slot in set(stations) - current:
        if stations[slot] is not None:
            # A later explicit retirement protocol must preserve the identity floor.
            raise DomainError('BUILDING_TRADING_ROOM_IN_USE', '已有贸易身份需独立退出流程，不能丢弃或重用身份', 409)
    return pack(data, production.rebind(data, frame, manufacturing),
        {slot: stations.get(slot) for slot in current}, {slot: enabled.get(slot, False) for slot in current})


def normalize(data, frame, value):
    return forecast(data, frame, rebind(data, frame, value), 0)


def activity(data, frame, value, changes):
    manufacturing, stations, enabled = unpack(data, value)
    for slot, status in changes.items():
        if slot in enabled:
            if status not in {'WORKING', 'STOPPED'}:
                raise _bad()
            enabled[slot] = status == 'WORKING'
    changed = production.activity(data, frame, manufacturing, changes)
    return normalize(data, changed.frame, pack(data, changed.production, stations, enabled))


def manufacture_action(data, frame, value, action, *, normalizer=None, capacity_bonus=0):
    manufacturing, stations, enabled = unpack(data, value)
    if normalizer is None:
        changed, delta = production.transition(data, frame, manufacturing, action, capacity_bonus=capacity_bonus)
    else:
        from terralocal.server.domain.building_skill_state import unchanged

        changed, delta = production.transition(data, frame, manufacturing, action, normalizer=unchanged, capacity_bonus=capacity_bonus)
    return (normalize if normalizer is None else normalizer)(data, changed.frame, pack(data, changed.production, stations, enabled)), delta


def input_signature(value):
    return {'schema': SCHEMA, 'manufacture': production.input_signature(value['manufacture']),
        'catalog_hash': value['catalog_hash'], 'enabled': copy.deepcopy(value['enabled']),
        'stations': {slot: None if row is None else {'initialized': True, 'strategy': row['queue']['strategy']}
                     for slot, row in sorted(value['stations'].items())}}


def _reason(value):
    if type(value) is not str or not value.strip() or len(value) > 500:
        raise _bad()


def _station(data, frame, declarations, slot):
    value = declarations[slot]
    if (type(value) is not dict or set(value) != {'strategy', 'enabled', 'seed'}
            or type(value['enabled']) is not bool):
        raise _bad()
    return joint.create_station(source(data), value['strategy'], frame['rooms'][slot]['level'], value['seed'])


def batch_inputs(data, value, requested_slots):
    _, stations, _ = unpack(data, value)
    if (type(requested_slots) is not list or not requested_slots
            or any(type(slot) is not str or slot not in stations or stations[slot] is None for slot in requested_slots)
            or len(set(requested_slots)) != len(requested_slots)):
        raise _bad()
    catalog = source(data)
    return {catalog.rule(order.rule_id).delivery.item_id for slot in requested_slots for order in stations[slot].queue.stock}


def batch_selection(data, value, requested_slots, balances):
    identifiers = batch_inputs(data, value, requested_slots)
    if (type(balances) is not dict or set(balances) != identifiers
            or any(type(count) is not int or not 0 <= count <= 2_000_000_000 for count in balances.values())):
        raise _bad()
    _, stations, _ = unpack(data, value)
    remaining, selected = dict(balances), {slot: [] for slot in requested_slots}
    for slot in requested_slots:
        for order in stations[slot].queue.stock:
            cost = source(data).rule(order.rule_id).delivery
            if remaining[cost.item_id] >= cost.count:
                remaining[cost.item_id] -= cost.count
                selected[slot].append(order.inst_id)
    return selected


def transition(data, frame, value, action, *, normalizer=None, capacity_bonus=0):
    if type(action) is not dict or type(action.get('op')) is not str:
        raise _bad()
    if production.is_skilled(value):
        from terralocal.server.domain.building_skill_state import trading_action

        return trading_action(data, frame, value, action)
    catalog, delta, delivered = source(data), {}, {}
    if action['op'] == 'ADOPT':
        if (is_state(value) or set(action) != {'op', 'reason', 'declarations'}
                or type(action['declarations']) is not dict or not action['declarations']
                or not set(action['declarations']) <= slots(frame)):
            raise _bad()
        _reason(action['reason'])
        production.unpack(data, value)
        stations = {slot: _station(data, frame, action['declarations'], slot)
                    if slot in action['declarations'] else None for slot in slots(frame)}
        enabled = {slot: action['declarations'][slot]['enabled'] if slot in action['declarations'] else False
                   for slot in stations}
        return (normalize if normalizer is None else normalizer)(data, frame, pack(data, value, stations, enabled)), {}, {}
    manufacturing, stations, enabled = unpack(data, value)

    def merge(changes):
        for ident, count in changes.items():
            delta[ident] = delta.get(ident, 0) + count

    def deliver(slot, ident):
        station = stations[slot]
        change = trade.deliver(catalog, station.queue, ident)
        stations[slot] = replace(station, queue=change.queue)
        merge(change.inventory_delta)
        gain = catalog.rule(change.delivered[0].rule_id).gain
        delivered.setdefault(slot, []).append({'id': gain.item_id, 'type': gain.item_type, 'count': gain.count})

    if action['op'] == 'BATCH':
        if set(action) != {'op', 'slots', 'balances', 'selected'}:
            raise _bad()
        selected = batch_selection(data, value, action['slots'], action['balances'])
        if not same_json_value(selected, action['selected']):
            raise _bad()
        for slot in action['slots']:
            for ident in selected[slot]:
                deliver(slot, ident)
    else:
        slot = action.get('slot_id')
        if type(slot) is not str or slot not in stations:
            raise DomainError('BUILDING_TRADING_ROOM', '当前账号没有匹配的贸易站', 404)
        if action['op'] == 'INITIALIZE':
            if set(action) != {'op', 'slot_id', 'reason', 'declaration'} or stations[slot] is not None:
                raise _bad()
            _reason(action['reason'])
            stations[slot] = _station(data, frame, {slot: action['declaration']}, slot)
            enabled[slot] = action['declaration']['enabled']
        else:
            if stations[slot] is None:
                raise DomainError('BUILDING_TRADING_INITIALIZATION_REQUIRED', '贸易站需要明确初始化订单来源', 409)
            station = stations[slot]
            if action['op'] == 'STRATEGY':
                if set(action) != {'op', 'slot_id', 'strategy'}:
                    raise _bad()
                stations[slot] = replace(station, queue=trade.change_strategy(
                    catalog, station.queue, frame['rooms'][slot]['level'], action['strategy']))
            elif action['op'] in {'DELIVER', 'DELETE'}:
                if set(action) != {'op', 'slot_id', 'order_id'}:
                    raise _bad()
                if action['op'] == 'DELIVER':
                    deliver(slot, action['order_id'])
                else:
                    stations[slot] = replace(station, queue=trade.delete(catalog, station.queue, action['order_id']).queue)
            elif action['op'] == 'ACCELERATE':
                if set(action) != {'op', 'slot_id', 'order_id', 'cost'}:
                    raise _bad()
                from terralocal.server.domain import building_trading_choices as choices

                result = trade.accelerate(catalog, station.queue, frame['rooms'][slot]['level'],
                    action['order_id'], action['cost'], running=frame['rooms'][slot]['status'] == 'WORKING',
                    draws=choices.peek(station.choices, 1), capacity_bonus=capacity_bonus)
                stations[slot] = joint.Station(result.queue, choices.consume(station.choices, result.draws_used))
            else:
                raise _bad()
    result = (normalize if normalizer is None else normalizer)(data, frame, pack(data, manufacturing, stations, enabled))
    return result, {key: count for key, count in sorted(delta.items()) if count}, delivered
