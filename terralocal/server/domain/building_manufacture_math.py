"""Exact queue/reservation core; callers supply verified staffing and skill intervals.

This module does not authorize requests, mutate inventory, initialize saves, or infer
native change-plan/settlement semantics. Those belong to the transaction adapter.
"""
from dataclasses import dataclass, replace
from fractions import Fraction

from terralocal.server.domain.errors import DomainError

MAX_VALUE = 2_147_483_647


def _bad(message='制造队列或生产区间状态不匹配'):
    return DomainError('BUILDING_MANUFACTURE_STATE', message, 409)


def _int(value, low=0, high=MAX_VALUE):
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _fraction(value, *, nonnegative=True):
    if type(value) not in (int, Fraction):
        raise _bad('制造计算只能使用精确整数或分数')
    value = Fraction(value)
    if (nonnegative and value < 0) or abs(value) > 253_402_300_799:
        raise _bad()
    return value


@dataclass(frozen=True)
class Queue:
    catalog_hash: str
    formula_id: str
    remaining: int
    output: int = 0
    progress: Fraction = Fraction(0)
    saved_time: Fraction = Fraction(0)


@dataclass(frozen=True)
class Interval:
    duration: Fraction
    stationed: int
    active: int
    speed_bonus: Fraction = Fraction(0)
    capacity_bonus: int = 0


@dataclass(frozen=True)
class Change:
    queue: Queue
    inventory_delta: dict
    auto_replenished: bool = False


@dataclass(frozen=True)
class Production:
    queue: Queue
    completed: int
    consumed_reservation: dict
    working_seconds: Fraction


def validate(source, queue):
    if type(queue) is not Queue or queue.catalog_hash != source.hash:
        raise _bad('制造队列来源与当前版本不匹配')
    recipe = source.recipe(queue.formula_id)
    _int(queue.remaining, 0, source.input_capacity)
    _int(queue.output)
    progress = _fraction(queue.progress)
    _fraction(queue.saved_time, nonnegative=False)
    if progress >= recipe.cost_point or (queue.remaining == 0 and progress):
        raise _bad('制造进度超出当前未完成方案')
    return recipe


def reserved(source, queue):
    recipe = validate(source, queue)
    return {row.item_id: row.count * queue.remaining for row in recipe.costs if queue.remaining}


def create(source, formula_id, remaining):
    """Return exact inventory debits to reserve, atomically with persisting this queue."""
    queue = Queue(source.hash, formula_id, _int(remaining, 0, source.input_capacity))
    return Change(queue, {ident: -count for ident, count in reserved(source, queue).items()})


def resize(source, queue, remaining):
    """Change remaining (not total or output) units; this is an explicit internal contract."""
    recipe = validate(source, queue)
    remaining = _int(remaining, 0, source.input_capacity)
    delta = {row.item_id: row.count * (queue.remaining - remaining) for row in recipe.costs
             if queue.remaining != remaining}
    changed = replace(queue, remaining=remaining, progress=queue.progress if remaining else Fraction(0))
    return Change(changed, delta)


def switch(source, queue, formula_id, remaining):
    """Internal safe boundary: collect completed outputs before switching their recipe identity."""
    validate(source, queue)
    if queue.output:
        raise _bad('切换制造配方前需要单独处理已完成产物')
    next_change = create(source, formula_id, remaining)
    delta = reserved(source, queue)
    for ident, count in next_change.inventory_delta.items():
        delta[ident] = delta.get(ident, 0) + count
    return Change(next_change.queue, {ident: count for ident, count in delta.items() if count})


def collect(source, queue, *, auto_replenish=False):
    recipe = validate(source, queue)
    if type(auto_replenish) is not bool:
        raise _bad()
    # No output means no successful collection, so it cannot silently create more work.
    refill = bool(queue.output and auto_replenish and not recipe.costs)
    changed = replace(queue, output=0, remaining=source.input_capacity if refill else queue.remaining)
    delta = {recipe.output.item_id: recipe.output.count * queue.output} if queue.output else {}
    return Change(changed, delta, refill)


