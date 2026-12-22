"""Exact ordinary-order core with caller-bound choices, no clocks or DB writes.

An order is selected when acquisition begins, so strategy changes preserve its
identity and work. Full or unstaffed rooms cannot bank idle production. Sampling
provenance, AP boundaries, wallets and receipts belong to the joint service.
"""
from dataclasses import dataclass, replace
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_trading import STRATEGIES
from terralocal.server.json_values import same_json_value

SCHEMA = 'base-trading-queue-v1'
MAX_ID = 9_223_372_036_854_775_807
MAX_CAPACITY = 10_000


def _bad(message='贸易队列、订单身份或区间来源不匹配'):
    return DomainError('BUILDING_TRADING_STATE', message, 409)


def _int(value, low=0, high=MAX_ID):
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _fraction(value, *, signed=False):
    if type(value) not in (int, Fraction):
        raise _bad('贸易计算只能使用明确整数或精确分数')
    result = Fraction(value)
    if (not signed and result < 0) or abs(result) > 253_402_300_799:
        raise _bad()
    return result


@dataclass(frozen=True)
class Order:
    inst_id: int
    rule_id: str


@dataclass(frozen=True)
class Pending:
    order: Order
    progress: Fraction = Fraction(0)


@dataclass(frozen=True)
class Queue:
    catalog_hash: str
    strategy: str
    serial: int = 0
    stock: tuple[Order, ...] = ()
    pending: Pending | None = None


@dataclass(frozen=True)
class Interval:
    duration: Fraction
    stationed: int
    active: int
    enabled: bool
    speed_bonus: Fraction = Fraction(0)
    capacity_bonus: int = 0


@dataclass(frozen=True)
class Advance:
    queue: Queue
    completed: tuple[Order, ...]
    started: tuple[Order, ...]
    draws_used: int
    working_seconds: Fraction


@dataclass(frozen=True)
class Change:
    queue: Queue
    inventory_delta: dict
    delivered: tuple[Order, ...] = ()


def _order(source, order):
    if type(order) is not Order:
        raise _bad()
    _int(order.inst_id, 1)
    return source.rule(order.rule_id)


def validate(source, queue):
    if (type(queue) is not Queue or queue.catalog_hash != source.hash or type(queue.strategy) is not str
            or queue.strategy not in STRATEGIES or type(queue.stock) is not tuple or len(queue.stock) > MAX_CAPACITY):
        raise _bad()
    _int(queue.serial)
    ids = []
    for order in queue.stock:
        _order(source, order)
        ids.append(order.inst_id)
    if ids != sorted(set(ids)) or any(ident > queue.serial for ident in ids):
        raise _bad()
    if queue.pending is not None:
        if type(queue.pending) is not Pending:
            raise _bad()
        rule = _order(source, queue.pending.order)
        if (queue.pending.order.inst_id != queue.serial or queue.pending.order.inst_id in ids
                or ids and queue.pending.order.inst_id <= ids[-1]
                or _fraction(queue.pending.progress) >= rule.work):
            raise _bad()


def create(source, strategy, level):
    source.strategy(strategy, level)
    return Queue(source.hash, strategy)


class _Choices:
    def __init__(self, draws):
        if type(draws) not in (list, tuple) or any(type(n) is not int or not 0 <= n < 100 for n in draws):
            raise _bad('贸易选择必须来自明确的0到99整数序列')
        self.draws, self.used = draws, 0

    def take(self):
        if self.used == len(self.draws):
            raise DomainError('BUILDING_TRADING_DRAW_REQUIRED', '新订单缺少已绑定的选择来源', 503)
        value = self.draws[self.used]
        self.used += 1
        return value


def _begin(source, queue, level, capacity, choices, started):
    if queue.pending is not None or len(queue.stock) >= capacity:
        return queue
    if queue.serial == MAX_ID:
        raise DomainError('BUILDING_TRADING_IDS_EXHAUSTED', '贸易订单身份已达上限，不能复用旧身份', 503)
    rule = source.choose(queue.strategy, level, choices.take())
    order = Order(queue.serial + 1, rule.rule_id)
    started.append(order)
    return replace(queue, serial=order.inst_id, pending=Pending(order))


def _capacity(source, level, bonus):
    limit, _, speed, staff = source.phase(level)
    return _int(limit + _int(bonus, -MAX_CAPACITY, MAX_CAPACITY), 1, MAX_CAPACITY), speed, staff


