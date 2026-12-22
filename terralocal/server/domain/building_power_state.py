"""Canonical charging source embedded in v5, sharing the existing drone wallet."""
import copy
from fractions import Fraction

from terralocal.server.domain import building_power_math as charging
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value


def bad():
    return DomainError('BUILDING_POWER_STATE_INVALID', '充能来源、精确相位或共享扣款切点不匹配', 503)


def source(data):
    value = getattr(data, 'building_power_rules', None)
    if value is None:
        raise DomainError('BUILDING_POWER_UNAVAILABLE', '当前数据缺少匹配发电充能来源', 501)
    return value


def pack(data, battery, *, room_cut, clearing_cut, debit_cut):
    battery = charging.validate(source(data), battery)
    if any(type(n) is not int or not 0 <= n <= 2_147_483_647 for n in (room_cut, clearing_cut, debit_cut)):
        raise bad()
    progress = Fraction(battery.progress)
    return {'catalog_hash': source(data).hash, 'battery': {'value': battery.value, 'capacity': battery.capacity,
            'progress': {'numerator': progress.numerator, 'denominator': progress.denominator}},
            'room_cut': room_cut, 'clearing_cut': clearing_cut, 'debit_cut': debit_cut}


def unpack(data, value):
    try:
        if type(value) is not dict or set(value) != {'catalog_hash', 'battery', 'room_cut', 'clearing_cut', 'debit_cut'}:
            raise bad()
        raw = value['battery']
        if type(raw) is not dict or set(raw) != {'value', 'capacity', 'progress'}:
            raise bad()
        phase = raw['progress']
        if (type(phase) is not dict or set(phase) != {'numerator', 'denominator'}
                or type(phase['numerator']) is not int or type(phase['denominator']) is not int
                or phase['denominator'] < 1):
            raise bad()
        battery = charging.Battery(raw['value'], Fraction(phase['numerator'], phase['denominator']), raw['capacity'])
        expected = pack(data, battery, **{key: value[key] for key in ('room_cut', 'clearing_cut', 'debit_cut')})
        if not same_json_value(expected, value):
            raise bad()
        return battery
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise bad() from error


def replace(data, value, battery, **cuts):
    unpack(data, value)
    return pack(data, battery, **{key: cuts.get(key, value[key]) for key in ('room_cut', 'clearing_cut', 'debit_cut')})


def debit(data, value, cost):
    battery = unpack(data, value)
    if type(cost) is not int or cost < 1 or cost > battery.value:
        raise DomainError('INSUFFICIENT_LABOR', '无人机不足或扣款计量非法', 409)
    return replace(data, value, charging.Battery(battery.value - cost, battery.progress, battery.capacity),
                   debit_cut=value['debit_cut'] + 1)


def inputs(value):
    return {**{key: copy.deepcopy(item) for key, item in value.items() if key != 'battery'},
            'capacity': value['battery']['capacity']}
