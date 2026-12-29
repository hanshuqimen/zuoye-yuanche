"""Exact base-rate forecasts; no initial balances, skill execution or save writes."""
import copy
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError

WORK_ROOMS = {'CONTROL', 'POWER', 'HIRE', 'MEETING', 'MANUFACTURE', 'TRADING'}


def _bad(message='基础心情输入字段或数值不匹配'):
    return DomainError('BUILDING_MORALE_INPUT', message, 409)


def _int(value, low=0, high=253_402_300_799):
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _ap(value, maximum):
    if type(value) not in (int, Fraction) or not 0 <= value <= maximum:
        raise _bad('心情必须为明确给定且未超上限的精确数值')
    return Fraction(value)


def wire_rate_compat(rate):
    """Integer presentation aligned with the cited public implementation, pending native acceptance."""
    if type(rate) not in (int, Fraction):
        raise _bad()
    value = Fraction(rate) + Fraction(1, 2)
    return value.numerator // value.denominator


def normalise(rules, frame):
    if type(frame) is not dict or set(frame) != {'rooms', 'workers'}:
        raise _bad()
    rooms, workers = frame['rooms'], frame['workers']
    if type(rooms) is not dict or type(workers) is not dict:
        raise _bad()
    clean_rooms, room_counts = {}, Counter()
    for slot, room in rooms.items():
        if type(slot) is not str or not slot or type(room) is not dict or set(room) != {'kind', 'level', 'status', 'comfort'}:
            raise _bad()
        kind = room['kind']
        if type(kind) is not str or kind not in rules.capacities:
            raise DomainError('BUILDING_MORALE_ROOM_UNVERIFIED', '当前房间类型没有基础心情定义', 501)
        level = _int(room['level'], 1, len(rules.capacities[kind]))
        status = room['status']
        allowed = ({'REST'} if kind == 'DORMITORY' else {'INSTANT', 'STOPPED'} if kind == 'WORKSHOP'
                   else {'TRAINEE', 'STOPPED', 'WORKING'} if kind == 'TRAINING' else {'WORKING', 'STOPPED'})
        if type(status) is not str or status not in allowed:
            raise _bad('需要明确匹配的设施工作状态，不能由进驻推断正在生产')
        comfort = _int(room['comfort'])
        if (kind == 'DORMITORY' and comfort > min(rules.global_comfort_limit, rules.comfort_limits[level - 1])
                or kind != 'DORMITORY' and comfort != 0):
            raise _bad('氛围值未匹配当前宿舍等级')
        room_counts[kind] += 1
        if rules.room_limits[kind] != -1 and room_counts[kind] > rules.room_limits[kind]:
            raise _bad('同类房间数量超过匹配版本上限')
        clean_rooms[slot] = dict(room)
    clean_workers, occupied = {}, set()
    for ident, worker in workers.items():
        if (type(ident) is not str or len(ident) > 10 or not ident.isascii() or not ident.isdigit()
                or str(int(ident)) != ident or not 1 <= int(ident) <= 2_147_483_647
                or type(worker) is not dict or set(worker) != {'char_id', 'slot_id', 'index', 'ap'}):
            raise _bad()
        char = worker['char_id']
        if type(char) is not str or char not in rules.characters:
            raise DomainError('BUILDING_MORALE_CHARACTER_UNVERIFIED', '当前干员没有匹配的心情上限', 501)
        value = _ap(worker['ap'], rules.characters[char]['maximum_ap'])
        slot = worker['slot_id']
        if type(slot) is not str or type(worker['index']) is not int:
            raise _bad()
        if slot == '':
            if worker['index'] != -1:
                raise _bad('未进驻干员必须使用空位置')
        else:
            room = clean_rooms.get(slot)
            if room is None:
                raise _bad('进驻心情引用了不存在的房间')
            _int(worker['index'], 0, rules.capacities[room['kind']][room['level'] - 1] - 1)
            if (slot, worker['index']) in occupied:
                raise _bad('同一位置存在重复干员')
            occupied.add((slot, worker['index']))
        clean_workers[ident] = {**worker, 'ap': value}
    return {'rooms': clean_rooms, 'workers': clean_workers}