def advance(source, queue, level, intervals, *, draws, defer_endpoint_start=False):
    """Optionally let a joint clock apply endpoint AP/capacity changes before a new draw."""
    validate(source, queue)
    if type(intervals) not in (list, tuple) or type(defer_endpoint_start) is not bool:
        raise _bad()
    choices, started, completed, working = _Choices(draws), [], [], Fraction(0)
    current = queue
    for interval in intervals:
        if type(interval) is not Interval or type(interval.enabled) is not bool:
            raise _bad()
        capacity, speed, limit = _capacity(source, level, interval.capacity_bonus)
        duration = _fraction(interval.duration)
        stationed = _int(interval.stationed, 0, limit)
        active = _int(interval.active, 0, stationed)
        rate = speed + active * source.worker_speed + _fraction(interval.speed_bonus, signed=True)
        if rate < 0:
            raise DomainError('BUILDING_TRADING_RATE_UNVERIFIED', '负贸易速度尚未匹配，不能倒退生产', 501)
        if not stationed or not interval.enabled or not rate or len(current.stock) >= capacity:
            continue
        current = _begin(source, current, level, capacity, choices, started)
        while duration and len(current.stock) < capacity:
            pending = current.pending
            needed = source.rule(pending.order.rule_id).work - pending.progress
            used = min(duration, needed / rate)
            progress = pending.progress + used * rate
            duration -= used
            working += used
            if progress == source.rule(pending.order.rule_id).work:
                completed.append(pending.order)
                current = replace(current, stock=current.stock + (pending.order,), pending=None)
                if not defer_endpoint_start or duration:
                    current = _begin(source, current, level, capacity, choices, started)
            else:
                current = replace(current, pending=replace(pending, progress=progress))
            validate(source, current)
    return Advance(current, tuple(completed), tuple(started), choices.used, working)


def change_strategy(source, queue, level, strategy):
    validate(source, queue)
    source.strategy(strategy, level)
    return replace(queue, strategy=strategy)


def _remove(source, queue, order_id):
    validate(source, queue)
    _int(order_id, 1)
    for index, order in enumerate(queue.stock):
        if order.inst_id == order_id:
            return replace(queue, stock=queue.stock[:index] + queue.stock[index + 1:]), order
    raise DomainError('BUILDING_TRADING_ORDER_MISSING', '没有匹配的已完成贸易订单', 404)


def deliver(source, queue, order_id):
    changed, order = _remove(source, queue, order_id)
    rule = source.rule(order.rule_id)
    delta = {rule.delivery.item_id: -rule.delivery.count, rule.gain.item_id: rule.gain.count}
    return Change(changed, delta, (order,))


def delete(source, queue, order_id):
    changed, _ = _remove(source, queue, order_id)
    return Change(changed, {})


def accelerate(source, queue, level, order_id, cost, *, running, draws, capacity_bonus=0):
    validate(source, queue)
    _int(order_id, 1)
    cost = _int(cost, 1, 2_147_483_647)
    capacity, speed, _ = _capacity(source, level, capacity_bonus)
    if type(running) is not bool:
        raise _bad()
    if queue.pending is None or queue.pending.order.inst_id != order_id:
        raise DomainError('BUILDING_TRADING_ORDER_MISSING', '没有匹配的当前获取订单', 404)
    if not running or len(queue.stock) >= capacity:
        raise DomainError('BUILDING_TRADING_ACCEL_BLOCKED', '贸易站未运行或订单已满，不能加速', 409)
    if cost % source.labor_cost_unit:
        raise _bad('贸易无人机消耗不符合匹配单位')
    pending = queue.pending
    work = source.rule(pending.order.rule_id).work
    needed, per_unit = work - pending.progress, speed * source.labor_reduce_time
    if cost // source.labor_cost_unit > -(-needed // per_unit):
        raise DomainError('BUILDING_TRADING_ACCEL_EXCESS', '请求超过当前单笔订单可用无人机上限', 409)
    progress = pending.progress + min(needed, cost // source.labor_cost_unit * per_unit)
    choices, started, completed = _Choices(draws), [], []
    if progress == work:
        completed.append(pending.order)
        changed = replace(queue, stock=queue.stock + (pending.order,), pending=None)
        changed = _begin(source, changed, level, capacity, choices, started)
    else:
        changed = replace(queue, pending=replace(pending, progress=progress))
    validate(source, changed)
    return Advance(changed, tuple(completed), tuple(started), choices.used, Fraction(0))


def pack(source, queue):
    validate(source, queue)

    def order(value):
        return {'inst_id': value.inst_id, 'rule_id': value.rule_id}

    return {'schema': SCHEMA, 'catalog_hash': queue.catalog_hash, 'strategy': queue.strategy,
        'serial': queue.serial, 'stock': [order(value) for value in queue.stock],
        'pending': None if queue.pending is None else {'order': order(queue.pending.order),
            'progress': {'numerator': queue.pending.progress.numerator, 'denominator': queue.pending.progress.denominator}}}


def unpack(source, raw):
    if (type(raw) is not dict or set(raw) != {'schema', 'catalog_hash', 'strategy', 'serial', 'stock', 'pending'}
            or raw['schema'] != SCHEMA or type(raw['stock']) is not list):
        raise _bad()

    def order(value):
        if type(value) is not dict or set(value) != {'inst_id', 'rule_id'}:
            raise _bad()
        return Order(value['inst_id'], value['rule_id'])

    pending = raw['pending']
    if pending is not None:
        if type(pending) is not dict or set(pending) != {'order', 'progress'}:
            raise _bad()
        fraction = pending['progress']
        if type(fraction) is not dict or set(fraction) != {'numerator', 'denominator'}:
            raise _bad()
        n, d = fraction['numerator'], fraction['denominator']
        if type(n) is not int or type(d) is not int or d < 1:
            raise _bad()
        pending = Pending(order(pending['order']), Fraction(n, d))
    result = Queue(raw['catalog_hash'], raw['strategy'], raw['serial'], tuple(order(value) for value in raw['stock']), pending)
    validate(source, result)
    if not same_json_value(pack(source, result), raw):
        raise _bad('贸易保存必须采用唯一规范形式')
    return result
