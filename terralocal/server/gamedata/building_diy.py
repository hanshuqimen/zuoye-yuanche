"""Versioned ordinary-dorm physical layouts and data-driven ambience."""
import copy
from collections import Counter

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'dorm-physical-diy-v1'
DEFAULT_MARKER = 'default_diy_rule'
LOCATIONS = {'FLOOR', 'CARPET', 'WALL', 'POSTER', 'CEILING', 'CEILINGDECAL', 'NONE'}


def _int(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('宿舍布置目录整数非法')
    return value


def _size(value):
    if type(value) is not dict or set(value) != {'col', 'row'}:
        raise ValueError('宿舍布置网格尺寸非法')
    return {key: _int(value[key], 1, 10000) for key in ('col', 'row')}


class DiyCatalog:
    def __init__(self, table, *, data_hash):
        try:
            room = table['rooms']['DORMITORY']
            self.rooms = copy.deepcopy(room)
            self.prefabs = copy.deepcopy(table['prefabs'])
            self.furnitures = {}
            fields = ('id', 'type', 'location', 'width', 'depth', 'height', 'comfort', 'enableRoomType', 'enableRotate')
            for ident, item in table['customData']['furnitures'].items():
                values = {key: item[key] for key in fields}
                if (type(ident) is not str or not ident or values['id'] != ident
                        or values['location'] not in LOCATIONS or type(values['type']) is not str
                        or type(values['enableRotate']) is not bool):
                    raise ValueError('宿舍家具类型或身份非法')
                for key in ('width', 'height', 'depth'):
                    _int(values[key], 1, 10000)
                _int(values['comfort'])
                _int(values['enableRoomType'], 0, 2_000_000_000)
                self.furnitures[ident] = values
            self.groups = {}
            for ident, row in table['customData']['groups'].items():
                members = row['furniture']
                if (row['id'] != ident or type(members) is not list or not members
                        or len(members) != len(set(members)) or not set(members) <= self.furnitures.keys()
                        or _int(row['count'], 1) != len(members)):
                    raise ValueError('未匹配的宿舍家具套件计数或引用')
                self.groups[ident] = {'members': sorted(members), 'comfort': _int(row['comfort'])}
            self.duplicate_limit = _int(table['furniDuplicationLimit'], 1, 1024)
            self.global_limit = _int(table['comfortLimit'], 1)
            phases = table['dormData']['phases']
            if type(phases) is not list or len(phases) != len(room['phases']):
                raise ValueError('宿舍布置等级与氛围上限不匹配')
            self.limits = {level: _int(row['decorationLimit'], 1, self.global_limit) for level, row in enumerate(phases, 1)}
            self.defaults = copy.deepcopy(table['customData']['defaultFurnitures'])
            self.data_hash = data_hash
            if type(data_hash) is not str or not data_hash:
                raise ValueError('宿舍布置缺少数据身份')
            for level in self.limits:
                self._prefab(level)
            # Canonical rule/catalog identity, never a file SHA.
            self.hash = fingerprint({'schema': SCHEMA, 'data_hash': data_hash, 'room': self.rooms,
                'prefabs': self.prefabs, 'furnitures': self.furnitures, 'groups': self.groups,
                'limits': self.limits, 'duplicate_limit': self.duplicate_limit, 'defaults': self.defaults,
                'background_policy': 'unverified', 'max_positioned_items': 1024})
            self.solution(self.default_solution(), level=1)
        except (KeyError, TypeError, IndexError, AttributeError) as error:
            raise ValueError('宿舍布置缺少匹配的家具、套件、网格或上限') from error

    def _prefab(self, level):
        if type(level) is not int or level not in self.limits:
            raise DomainError('BUILDING_DIY_LEVEL', '宿舍等级没有匹配的布置定义', 409)
        phase = self.rooms['phases'][level - 1]
        ident = phase.get('overridePrefabId') or self.rooms['defaultPrefabId']
        prefab = self.prefabs[ident]
        if prefab['id'] != ident or prefab['size'] != self.rooms['size']:
            raise ValueError('宿舍布置预制体身份或尺寸不符')
        return ident, _size(prefab['floorGridSize']), _size(prefab['backWallGridSize'])

    def default_marker(self):
        return {'schema': 'dorm-default-diy-v1', 'catalog_hash': self.hash}

    def default_solution(self):
        prefab, _, _ = self._prefab(1)
        result = {'wallPaper': '', 'floor': '', 'carpet': [], 'other': []}
        for row in self.defaults[prefab]:
            ident = row['furnitureId']
            target = 'carpet' if self.furnitures[ident]['type'] == 'CARPET' else 'other'
            result[target].append({'id': ident, 'coordinate': {'x': row['xOffset'], 'y': row['yOffset'], 'dir': 0}})
        return result

    def solution(self, value, *, level):
        if type(value) is not dict or set(value) != {'wallPaper', 'floor', 'carpet', 'other'}:
            raise DomainError('BUILDING_DIY_INVALID', '宿舍布置字段不匹配', 409)
        for key in ('wallPaper', 'floor'):
            if value[key] not in (None, ''):
                raise DomainError('BUILDING_DIY_BACKGROUND_UNVERIFIED', '壁纸地板跨房间占用规则尚未核实', 501)
        prefab, floor, wall = self._prefab(level)
        counts = Counter()
        for bucket in ('carpet', 'other'):
            rows = value[bucket]
            if type(rows) is not list or len(rows) > 1024:
                raise DomainError('BUILDING_DIY_INVALID', '宿舍摆放列表非法或超过请求保护上限', 409)
            for row in rows:
                if type(row) is not dict or set(row) != {'id', 'coordinate'}:
                    raise DomainError('BUILDING_DIY_INVALID', '家具摆放字段不匹配', 409)
                ident = row['id']
                if type(ident) is not str or ident not in self.furnitures:
                    raise DomainError('BUILDING_DIY_FURNITURE', '家具不存在于当前匹配目录', 409)
                furniture, point = self.furnitures[ident], row['coordinate']
                if not furniture['enableRoomType'] & 16 or furniture['location'] == 'NONE':
                    raise DomainError('BUILDING_DIY_FURNITURE', '此家具不适用于普通宿舍摆放', 409)
                if (furniture['type'] == 'CARPET') != (bucket == 'carpet'):
                    raise DomainError('BUILDING_DIY_FURNITURE', '家具与地毯列表分类不匹配', 409)
                if (type(point) is not dict or set(point) != {'x', 'y', 'dir'}
                        or any(type(point[k]) is not int for k in point) or point['dir'] not in range(4)
                        or point['x'] < 0 or point['y'] < 0
                        or point['dir'] and not furniture['enableRotate']):
                    raise DomainError('BUILDING_DIY_COORDINATE', '家具坐标或旋转方向非法', 409)
                grid = wall if furniture['location'] in {'WALL', 'POSTER'} else floor
                width = furniture['width']
                height = furniture['height'] if furniture['location'] in {'WALL', 'POSTER'} else furniture['depth']
                if point['dir'] % 2:
                    width, height = height, width
                if point['x'] + width > grid['col'] or point['y'] + height > grid['row']:
                    raise DomainError('BUILDING_DIY_COORDINATE', '家具超出匹配宿舍的布置网格', 409)
                counts[ident] += 1
        if sum(counts.values()) > 1024:
            raise DomainError('BUILDING_DIY_INVALID', '家具总量超过请求保护上限', 409)
        groups = [key for key, group in self.groups.items() if set(group['members']) <= counts.keys()]
        comfort = sum(min(count, self.duplicate_limit) * self.furnitures[key]['comfort'] for key, count in counts.items())
        comfort += sum(self.groups[key]['comfort'] for key in groups)
        return {'schema': SCHEMA, 'data_hash': self.data_hash, 'catalog_hash': self.hash,
            'prefab_id': prefab, 'solution': copy.deepcopy(value), 'items': dict(sorted(counts.items())),
            'comfort_raw': comfort, 'groups': sorted(groups)}


def validate_table(table, *, data_hash='diy-validation-only'):
    if type(table) is not dict or 'dormData' not in table:
        return None
    return DiyCatalog(table, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data_hash=data.manifest['hash'])