def _rates(rules, frame, *, training_enabled=False):
    if type(training_enabled) is not bool:
        raise _bad()
    rooms, workers = frame['rooms'], frame['workers']
    if not training_enabled and (any(room['kind'] == 'TRAINING' and room['status'] == 'WORKING' for room in rooms.values())
            or any(worker['index'] == 0 and rooms.get(worker['slot_id'], {}).get('kind') == 'TRAINING' for worker in workers.values())):
        raise DomainError('BUILDING_MORALE_INSTRUCTOR_UNVERIFIED', '训练协助心情需要独立的共同时间轴消费者', 501)
    active = Counter(worker['slot_id'] for worker in workers.values() if worker['slot_id']
        and rooms[worker['slot_id']]['status'] == 'WORKING' and worker['ap'] > rules.tired_threshold)
    control = sum(active[slot] for slot, room in rooms.items() if room['kind'] == 'CONTROL')
    base = Fraction(rules.display_factor, 3600)
    rates = {}
    for ident, worker in workers.items():
        slot = worker['slot_id']
        room = rooms.get(slot)
        if (room is None or room['status'] in {'STOPPED', 'INSTANT', 'TRAINEE'}
                or room['kind'] == 'TRAINING' and worker['index'] == 1):
            rate = Fraction(0)
        elif room['kind'] == 'DORMITORY':
            rate = Fraction(rules.dorm_recovery[room['level'] - 1]) + Fraction(room['comfort'], rules.comfort_factor)
        else:
            rate = -base - rules.control_cost * control
            if room['kind'] in rules.team_cost:
                rate -= rules.team_cost[room['kind']][active[slot]]
            if rate > 0:
                raise DomainError('BUILDING_MORALE_BASE_REGIME_UNVERIFIED', '当前自定义基础参数会使工作区恢复，尚未匹配该基础规则', 501)
        rates[ident] = rate
    return rates


def base_rates(rules, frame, *, training_enabled=False):
    """Nominal base AP units/second; dorm/zero clamps do not change the quoted facility rate."""
    return _rates(rules, normalise(rules, frame), training_enabled=training_enabled)


@dataclass(frozen=True)
class Forecast:
    frame: dict
    rates: dict
    segments: tuple
    skill_effects_included: bool = False


def advance(rules, frame, seconds):
    """Integrate exact fractions and recompute reductions when active workers become tired."""
    remaining = Fraction(_int(seconds))
    result = normalise(rules, frame)
    segments = []
    # Base work rates cannot be positive. Each worker crosses the tired threshold
    # at most once; resting workers never contribute to work-area reductions.
    maximum_segments = len(result['workers']) + 1
    while remaining:
        rates = _rates(rules, result)
        duration = remaining
        for ident, worker in result['workers'].items():
            room = result['rooms'].get(worker['slot_id'])
            if (room is not None and room['status'] == 'WORKING'
                    and worker['ap'] > rules.tired_threshold and rates[ident] < 0):
                duration = min(duration, (worker['ap'] - rules.tired_threshold) / -rates[ident])
        if duration <= 0 or len(segments) >= maximum_segments:
            raise ValueError('基础心情结算未取得时间进展')
        tired = []
        for ident, worker in result['workers'].items():
            before = worker['ap']
            maximum = rules.characters[worker['char_id']]['maximum_ap']
            worker['ap'] = min(Fraction(maximum), max(Fraction(0), before + duration * rates[ident]))
            room = result['rooms'].get(worker['slot_id'])
            if (room is not None and room['status'] == 'WORKING'
                    and before > rules.tired_threshold and worker['ap'] <= rules.tired_threshold):
                tired.append(ident)
        segments.append({'duration': duration, 'became_tired': sorted(tired, key=int)})
        remaining -= duration
    return Forecast(copy.deepcopy(result), _rates(rules, result), tuple(segments))
