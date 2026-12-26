"""Exact one-clue collection cap with explicit extra-rate/eligibility inputs.

This layer draws no clue, claims no official rarity/dorm bonus and writes no
save. Extra bonuses and tired-worker eligibility must be declared by a caller.
"""
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError


def bad():
    return DomainError('BUILDING_MEETING_CLOCK_INPUT', '采集进度、附加率来源或疲劳资格没有完整绑定', 409)


def fraction(value, *, signed=False):
    if type(value) not in (int, Fraction) or not (-1000 if signed else 0) <= value <= (1000 if signed else 253_402_300_799):
        raise bad()
    return Fraction(value)


@dataclass(frozen=True)
class CollectionPool:
    progress: Fraction
    ready: bool = False


@dataclass(frozen=True)
class CollectionAdvance:
    pool: CollectionPool
    completed: int
    working_seconds: Fraction


def validate(rules, pool):
    if type(pool) is not CollectionPool or type(pool.ready) is not bool:
        raise bad()
    value = fraction(pool.progress)
    if value > rules.required_points or pool.ready != (value == rules.required_points):
        raise bad()
    return CollectionPool(value, pool.ready)


def rate_source(frame, slot, value):
    workers = {ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot}
    if (type(value) is not dict or set(value) != {'policy', 'room_bonus', 'worker_bonuses', 'allow_tired'}
            or type(value['policy']) is not str or not 1 <= len(value['policy']) <= 128
            or not value['policy'].strip() or '\x00' in value['policy']
            or type(value['allow_tired']) is not bool or type(value['worker_bonuses']) is not dict
            or set(value['worker_bonuses']) != workers):
        raise bad()
    return {'policy': value['policy'], 'room_bonus': fraction(value['room_bonus'], signed=True),
        'worker_bonuses': {ident: fraction(amount, signed=True) for ident, amount in value['worker_bonuses'].items()},
        'allow_tired': value['allow_tired']}


def speed(rules, morale_rules, frame, bonuses, slot, extra):
    if rules.data_hash != morale_rules.data_hash:
        raise DomainError('BUILDING_MEETING_CLOCK_SOURCE', '会客室与心情必须使用同一版本来源', 503)
    room = frame['rooms'].get(slot)
    if room is None or room['kind'] != 'MEETING':
        raise bad()
    phase = rules.phase(room['level'])
    if phase.staff != morale_rules.capacities['MEETING'][room['level'] - 1]:
        raise DomainError('BUILDING_MEETING_CLOCK_SOURCE', '会客室采集与进驻容量没有匹配', 503)
    declared = rate_source(frame, slot, extra)
    workers = {ident: worker for ident, worker in frame['workers'].items() if worker['slot_id'] == slot}
    active = {ident for ident, worker in workers.items() if worker['ap'] > morale_rules.tired_threshold}
    if not workers or room['status'] != 'WORKING' or not active and not declared['allow_tired']:
        return Fraction(0)
    extra_rate = declared['room_bonus'] + sum((declared['worker_bonuses'][ident] for ident in active), Fraction(0))
    rate = phase.gathering_speed * (1 + len(active) * rules.worker_speed + bonuses.rooms[slot].meeting_speed + extra_rate)
    if rate < 0:
        raise DomainError('BUILDING_MEETING_RATE_UNVERIFIED', '采集技能组合产生负速度，不能倒退结算', 501)
    return Fraction(rate)


def advance(rules, pool, seconds, rate):
    pool, duration, rate = validate(rules, pool), fraction(seconds), fraction(rate)
    if pool.ready or not rate or not duration:
        return CollectionAdvance(pool, 0, Fraction(0))
    working = min(duration, (rules.required_points - pool.progress) / rate)
    progress = pool.progress + rate * working
    after = CollectionPool(progress, progress == rules.required_points)
    return CollectionAdvance(validate(rules, after), int(after.ready), working)


def collect(rules, pool):
    pool = validate(rules, pool)
    if not pool.ready:
        raise DomainError('BUILDING_MEETING_NOT_READY', '尚无完成的采集来源可以领取', 409)
    return CollectionPool(Fraction(0), False)
