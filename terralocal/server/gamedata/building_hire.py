"""Version-bound office points, capacities and explicit recruitment-slot gates."""
import re
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-office-inputs-v1'
SOURCE = 'https://prts.wiki/w/%E5%8A%9E%E5%85%AC%E5%AE%A4'
POLICY = {'ordinary_modifiers': 'additive', 'staff_required': True,
    'worker_bonus': 'above-matched-tired-threshold', 'full': 'stop-without-banked-work',
    'initial_balance': 'explicit-only', 'recruit_slot_gate': 'completed-room-and-matched-lock-definition',
    'native_consumption_verified': False}


def _int(value, low=0, high=2_000_000_000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('办公室规则整数或范围不匹配')
    return value


def _number(value, low=0, high=1000):
    if type(value) not in (int, float):
        raise ValueError('办公室速度或折扣必须为明确数值')
    result = Fraction(str(value))
    if not low <= result <= high:
        raise ValueError('办公室数值越界')
    return result


class HireRules:
    def __init__(self, table, *, data_hash, locked_strings=None):
        try:
            hire, room = table['hireData'], table['rooms']['HIRE']
            if (type(data_hash) is not str or not data_hash or type(hire) is not dict
                    or set(hire) != {'basicSpeedBuff', 'phases'} or type(hire['phases']) is not list
                    or type(room['phases']) is not list or not 1 <= len(hire['phases']) <= 32
                    or len(hire['phases']) != len(room['phases'])
                    or type(room['maxCount']) is not int or room['maxCount'] != 1):
                raise ValueError('办公室业务阶段与唯一房间定义不匹配')
            self.data_hash = data_hash
            self.required_points = _int(table['humanResourceLimit'], 1)
            self.worker_speed = _number(hire['basicSpeedBuff'])
            self.phases = []
            for phase, facility in zip(hire['phases'], room['phases'], strict=True):
                if type(phase) is not dict or set(phase) != {'economizeRate', 'refreshTimes', 'resSpeed'}:
                    raise ValueError('办公室阶段缺少明确的速度、次数或折扣定义')
                self.phases.append((_int(phase['resSpeed'], 1), _int(phase['refreshTimes'], 1),
                    _int(facility['maxStationedNum'], 1, 128), _number(phase['economizeRate'], 0, 1)))
            self.phases = tuple(self.phases)
            self.slot_levels = {}
            if locked_strings is not None:
                if (type(locked_strings) is not list or len(locked_strings) != 4
                        or any(type(value) is not str or not value for value in locked_strings)
                        or locked_strings[:2] != ['通关0-2后解锁'] * 2):
                    raise ValueError('公招锁定定义未匹配当前初始关卡和四槽合同')
                for slot, label in enumerate(locked_strings[2:], 2):
                    match = re.fullmatch(r'人力办公室([1-9]\d*)级后解锁', label)
                    if match is None:
                        raise ValueError('公招额外槽位缺少明确办公室等级')
                    self.slot_levels[slot] = _int(int(match.group(1)), 1, len(self.phases))
                if self.slot_levels[2] >= self.slot_levels[3]:
                    raise ValueError('公招额外槽位的办公室等级应依次开放')
            self.hash = fingerprint(self.definition())
        except (KeyError, TypeError, AttributeError, ZeroDivisionError, OverflowError) as error:
            raise ValueError('办公室缺少匹配的明文阶段或招募锁定输入') from error

    def phase(self, level):
        if type(level) is not int or not 1 <= level <= len(self.phases):
            raise DomainError('BUILDING_HIRE_LEVEL_UNVERIFIED', '办公室等级没有匹配的联络规则', 501)
        return self.phases[level - 1]

    def definition(self):
        return {'schema': SCHEMA, 'data_hash': self.data_hash, 'required_points': self.required_points,
            'worker_speed': str(self.worker_speed), 'phases': [
                {'speed': speed, 'capacity': capacity, 'staff_capacity': staff, 'economize_rate': str(discount)}
                for speed, capacity, staff, discount in self.phases],
            'slot_levels': {str(key): value for key, value in self.slot_levels.items()},
            'policy': dict(POLICY), 'source': SOURCE}


def validate_table(table, *, constants=None, data_hash='validation-only'):
    if type(table) is not dict or 'humanResourceLimit' not in table:
        return None
    if constants is not None and type(constants) is not dict:
        raise ValueError('办公室公招锁定常量不是明确对象')
    return HireRules(table, data_hash=data_hash,
        locked_strings=constants.get('normalRecruitLockedString') if constants is not None else None)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), constants=data.constants, data_hash=data.manifest['hash'])
