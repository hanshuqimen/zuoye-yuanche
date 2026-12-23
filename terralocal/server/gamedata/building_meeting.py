"""Immutable meeting/clue inputs from the matching clear client tables.

Record numbers and type display numbers are independent declarations. This
catalog supplies no draw probabilities, saved inventory or reward eligibility.
"""
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-meeting-clue-inputs-v1'
POLICY = {'scope': 'declared-meeting-and-clue-inputs', 'initial_inventory': 'explicit-source-required',
    'record_and_type_numbers': 'independent', 'draw_distribution': 'not-declared-by-this-catalog',
    'reward_eligibility': 'separate-transaction-source-required', 'native_consumption_verified': False}
INTEGER_CONSTANTS = {'inventoryLimit', 'outputBasicBonus', 'outputOperatorsBonus', 'cluePointLimit',
    'expiredDays', 'transferBonus', 'recycleBonus', 'expiredBonus', 'communicationDuration',
    'initiatorBonus', 'participantsBonus'}
TABLE_KEYS = INTEGER_CONSTANTS | {'clues', 'clueTypes', 'receiveTimeBonus',
    'messageLeaveBoardConstData', 'commuFoldDuration'}
BOARD_COUNTS = {'visitorBonus', 'visitorBonusLimit', 'visitorToWeek', 'visitorPreWeek'}
BOARD_TEXT = {'bonusToast', 'bonusLimitText', 'recordsTextBonus', 'recordsTextTip'}


def _int(value, low=0, high=2_000_000_000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('会客室规则整数或范围不匹配')
    return value


def _fraction(value):
    if type(value) not in (int, float):
        raise ValueError('会客室规则需要明确的有限数值')
    result = Fraction(str(value))
    if not 0 <= result <= 1000:
        raise ValueError('会客室规则数值越界')
    return result


def _id(value):
    if type(value) is not str or re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,95}', value) is None:
        raise ValueError('线索或类型ID不匹配')
    return value


def _text(value, limit=4096):
    if type(value) is not str or not 1 <= len(value) <= limit or '\x00' in value:
        raise ValueError('线索或留言文本不是明确的有界字符串')
    return value


@dataclass(frozen=True)
class ClueDefinition:
    id: str
    type: str
    number: int
    name: str

    def definition(self):
        return {'clueId': self.id, 'clueType': self.type, 'number': self.number, 'clueName': self.name}


@dataclass(frozen=True)
class MeetingPhase:
    gathering_speed: int
    friend_slots: int
    visitors: int
    staff: int


