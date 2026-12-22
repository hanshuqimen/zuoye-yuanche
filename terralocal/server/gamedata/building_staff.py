"""Version-bound staffing inputs; buff descriptions are not executable effects."""
import copy
import math

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-staff-inputs-v1'
STAFF_ROOMS = {'CONTROL', 'DORMITORY', 'HIRE', 'MANUFACTURE', 'MEETING', 'POWER',
               'TRADING', 'TRAINING', 'WORKSHOP'}


def _int(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('基建进驻目录整数非法')
    return value


def _text(value):
    if type(value) is not str or not value:
        raise ValueError('基建进驻目录缺少明确字符串')
    return value


def _phase(value, maximum):
    if type(value) is str and value.startswith('PHASE_') and value[6:].isdigit():
        result = int(value[6:])
        if value != 'PHASE_' + str(result):
            raise ValueError('基建技能精英阶段不是规范值')
        value = result
    return _int(value, 0, maximum)


class StaffCatalog:
    def __init__(self, table, characters, *, data_hash):
        try:
            self.data_hash = _text(data_hash)
            self.display_factor = _int(table['manpowerDisplayFactor'], 1)
            if self.display_factor % 3600:
                raise ValueError('基建心情单位不能精确换算为秒')
            self.comfort_factor = _int(table['comfortManpowerRecoverFactor'], 1)
            self.control_cost = _int(table['controlData']['basicCostBuff'], -2_000_000_000)
            self.tired_threshold = _int(table['tiredApThreshold'])
            self.rooms = {}
            for kind, row in table['rooms'].items():
                if kind in STAFF_ROOMS:
                    if row['id'] != kind or not row['phases']:
                        raise ValueError('基建进驻房间身份或阶段缺失')
                    self.rooms[kind] = [_int(p['maxStationedNum'], 1, 128) for p in row['phases']]
            self.dorm_recovery = [_int(p['manpowerRecover']) for p in table['dormData']['phases']]
            if len(self.dorm_recovery) != len(self.rooms['DORMITORY']):
                raise ValueError('宿舍心情阶段与房间等级不一致')
            self.team_cost = {}
            for kind, name in (('MANUFACTURE', 'manufactManpowerCostByNum'), ('TRADING', 'tradingManpowerCostByNum')):
                rates = table[name]
                if type(rates) is not list or len(rates) != max(self.rooms[kind]) + 1:
                    raise ValueError('基建进驻人数与心情消耗档位不一致')
                self.team_cost[kind] = [_int(v, -2_000_000_000) for v in rates]
            self.buffs = {}
            for ident, row in table['buffs'].items():
                if (_text(ident) != row['buffId'] or row['roomType'] not in self.rooms
                        or type(row['description']) is not str or type(row['efficiency']) not in (int, float)
                        or not math.isfinite(row['efficiency']) or type(row['targets']) is not list
                        or any(type(t) is not str or not t for t in row['targets'])):
                    raise ValueError('基建技能身份、房间或说明参数非法')
                self.buffs[ident] = {key: copy.deepcopy(row[key]) for key in
                    ('buffId', 'buffName', 'roomType', 'buffCategory', 'description', 'efficiency', 'targets')}
                _text(row['buffName'])
                _text(row['buffCategory'])
            self.characters, self.level_limits = {}, {}
            for ident, row in table['chars'].items():
                if _text(ident) != row['charId'] or ident not in characters or type(row['buffChar']) is not list:
                    raise ValueError('基建干员引用或技能组非法')
                phases = characters[ident]['phases']
                limits = [_int(p['maxLevel'], 1) for p in phases]
                if not limits:
                    raise ValueError('基建干员缺少匹配的养成阶段')
                groups = []
                for group in row['buffChar']:
                    entries, seen = [], set()
                    if type(group['buffData']) is not list:
                        raise ValueError('基建技能组缺少明确解锁列表')
                    for entry in group['buffData']:
                        condition = entry['cond']
                        if type(condition) is not dict or set(condition) != {'phase', 'level'}:
                            raise ValueError('基建技能解锁条件不匹配')
                        phase = _phase(condition['phase'], len(limits) - 1)
                        level = _int(condition['level'], 1, limits[phase])
                        if entry['buffId'] not in self.buffs or (phase, level) in seen:
                            raise ValueError('基建技能引用缺失或同组解锁歧义')
                        seen.add((phase, level))
                        entries.append({'buff_id': entry['buffId'], 'phase': phase, 'level': level})
                    groups.append(sorted(entries, key=lambda e: (e['phase'], e['level'])))
                maximum = _int(row['maxManpower'], 1)
                if self.tired_threshold > maximum:
                    raise ValueError('疲劳阈值超过干员心情上限')
                self.characters[ident] = {'char_id': ident, 'maximum_ap': maximum, 'groups': groups}
                self.level_limits[ident] = limits
            if not self.characters or not self.buffs:
                raise ValueError('基建进驻目录缺少干员或技能')
            self.hash = fingerprint({'schema': SCHEMA, 'data_hash': self.data_hash, 'rooms': self.rooms,
                'characters': self.characters, 'level_limits': self.level_limits, 'buffs': self.buffs,
                'display_factor': self.display_factor, 'comfort_factor': self.comfort_factor,
                'control_cost': self.control_cost, 'dorm_recovery': self.dorm_recovery,
                'team_cost': self.team_cost, 'tired_threshold': self.tired_threshold})
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError('基建进驻目录缺少匹配的干员、房间、技能或心情定义') from error

    def _character(self, char_id):
        if type(char_id) is not str or char_id not in self.characters:
            raise DomainError('BUILDING_STAFF_CHARACTER_UNVERIFIED', '当前数据没有匹配的基建干员定义', 501)
        return self.characters[char_id]

    def character(self, char_id):
        return copy.deepcopy(self._character(char_id))

    def _qualified_character(self, char_id, *, phase, level):
        character = self._character(char_id)
        limits = self.level_limits[char_id]
        if (type(phase) is not int or not 0 <= phase < len(limits)
                or type(level) is not int or not 1 <= level <= limits[phase]):
            raise DomainError('BUILDING_STAFF_OPERATOR_STATE', '干员养成状态不在匹配定义中', 409)
        return character

    def validate_qualification(self, char_id, *, phase, level):
        """Check an immutable source qualification without materializing any buffs."""
        self._qualified_character(char_id, phase=phase, level=level)

    def capacity(self, room_id, level):
        if type(room_id) is not str or room_id not in self.rooms:
            raise DomainError('BUILDING_STAFF_ROOM_UNVERIFIED', '当前房间类型没有匹配的进驻规则', 501)
        if type(level) is not int or not 1 <= level <= len(self.rooms[room_id]):
            raise DomainError('BUILDING_STAFF_LEVEL', '当前房间等级没有匹配的进驻容量', 409)
        return self.rooms[room_id][level - 1]

    def active_buffs(self, char_id, *, phase, level, room_id=None):
        character = self._qualified_character(char_id, phase=phase, level=level)
        if room_id is not None and (type(room_id) is not str or room_id not in self.rooms):
            raise DomainError('BUILDING_STAFF_ROOM_UNVERIFIED', '当前房间类型没有匹配的进驻规则', 501)
        result = []
        for group in character['groups']:
            eligible = [entry for entry in group if (entry['phase'], entry['level']) <= (phase, level)]
            if eligible:
                entry = eligible[-1]
                buff = self.buffs[entry['buff_id']]
                if room_id is None or buff['roomType'] == room_id:
                    result.append(copy.deepcopy(buff))
        return result


def validate_table(table, characters, *, data_hash='staff-validation-only'):
    if type(table) is not dict or not ({'chars', 'buffs'} & table.keys()):
        return None
    return StaffCatalog(table, characters, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data.characters, data_hash=data.manifest['hash'])
