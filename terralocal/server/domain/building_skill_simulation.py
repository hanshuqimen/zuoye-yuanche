"""Exact fixed-skill manufacture/trade/AP clock, independent of saved v1-v3 clocks.

Only effects with actual consumers are admitted. Positive work-AP regimes and
other room jobs need their own bound rules before they can enter this clock.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain import building_base_simulation as base
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_power_math as power
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_trade_simulation as joint
from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain.errors import DomainError

POLICY = 'fixed-skills-manufacture-trading-ap-clock-v1'
POWER_POLICY = 'fixed-skills-manufacture-trading-power-ap-clock-v1'


@dataclass(frozen=True)
class Forecast:
    frame: dict
    rates: dict
    queues: dict
    trading: dict
    completed: dict
    consumed_reservations: dict
    orders_completed: dict
    boundaries: tuple[joint.Boundary, ...]
    effects: effects.Effects
    policy: str = POLICY
    skill_effects_included: bool = True
    labor: power.Projection | None = None


def _scope(data, frame, qualifications, queues, *, power_enabled=False):
    formulas = {slot: queue.formula_id for slot, queue in queues.items() if queue is not None}
    result = effects.compose(data, frame, qualifications, formulas)
    if any((room.drone_speed and not power_enabled) or room.hire_speed or room.meeting_speed
           for room in result.rooms.values()):
        raise DomainError('BUILDING_SKILL_CONSUMER_UNAVAILABLE', '发电、人力或线索技能尚缺对应结算来源，不能忽略其效果', 501)
    return result


def _rates(rules, frame, bonuses):
    result = morale.base_rates(rules, frame)
    for ident, delta in bonuses.ap_rate_delta.items():
        result[ident] += delta
        room = frame['rooms'].get(frame['workers'][ident]['slot_id'])
        if room is not None and room['status'] == 'WORKING' and result[ident] > 0:
            raise DomainError('BUILDING_SKILL_POSITIVE_WORK_AP_UNVERIFIED', '工作区恢复与涣散重新激活的规则尚未绑定', 501)
    return result


def advance(data, frame, queues, stations, seconds, qualifications, *, enabled, trading_enabled, labor=None):
    rules, manufacture, trading = data.building_morale_rules, data.building_manufacture_catalog, data.building_trading_catalog
    if trading.data_hash != rules.data_hash:
        raise DomainError('BUILDING_SKILL_CLOCK_SOURCE', '技能联合计时需要一致的数据版本', 503)
    frame, queues, factory_workers = base.prepare(rules, manufacture, frame, queues, enabled)
    slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'TRADING'}
    if (type(stations) is not dict or set(stations) != slots or type(trading_enabled) is not dict
            or set(trading_enabled) != slots or any(type(flag) is not bool for flag in trading_enabled.values())):
        raise joint._bad()
    stations = dict(stations)
    trade_workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot] for slot in slots}
    for slot in slots:
        level = frame['rooms'][slot]['level']
        if trading.phase(level)[3] != rules.capacities['TRADING'][level - 1]:
            raise joint._bad()
        if stations[slot] is not None:
            joint.validate_station(trading, stations[slot])
    remaining = factory._fraction(seconds)
    power_rules = getattr(data, 'building_power_rules', None) if labor is not None else None
    if labor is not None:
        if power_rules is None:
            raise DomainError('BUILDING_POWER_SOURCE', '充能消费者缺少匹配数据，不能按默认速度替代', 503)
        labor = power.validate(power_rules, labor)
    generated = stored = overflow = 0

    def scope():
        return _scope(data, frame, qualifications, queues, power_enabled=power_rules is not None)

    def normalize():
        # Capacity skills depend on stationing/AP, not on the stale queue status.
        bonuses = scope()
        for slot in factory_workers:
            queue = queues[slot]
            capacity = factory._int(manufacture.phase(frame['rooms'][slot]['level'])[0]
                + bonuses.rooms[slot].manufacture_capacity, 1)
            running = (enabled[slot] and queue is not None and queue.remaining and factory_workers[slot]
                and (queue.output + 1) * manufacture.recipe(queue.formula_id).weight <= capacity)
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
            active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in factory_workers[slot])
            if running and manufacture.phase(frame['rooms'][slot]['level'])[1] + active * manufacture.worker_speed + bonuses.rooms[slot].manufacture_speed < 0:
                raise DomainError('BUILDING_MANUFACTURE_RATE_UNVERIFIED', '技能组合产生负生产速度，不能倒退结算', 501)
        for slot in slots:
            capacity = trade._capacity(trading, frame['rooms'][slot]['level'], bonuses.rooms[slot].trading_limit)[0]
            running = (trading_enabled[slot] and stations[slot] is not None and trade_workers[slot]
                and len(stations[slot].queue.stock) < capacity)
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
        return scope()

    def move_trade(slot, duration, active, bonuses):
        station = stations[slot]
        room = bonuses.rooms[slot]
        result = trade.advance(trading, station.queue, frame['rooms'][slot]['level'],
            [trade.Interval(duration, len(trade_workers[slot]), active, True, room.trading_speed, room.trading_limit)],
            draws=choices.peek(station.choices, 1), defer_endpoint_start=True)
        stations[slot] = joint.Station(result.queue, choices.consume(station.choices, result.draws_used))
        return result

    def begin_ready(bonuses):
        for slot in sorted(slots):
            if frame['rooms'][slot]['status'] == 'WORKING' and stations[slot].queue.pending is None:
                active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in trade_workers[slot])
                move_trade(slot, Fraction(0), active, bonuses)

    bonuses = normalize()
    if power_rules is not None:
        power.speed(power_rules, rules, frame, bonuses)
    begin_ready(bonuses)
    boundaries, completed, consumed, orders = [], Counter(), Counter(), defaultdict(list)
    # Fixed work rates are nonpositive. Each worker can become tired once; the
    # positive parts of all active capacity bonuses bound all future order slots.
    maximum = 1 + len(frame['workers']) + len(factory_workers)
    for slot in slots:
        source = data.building_skill_effects_catalog
        positive = sum(int(effect.amount) for ident in trade_workers[slot]
            for buff in source.staff.active_buffs(frame['workers'][ident]['char_id'], **qualifications[ident], room_id='TRADING')
            for effect in source.supported[buff['buffId']] if effect.metric == 'trading_limit' and effect.amount > 0)
        maximum += max(0, trading.phase(frame['rooms'][slot]['level'])[0] + positive
            - (len(stations[slot].queue.stock) if stations[slot] is not None else 0))
    while remaining:
        rates = _rates(rules, frame, bonuses)
        duration = remaining
        for ident, worker in frame['workers'].items():
            room = frame['rooms'].get(worker['slot_id'])
            if room is not None and room['status'] == 'WORKING' and worker['ap'] > rules.tired_threshold and rates[ident] < 0:
                duration = min(duration, (worker['ap'] - rules.tired_threshold) / -rates[ident])
        factory_running = {slot for slot in factory_workers if frame['rooms'][slot]['status'] == 'WORKING'}
        trade_running = {slot for slot in slots if frame['rooms'][slot]['status'] == 'WORKING'}
        active = {slot: sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in members)
            for slot, members in {**factory_workers, **trade_workers}.items()}
        for slot in factory_running:
            queue, room = queues[slot], bonuses.rooms[slot]
            recipe = manufacture.recipe(queue.formula_id)
            capacity, speed, _ = manufacture.phase(frame['rooms'][slot]['level'])
            speed += active[slot] * manufacture.worker_speed + room.manufacture_speed
            if speed < 0:
                raise DomainError('BUILDING_MANUFACTURE_RATE_UNVERIFIED', '技能组合产生负生产速度，不能倒退结算', 501)
            if speed:
                possible = min(queue.remaining, max(0, (capacity + room.manufacture_capacity) // recipe.weight - queue.output))
                duration = min(duration, (possible * recipe.cost_point - queue.progress) / speed)
        for slot in trade_running:
            station = stations[slot]
            speed = trading.phase(frame['rooms'][slot]['level'])[2] + active[slot] * trading.worker_speed + bonuses.rooms[slot].trading_speed
            if speed < 0:
                raise DomainError('BUILDING_TRADING_RATE_UNVERIFIED', '技能组合产生负订单速度，不能倒退结算', 501)
            if speed:
                if station.queue.pending is None:
                    raise joint._bad()
                needed = trading.rule(station.queue.pending.order.rule_id).work - station.queue.pending.progress
                duration = min(duration, needed / speed)
        if duration <= 0 or len(boundaries) >= maximum:
            raise DomainError('BUILDING_SKILL_CLOCK_NO_PROGRESS', '技能联合计时没有取得有界时间进展', 503)
        if power_rules is not None:
            charge = power.advance(power_rules, labor, duration, power.speed(power_rules, rules, frame, bonuses))
            labor = charge.battery
            generated += charge.generated
            stored += charge.stored
            overflow += charge.overflow
        tired = base.advance_morale(rules, frame, duration, rates)
        for slot in factory_running:
            room = bonuses.rooms[slot]
            result = factory.advance(manufacture, queues[slot], frame['rooms'][slot]['level'],
                [factory.Interval(duration, len(factory_workers[slot]), active[slot], room.manufacture_speed, room.manufacture_capacity)])
            queues[slot] = result.queue
            completed[slot] += result.completed
            consumed.update(result.consumed_reservation)
        finished = []
        for slot in sorted(trade_running):
            result = move_trade(slot, duration, active[slot], bonuses)
            orders[slot].extend(result.completed)
            finished.extend((slot, order.inst_id) for order in result.completed)
        bonuses = normalize()
        begin_ready(bonuses)
        running_after = {slot for slot in set(factory_workers) | slots if frame['rooms'][slot]['status'] == 'WORKING'}
        stopped = (factory_running | trade_running) - running_after
        boundaries.append(joint.Boundary(duration, tuple(sorted(tired, key=int)), tuple(sorted(stopped)), tuple(finished)))
        remaining -= duration
    labor_projection = (power.Projection(labor, power.speed(power_rules, rules, frame, bonuses), generated, stored, overflow)
        if power_rules is not None else None)
    return Forecast(morale.normalise(rules, frame), _rates(rules, frame, bonuses), queues, stations,
        {slot: count for slot, count in sorted(completed.items()) if count}, dict(consumed),
        {slot: tuple(values) for slot, values in sorted(orders.items()) if values}, tuple(boundaries), bonuses,
        policy=POWER_POLICY if power_rules is not None else POLICY, labor=labor_projection)
