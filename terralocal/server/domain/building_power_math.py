"""Exact charging phase, including discarded whole drones while full.

This is a forecast input/output, not a second player wallet. Persistent adoption
must bind it to the construction ledger before any protocol uses these values.
"""
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError


def _bad():
    return DomainError('BUILDING_POWER_INPUT', '无人机充能需要明确余额、容量与精确相位', 409)


@dataclass(frozen=True)
class Battery:
    value: int
    progress: Fraction
    capacity: int


@dataclass(frozen=True)
class Charge:
    battery: Battery
    generated: int
    stored: int
    overflow: int


@dataclass(frozen=True)
class Projection:
    battery: Battery
    speed: Fraction
    generated: int
    stored: int
    overflow: int


def _fraction(value):
    if type(value) not in (int, Fraction) or value < 0:
        raise _bad()
    return Fraction(value)


def validate(rules, battery):
    if (not isinstance(battery, Battery) or type(battery.value) is not int
            or type(battery.capacity) is not int or not 0 <= battery.value <= battery.capacity <= 2_000_000_000):
        raise _bad()
    progress = _fraction(battery.progress)
    if progress >= rules.recovery_seconds:
        raise _bad()
    return Battery(battery.value, progress, battery.capacity)


def speed(rules, morale_rules, frame, bonuses):
    if rules.data_hash != morale_rules.data_hash:
        raise DomainError('BUILDING_POWER_SOURCE', '充能与心情必须使用同一版本来源', 503)
    result = Fraction(1)
    for slot, room in frame['rooms'].items():
        if room['kind'] != 'POWER':
            continue
        if (not 1 <= room['level'] <= len(rules.capacities)
                or rules.capacities[room['level'] - 1] != morale_rules.capacities['POWER'][room['level'] - 1]):
            raise DomainError('BUILDING_POWER_SOURCE', '充能进驻容量未匹配心情来源', 503)
        if room['status'] != 'WORKING':
            continue
        active = sum(worker['slot_id'] == slot and worker['ap'] > morale_rules.tired_threshold
                     for worker in frame['workers'].values())
        result += active * rules.worker_speed + bonuses.rooms[slot].drone_speed
    if result < 0:
        raise DomainError('BUILDING_POWER_RATE_UNVERIFIED', '当前技能组合产生负充能速度，不能倒退结算', 501)
    return result


def advance(rules, battery, seconds, rate):
    battery = validate(rules, battery)
    duration, rate = _fraction(seconds), _fraction(rate)
    if duration > 253_402_300_799:
        raise _bad()
    return apply_work(rules, battery, duration * rate)


def apply_work(rules, battery, work):
    """Apply an exact charging-work integral, not elapsed wall-clock seconds."""
    battery = validate(rules, battery)
    generated, progress = divmod(battery.progress + _fraction(work), rules.recovery_seconds)
    generated = int(generated)
    stored = min(battery.capacity - battery.value, generated)
    return Charge(Battery(battery.value + stored, progress, battery.capacity), generated, stored, generated - stored)