def advance(source, queue, level, intervals):
    recipe = validate(source, queue)
    base_capacity, base_speed, staff_limit = source.phase(level)
    if type(intervals) not in (list, tuple):
        raise _bad()
    current, finished, working = queue, 0, Fraction(0)
    for interval in intervals:
        if type(interval) is not Interval:
            raise _bad()
        duration = _fraction(interval.duration)
        stationed = _int(interval.stationed, 0, staff_limit)
        active = _int(interval.active, 0, stationed)
        bonus = _fraction(interval.speed_bonus, nonnegative=False)
        capacity = base_capacity + _int(interval.capacity_bonus, -MAX_VALUE)
        _int(capacity, 1)
        rate = base_speed + active * source.worker_speed + bonus
        if rate < 0:
            raise DomainError('BUILDING_MANUFACTURE_RATE_UNVERIFIED', '负生产速度尚未匹配，不能猜测结算', 501)
        # Tired stationed workers still run the facility, without their 1% bonus.
        # Capacity reductions never destroy existing outputs; blocked time is discarded.
        room_for = max(0, capacity // recipe.weight - current.output)
        possible = min(current.remaining, room_for)
        if not duration or not stationed or not rate or not possible:
            continue
        limit = recipe.cost_point * possible - current.progress
        used = min(duration, limit / rate)
        added = used * rate
        total = current.progress + added
        completed = min(possible, total // recipe.cost_point)
        progress = total - completed * recipe.cost_point
        saved = current.saved_time + added / base_speed - used
        current = replace(current, remaining=current.remaining - completed, output=current.output + completed,
                          progress=progress, saved_time=saved)
        finished += completed
        working += used
        validate(source, current)
    return Production(current, finished, {row.item_id: row.count * finished for row in recipe.costs if finished}, working)


def pack(source, queue):
    validate(source, queue)
    return {'catalog_hash': queue.catalog_hash, 'formula_id': queue.formula_id,
        'remaining': queue.remaining, 'output': queue.output,
        'progress': {'numerator': queue.progress.numerator, 'denominator': queue.progress.denominator},
        'saved_time': {'numerator': queue.saved_time.numerator, 'denominator': queue.saved_time.denominator}}


def accelerate(source, queue, level, cost, *, capacity_bonus=0):
    """Instant base work only; never advance wall time, AP, or credit overflow work.

    Exact positive cost is required. Requests beyond the useful ceiling are an
    explicit rejection policy until the original client's boundary is verified.
    """
    recipe = validate(source, queue)
    cost = _int(cost, 1)
    unit = source.labor_cost_unit
    if cost % unit:
        raise _bad('无人机消耗必须符合当前版本的计量单位')
    capacity, base_speed, _ = source.phase(level)
    capacity = _int(capacity + _int(capacity_bonus, -MAX_VALUE), 1)
    possible = min(queue.remaining, max(0, capacity // recipe.weight - queue.output))
    if not possible:
        raise DomainError('BUILDING_MANUFACTURE_ACCEL_BLOCKED', '没有可加速的制造空间或剩余方案', 409)
    needed = recipe.cost_point * possible - queue.progress
    points_per_unit = base_speed * source.labor_reduce_time
    ceiling = -(-needed // points_per_unit)
    if cost // unit > ceiling:
        raise DomainError('BUILDING_MANUFACTURE_ACCEL_EXCESS', '无人机请求超过当前方案可用上限', 409)
    added = min(points_per_unit * (cost // unit), needed)
    total = queue.progress + added
    completed = min(possible, total // recipe.cost_point)
    changed = replace(queue, remaining=queue.remaining - completed, output=queue.output + completed,
        progress=total - completed * recipe.cost_point, saved_time=queue.saved_time + added / base_speed)
    validate(source, changed)
    return Production(changed, completed,
        {row.item_id: row.count * completed for row in recipe.costs if completed}, Fraction(0))


def unpack(source, raw):
    if type(raw) is not dict or set(raw) != {'catalog_hash', 'formula_id', 'remaining', 'output', 'progress', 'saved_time'}:
        raise _bad()
    parts = {}
    for key in ('progress', 'saved_time'):
        value = raw[key]
        if type(value) is not dict or set(value) != {'numerator', 'denominator'}:
            raise _bad()
        n, d = value['numerator'], value['denominator']
        if type(n) is not int or type(d) is not int or d < 1:
            raise _bad()
        parts[key] = Fraction(n, d)
        if parts[key].numerator != n or parts[key].denominator != d:
            raise _bad('制造分数必须使用唯一规范形式')
    queue = Queue(raw['catalog_hash'], raw['formula_id'], raw['remaining'], raw['output'], **parts)
    validate(source, queue)
    return queue
