"""Exact contact-point forecasts; no player pool or saved-clock adoption here."""
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError


def _bad():
    return DomainError('BUILDING_HIRE_INPUT', '办公室联络余额、精确进度或时间不匹配', 409)


def _fraction(value):
    if type(value) not in (int, Fraction) or value < 0:
        raise _bad()
    return Fraction(value)


@dataclass(frozen=True)
class ContactPool:
    count: int
    progress: Fraction


@dataclass(frozen=True)
class ContactAdvance:
    pool: ContactPool
    completed: int
    working_seconds: Fraction
    stopped: bool


def validate(rules, level, pool):
    capacity = rules.phase(level)[1]
    if (not isinstance(pool, ContactPool) or type(pool.count) is not int
            or not 0 <= pool.count <= capacity):
        raise _bad()
    progress = _fraction(pool.progress)
    if progress >= rules.required_points or pool.count == capacity and progress:
        raise _bad()
    return ContactPool(pool.count, progress)


def speed(rules, morale_rules, frame, bonuses, slot):
    if rules.data_hash != morale_rules.data_hash:
        raise DomainError('BUILDING_HIRE_SOURCE', '办公室与心情必须使用同一版本来源', 503)
    room = frame['rooms'].get(slot)
    if room is None or room['kind'] != 'HIRE':
        raise _bad()
    base, _, capacity, _ = rules.phase(room['level'])
    if capacity != morale_rules.capacities['HIRE'][room['level'] - 1]:
        raise DomainError('BUILDING_HIRE_SOURCE', '办公室联络与进驻容量没有匹配', 503)
    workers = [worker for worker in frame['workers'].values() if worker['slot_id'] == slot]
    if not workers or room['status'] != 'WORKING':
        return Fraction(0)
    active = sum(worker['ap'] > morale_rules.tired_threshold for worker in workers)
    rate = base * (1 + active * rules.worker_speed + bonuses.rooms[slot].hire_speed)
    if rate < 0:
        raise DomainError('BUILDING_HIRE_RATE_UNVERIFIED', '办公室技能组合产生负联络速度，不能倒退结算', 501)
    return Fraction(rate)


def advance(rules, level, pool, seconds, rate):
    pool = validate(rules, level, pool)
    duration, rate = _fraction(seconds), _fraction(rate)
    if duration > 253_402_300_799:
        raise _bad()
    capacity = rules.phase(level)[1]
    if pool.count == capacity or not rate or not duration:
        return ContactAdvance(pool, 0, Fraction(0) if pool.count == capacity or not rate else duration,
                              pool.count == capacity)
    needed = (capacity - pool.count) * rules.required_points - pool.progress
    working = min(duration, needed / rate)
    completed, progress = divmod(pool.progress + working * rate, rules.required_points)
    after = ContactPool(pool.count + int(completed), progress)
    return ContactAdvance(validate(rules, level, after), int(completed), working, after.count == capacity)
