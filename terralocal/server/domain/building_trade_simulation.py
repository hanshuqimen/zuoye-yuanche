"""One exact clock for base trading, manufacturing and morale.

Choice streams are private local state. Forecasting copies them; only starting a
new order advances a stream. Player adoption, transactions and wire projection
remain the responsibility of the versioned service layer.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain import building_base_simulation as base
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain.errors import DomainError

STATION_SCHEMA = 'ordinary-trading-station-v1'


def _bad():
    return DomainError('BUILDING_TRADE_SIMULATION_INPUT', '贸易联合来源、房间或订单选择状态不匹配', 503)


@dataclass(frozen=True)
class Station:
    queue: trade.Queue
    choices: choices.State


def validate_station(source, station):
    if type(station) is not Station:
        raise _bad()
    trade.validate(source, station.queue)
    choices.pack(station.choices)
    if station.queue.serial != station.choices.draws:
        raise _bad()


def create_station(source, strategy, level, seed):
    return Station(trade.create(source, strategy, level), choices.create(seed))


def pack_station(source, station):
    validate_station(source, station)
    return {'schema': STATION_SCHEMA, 'queue': trade.pack(source, station.queue), 'choices': choices.pack(station.choices)}


def unpack_station(source, raw):
    if type(raw) is not dict or set(raw) != {'schema', 'queue', 'choices'} or raw['schema'] != STATION_SCHEMA:
        raise _bad()
    result = Station(trade.unpack(source, raw['queue']), choices.unpack(raw['choices']))
    validate_station(source, result)
    return result


@dataclass(frozen=True)
class Boundary:
    duration: Fraction
    became_tired: tuple[str, ...]
    stopped_rooms: tuple[str, ...]
    completed_orders: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Forecast:
    frame: dict
    queues: dict
    trading: dict
    completed: dict
    consumed_reservations: dict
    orders_completed: dict
    boundaries: tuple[Boundary, ...]
    policy: str = 'base-only-manufacture-trading-morale-v1'
    skill_effects_included: bool = False


def advance(rules, manufacture, trading, frame, queues, stations, seconds, *, enabled, trading_enabled):
    if trading.data_hash != rules.data_hash:
        raise DomainError('BUILDING_TRADE_SIMULATION_SOURCE', '贸易、制造与心情必须来自同一导入版本', 503)
    frame, queues, factory_workers = base.prepare(rules, manufacture, frame, queues, enabled)
    slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'TRADING'}
    if (type(stations) is not dict or set(stations) != slots or type(trading_enabled) is not dict
            or set(trading_enabled) != slots or any(type(value) is not bool for value in trading_enabled.values())):
        raise _bad()
    stations = dict(stations)
    trade_workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot]
                     for slot in slots}
    for slot in slots:
        level = frame['rooms'][slot]['level']
        _, _, _, count = trading.phase(level)
        if count != rules.capacities['TRADING'][level - 1]:
            raise _bad()
        if stations[slot] is not None:
            validate_station(trading, stations[slot])
    remaining = factory._fraction(seconds)

    def statuses():
        base.statuses(manufacture, frame, queues, enabled, factory_workers)
        for slot in slots:
            station = stations[slot]
            capacity = trading.phase(frame['rooms'][slot]['level'])[0]
            running = (trading_enabled[slot] and station is not None and trade_workers[slot]
                       and len(station.queue.stock) < capacity)
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'

    def move_trade(slot, duration, active):
        station = stations[slot]
        result = trade.advance(trading, station.queue, frame['rooms'][slot]['level'],
            [trade.Interval(duration, len(trade_workers[slot]), active, True)],
            draws=choices.peek(station.choices, 1))
        stations[slot] = Station(result.queue, choices.consume(station.choices, result.draws_used))
        return result

    statuses()
    for slot in sorted(slots):
        if frame['rooms'][slot]['status'] == 'WORKING':
            active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in trade_workers[slot])
            move_trade(slot, Fraction(0), active)
    boundaries, completed, consumed, orders = [], Counter(), Counter(), defaultdict(list)
    maximum = len(frame['workers']) + len(factory_workers) + 1 + sum(
        max(0, trading.phase(frame['rooms'][slot]['level'])[0] - len(stations[slot].queue.stock))
        for slot in slots if stations[slot] is not None)
    while remaining:
        duration, rates, active, factory_running = base.next_boundary(
            rules, manufacture, frame, queues, factory_workers, remaining)
        trade_running = {slot for slot in slots if frame['rooms'][slot]['status'] == 'WORKING'}
        trade_active = {slot: sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in trade_workers[slot])
                        for slot in trade_running}
        for slot in trade_running:
            station = stations[slot]
            speed = trading.phase(frame['rooms'][slot]['level'])[2] + trade_active[slot] * trading.worker_speed
            needed = trading.rule(station.queue.pending.order.rule_id).work - station.queue.pending.progress
            duration = min(duration, needed / speed)
        if duration <= 0 or len(boundaries) >= maximum:
            raise DomainError('BUILDING_TRADE_SIMULATION_NO_PROGRESS', '联合结算没有取得有界时间进展', 503)
        tired = base.advance_morale(rules, frame, duration, rates)
        for slot in factory_running:
            result = factory.advance(manufacture, queues[slot], frame['rooms'][slot]['level'],
                [factory.Interval(duration, len(factory_workers[slot]), active[slot])])
            queues[slot] = result.queue
            completed[slot] += result.completed
            consumed.update(result.consumed_reservation)
        finished = []
        for slot in sorted(trade_running):
            result = move_trade(slot, duration, trade_active[slot])
            orders[slot].extend(result.completed)
            finished.extend((slot, order.inst_id) for order in result.completed)
        statuses()
        running_after = {slot for slot in set(factory_workers) | slots if frame['rooms'][slot]['status'] == 'WORKING'}
        stopped = factory_running | trade_running
        stopped -= running_after
        boundaries.append(Boundary(duration, tuple(sorted(tired, key=int)), tuple(sorted(stopped)), tuple(finished)))
        remaining -= duration
    return Forecast(morale.normalise(rules, frame), queues, stations,
        {slot: count for slot, count in sorted(completed.items()) if count}, dict(consumed),
        {slot: tuple(values) for slot, values in sorted(orders.items()) if values}, tuple(boundaries))