@dataclass(frozen=True, init=False)
class MeetingRules:
    data_hash: str
    slot_id: str
    worker_speed: Fraction
    phases: tuple[MeetingPhase, ...]
    clues: Mapping[str, ClueDefinition]
    types: Mapping[str, int]
    pairs: Mapping[tuple[str, int], str]
    constants: Mapping[str, int]
    receive_bonuses: Mapping[int, int]
    message_board: Mapping[str, int | str]
    fold_duration: Fraction
    credit_item_id: str
    hash: str
    _definition: str

    def __init__(self, table, clues, items, *, data_hash):
        try:
            if (type(table) is not dict or type(clues) is not dict or set(clues) != TABLE_KEYS
                    or type(items) is not dict or type(data_hash) is not str or not data_hash):
                raise ValueError('线索表、会客室输入或来源不完整')
            meeting, room = table['meetingData'], table['rooms']['MEETING']
            slot_id = _text(table['meetingSlotId'], 96)
            slot = table['layouts']['v0']['slots'][slot_id]
            if (type(meeting) is not dict or set(meeting) != {'basicSpeedBuff', 'phases'}
                    or type(meeting['phases']) is not list or not 1 <= len(meeting['phases']) <= 32
                    or type(room['phases']) is not list or len(meeting['phases']) != len(room['phases'])
                    or type(room['maxCount']) is not int or room['maxCount'] != 1
                    or room['id'] != 'MEETING' or room['category'] != slot['category'] or room['size'] != slot['size']):
                raise ValueError('会客室阶段、唯一房间及声明舱位不匹配')
            phases = []
            for phase, facility in zip(meeting['phases'], room['phases'], strict=True):
                if type(phase) is not dict or set(phase) != {'gatheringSpeed', 'friendSlotInc', 'maxVisitorNum'}:
                    raise ValueError('会客室阶段缺少明确速度、好友或访客容量')
                phases.append(MeetingPhase(_int(phase['gatheringSpeed'], 1), _int(phase['friendSlotInc']),
                    _int(phase['maxVisitorNum']), _int(facility['maxStationedNum'], 1, 128)))
            if type(clues['clueTypes']) is not list or not 1 <= len(clues['clueTypes']) <= 32:
                raise ValueError('线索类型目录不是明确列表')
            types, numbers = {}, set()
            for row in clues['clueTypes']:
                if type(row) is not dict or set(row) != {'clueType', 'clueNumber'}:
                    raise ValueError('线索类型定义字段不匹配')
                ident, number = _id(row['clueType']), _int(row['clueNumber'], 1, 32)
                if ident in types or number in numbers:
                    raise ValueError('线索类型或展示编号重复')
                types[ident] = number
                numbers.add(number)
            if numbers != set(range(1, len(types) + 1)):
                raise ValueError('线索类型展示编号不是完整连续定义')
            if type(clues['clues']) is not list or not 1 <= len(clues['clues']) <= 16384:
                raise ValueError('线索记录目录不是明确的有界列表')
            definitions, pairs = {}, {}
            for row in clues['clues']:
                if type(row) is not dict or set(row) != {'clueId', 'clueType', 'clueName', 'number'}:
                    raise ValueError('线索记录字段不匹配')
                ident, kind, number = _id(row['clueId']), _id(row['clueType']), _int(row['number'], 1, 32)
                if kind not in types or number not in numbers or ident in definitions or (kind, number) in pairs:
                    raise ValueError('线索记录引用未知类型/编号或存在重复定义')
                definitions[ident] = ClueDefinition(ident, kind, number, _text(row['clueName'], 256))
                pairs[kind, number] = ident
            if set(types) != {row.type for row in definitions.values()}:
                raise ValueError('存在没有任何线索记录的类型')
            constants = {key: _int(clues[key], 1 if key in {
                'inventoryLimit', 'cluePointLimit', 'expiredDays', 'communicationDuration'} else 0)
                for key in INTEGER_CONSTANTS}
            if type(clues['receiveTimeBonus']) is not list or len(clues['receiveTimeBonus']) > 1024:
                raise ValueError('接收奖励定义不是明确的有界列表')
            bonuses = {}
            for row in clues['receiveTimeBonus']:
                if type(row) is not dict or set(row) != {'receiveTimes', 'receiveBonus'}:
                    raise ValueError('接收奖励定义字段不匹配')
                count, bonus = _int(row['receiveTimes'], 1), _int(row['receiveBonus'])
                if count in bonuses:
                    raise ValueError('接收奖励次数重复')
                bonuses[count] = bonus
            board = clues['messageLeaveBoardConstData']
            if type(board) is not dict or set(board) != BOARD_COUNTS | BOARD_TEXT:
                raise ValueError('留言板定义缺少明确参数或文本')
            board = {key: _int(value) if key in BOARD_COUNTS else _text(value) for key, value in board.items()}
            if 'SOCIAL_PT' not in items or items['SOCIAL_PT'].get('itemType') != 'SOCIAL_PT':
                raise ValueError('会客室信用物品没有匹配定义')
            values = {'data_hash': data_hash, 'slot_id': slot_id, 'worker_speed': _fraction(meeting['basicSpeedBuff']),
                'phases': tuple(phases), 'clues': MappingProxyType(definitions), 'types': MappingProxyType(types),
                'pairs': MappingProxyType(pairs), 'constants': MappingProxyType(constants),
                'receive_bonuses': MappingProxyType(bonuses), 'message_board': MappingProxyType(board),
                'fold_duration': _fraction(clues['commuFoldDuration']), 'credit_item_id': 'SOCIAL_PT'}
            for name, value in values.items():
                object.__setattr__(self, name, value)
            definition = {'schema': SCHEMA, 'data_hash': data_hash, 'slot_id': slot_id,
                'worker_speed': str(self.worker_speed), 'phases': [
                    {'speed': row.gathering_speed, 'friend_slots': row.friend_slots,
                     'visitor_capacity': row.visitors, 'staff_capacity': row.staff} for row in phases],
                'clues': [definitions[key].definition() for key in sorted(definitions)],
                'types': dict(sorted(types.items())), 'constants': dict(sorted(constants.items())),
                'receive_bonuses': {str(key): bonuses[key] for key in sorted(bonuses)},
                'message_board': dict(board), 'fold_duration': str(self.fold_duration),
                'credit_item_id': self.credit_item_id, 'policy': dict(POLICY)}
            object.__setattr__(self, '_definition', json.dumps(definition, ensure_ascii=False, allow_nan=False))
            object.__setattr__(self, 'hash', fingerprint(definition))
        except (KeyError, TypeError, AttributeError, IndexError, ZeroDivisionError, OverflowError) as error:
            raise ValueError('会客室缺少匹配明文线索、阶段或引用定义') from error

    @property
    def required_points(self):
        return self.constants['cluePointLimit']

    @property
    def inventory_limit(self):
        return self.constants['inventoryLimit']

    def phase(self, level):
        if type(level) is not int or not 1 <= level <= len(self.phases):
            raise DomainError('BUILDING_MEETING_LEVEL_UNVERIFIED', '会客室等级没有匹配定义', 501)
        return self.phases[level - 1]

    def clue(self, ident):
        if type(ident) is not str or ident not in self.clues:
            raise DomainError('BUILDING_MEETING_CLUE_UNKNOWN', '线索ID没有匹配定义', 404)
        return self.clues[ident]

    def definition(self):
        return json.loads(self._definition)


def validate_table(table, clues, items, *, data_hash='validation-only'):
    return None if clues is None else MeetingRules(table, clues, items, data_hash=data_hash)


def catalog(data):
    if data is None or 'clue_data' not in data.manifest['tables']:
        return None
    if 'building_data' not in data.manifest['tables'] or getattr(data, 'construction_catalog', None) is None:
        raise ValueError('已声明线索表缺少会客室建造来源')
    return MeetingRules(data.table('building_data'), data.table('clue_data'), data.items, data_hash=data.manifest['hash'])
