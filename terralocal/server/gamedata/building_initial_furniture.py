"""Matched starter furniture; this is not a new-player base initializer."""
import copy
from collections import Counter

from terralocal.server.gamedata.repository import fingerprint


def _int(value):
    if type(value) is not int or not 0 <= value <= 1_000_000:
        raise ValueError("初始家具坐标或数量非法")
    return value


class InitialFurnitureCatalog:
    def __init__(self, table, *, data_hash):
        try:
            table = copy.deepcopy(table)
            room = table['rooms']['DORMITORY']
            if room['id'] != 'DORMITORY' or room['category'] != 'CUSTOM':
                raise ValueError("初始宿舍类型不匹配")
            phase = room['phases'][0]
            prefab = phase.get('overridePrefabId') or room['defaultPrefabId']
            if type(prefab) is not str or not prefab or len(prefab) > 128:
                raise ValueError("初始宿舍预制体标识非法")
            if (table['prefabs'][prefab]['id'] != prefab
                    or table['prefabs'][prefab]['size'] != room['size']):
                raise ValueError("初始宿舍预制体引用不匹配")
            custom = table['customData']
            placements = custom['defaultFurnitures'][prefab]
            if type(placements) is not list or not 1 <= len(placements) <= 256:
                raise ValueError("初始宿舍配套为空或数量越界")
            seen, counts = set(), Counter()
            for row in placements:
                if type(row) is not dict or set(row) != {'defaultPrefabId', 'furnitureId', 'xOffset', 'yOffset'}:
                    raise ValueError("初始家具布置字段不匹配")
                ident = row['furnitureId']
                if type(ident) is not str or not ident or len(ident) > 128 or row['defaultPrefabId'] != prefab:
                    raise ValueError("初始家具身份或预制体不匹配")
                furniture = custom['furnitures'][ident]
                if (furniture['id'] != ident or type(furniture['name']) is not str
                        or type(furniture['rarity']) is not int or not 0 <= furniture['rarity'] <= 10):
                    raise ValueError("初始家具目录引用非法")
                position = (ident, _int(row['xOffset']), _int(row['yOffset']))
                if position in seen:
                    raise ValueError("初始家具布置重复")
                seen.add(position)
                counts[ident] += 1
            if type(data_hash) is not str or not data_hash:
                raise ValueError("初始家具缺少匹配数据身份")
            self.definition = {'schema': 'dorm-starter-furniture-v1', 'data_hash': data_hash,
                'room_id': 'DORMITORY', 'prefab_id': prefab,
                'items': [{'id': ident, 'type': 'FURN', 'count': count} for ident, count in sorted(counts.items())],
                'placements': placements}
            # Canonical domain definition only; no file bytes or file SHA.
            self.hash = fingerprint(self.definition)
        except (KeyError, TypeError, IndexError, AttributeError) as error:
            raise ValueError("初始宿舍家具缺少匹配的预制体、布置或物品引用") from error

    def quote(self):
        return copy.deepcopy(self.definition)


def validate_table(table, *, data_hash='initial-furniture-validation-only'):
    custom = table.get('customData', {}) if type(table) is dict else {}
    if type(custom) is not dict:
        raise ValueError("家具目录应为对象")
    if 'defaultFurnitures' not in custom:
        return None
    return InitialFurnitureCatalog(table, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data_hash=data.manifest['hash'])
