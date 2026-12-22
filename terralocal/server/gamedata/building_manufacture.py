"""Version-bound manufacturing recipes and units, without guessed skill effects."""
import copy
import math
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-manufacture-inputs-v1'
RECIPE_KEYS = {'buffType', 'costPoint', 'costs', 'count', 'formulaId', 'formulaType',
               'itemId', 'requireRooms', 'requireStages', 'weight'}


def _int(value, low=0, high=2_147_483_647):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('制造定义需要范围内的明确整数')
    return value


def _text(value):
    if type(value) is not str or not value or len(value) > 256:
        raise ValueError('制造定义缺少明确标识')
    return value


def _number(value, low=Fraction(0)):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('制造速度需要有限数值')
    result = Fraction(str(value))
    if result < low or result > 2_147_483_647:
        raise ValueError('制造速度超出匹配范围')
    return result


@dataclass(frozen=True)
class Material:
    item_id: str
    item_type: str
    count: int


@dataclass(frozen=True)
class Recipe:
    formula_id: str
    buff_type: str
    formula_type: str
    output: Material
    cost_point: int
    weight: int
    costs: tuple[Material, ...]
    room_requirements: tuple[tuple[str, int, int], ...]
    stage_requirements: tuple[str, ...]


class ManufactureCatalog:
    def __init__(self, table, items, stages, *, data_hash):
        try:
            self.data_hash = _text(data_hash)
            phases = table['manufactData']['phases']
            room_phases = table['rooms']['MANUFACTURE']['phases']
            if type(phases) is not list or not phases or len(phases) != len(room_phases):
                raise ValueError('制造设施阶段与房间等级不一致')
            self.capacities = tuple(_int(p['outputCapacity'], 1) for p in phases)
            self.speeds = tuple(_number(p['speed'], Fraction(1, 10**9)) for p in phases)
            self.staff_limits = tuple(_int(p['maxStationedNum'], 1, 128) for p in room_phases)
            self.worker_speed = _number(table['manufactData']['basicSpeedBuff'])
            self.input_capacity = _int(table['manufactInputCapacity'], 1, 10_000)
            self.labor_cost_unit = _int(table['manufactLaborCostUnit'], 1)
            self.labor_reduce_time = _int(table['manufactReduceTimeUnit'], 1)
            # Old authored/accepted catalogs remain usable without guessing a new gate.
            # The full accepted data identity already binds this optional table field.
            self.labor_assist_unlock_level = (_int(table['laborAssistUnlockLevel'], 1)
                if 'laborAssistUnlockLevel' in table else None)
            self.recipes = {}
            definitions = table['manufactFormulas']
            if type(definitions) is not dict or not definitions:
                raise ValueError('制造目录缺少明确配方')
            for ident, raw in definitions.items():
                if type(raw) is not dict or set(raw) != RECIPE_KEYS or _text(ident) != raw['formulaId']:
                    raise ValueError('制造配方字段或键标识不一致')
                output = self._material(raw['itemId'], None, raw['count'], items)
                if type(raw['costs']) is not list or type(raw['requireRooms']) is not list:
                    raise ValueError('制造原料或房间要求不是明确列表')
                costs = []
                for row in raw['costs']:
                    if type(row) is not dict or set(row) != {'id', 'type', 'count'}:
                        raise ValueError('制造原料格式不匹配')
                    costs.append(self._material(row['id'], row['type'], row['count'], items))
                if len({row.item_id for row in costs}) != len(costs):
                    raise ValueError('制造配方包含重复原料')
                rooms = []
                for row in raw['requireRooms']:
                    if type(row) is not dict or set(row) != {'roomId', 'roomLevel', 'roomCount'}:
                        raise ValueError('制造房间解锁条件格式不匹配')
                    kind = _text(row['roomId'])
                    if kind not in table['rooms']:
                        raise ValueError('制造条件引用未知房间')
                    level = _int(row['roomLevel'], 1, len(table['rooms'][kind]['phases']))
                    count = _int(row['roomCount'], 1)
                    maximum = table['rooms'][kind]['maxCount']
                    if type(maximum) is not int or (maximum != -1 and count > maximum):
                        raise ValueError('制造条件房间数量超过定义上限')
                    rooms.append((kind, level, count))
                if len({r[0] for r in rooms}) != len(rooms):
                    raise ValueError('制造条件包含重复房间类型')
                stage_ids = raw['requireStages']
                if (type(stage_ids) is not list or any(type(s) is not str or s not in stages for s in stage_ids)
                        or len(set(stage_ids)) != len(stage_ids)):
                    raise ValueError('制造条件引用未知或重复关卡')
                recipe = Recipe(ident, _text(raw['buffType']), _text(raw['formulaType']), output,
                    _int(raw['costPoint'], 1), _int(raw['weight'], 1), tuple(costs), tuple(rooms), tuple(stage_ids))
                self.recipes[ident] = recipe
            self.rooms = {kind: len(row['phases']) for kind, row in table['rooms'].items()}
            self.hash = fingerprint({'schema': SCHEMA, 'data_hash': self.data_hash,
                'manufactData': copy.deepcopy(table['manufactData']), 'staff_limits': self.staff_limits,
                'formulas': copy.deepcopy(definitions), 'input_capacity': self.input_capacity,
                'labor_cost_unit': self.labor_cost_unit, 'labor_reduce_time': self.labor_reduce_time,
                'items': {ident: items[ident]['itemType'] for r in self.recipes.values()
                          for ident in [r.output.item_id, *[c.item_id for c in r.costs]]},
                'rooms': self.rooms})
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError('制造目录缺少匹配的配方、物品、房间、关卡或计量参数') from error

    @staticmethod
    def _material(ident, kind, count, items):
        ident = _text(ident)
        row = items[ident]
        if row['itemId'] != ident or type(row['itemType']) is not str or not row['itemType']:
            raise ValueError('制造物品定义标识不匹配')
        if kind is not None and _text(kind) != row['itemType']:
            raise ValueError('制造原料类型与物品表不一致')
        return Material(ident, row['itemType'], _int(count, 1))

    def recipe(self, ident):
        if type(ident) is not str or ident not in self.recipes:
            raise DomainError('BUILDING_MANUFACTURE_FORMULA', '当前版本没有匹配的制造配方', 404)
        return self.recipes[ident]

    def phase(self, level):
        if type(level) is not int or not 1 <= level <= len(self.capacities):
            raise DomainError('BUILDING_MANUFACTURE_LEVEL', '制造站等级不在匹配定义中', 409)
        return self.capacities[level - 1], self.speeds[level - 1], self.staff_limits[level - 1]

    def unlocked(self, ident, room_history, completed_stages):
        """Use ordered room versions, tracking simultaneous counts at every historical checkpoint."""
        recipe = self.recipe(ident)
        if type(room_history) is not list or type(completed_stages) not in (set, frozenset):
            raise ValueError('配方解锁需要有序房间历史和明确已通关集合')
        if any(type(s) is not str for s in completed_stages):
            raise ValueError('已通关集合包含非法标识')
        latest, room_unlocked = {}, not recipe.room_requirements
        for row in room_history:
            if type(row) is not dict or set(row) != {'slot_id', 'room_id', 'level'}:
                raise ValueError('配方解锁房间历史格式不匹配')
            slot, kind = _text(row['slot_id']), _text(row['room_id'])
            if kind not in self.rooms:
                raise ValueError('配方解锁历史引用未知房间')
            level = _int(row['level'], 1, self.rooms[kind])
            latest[slot] = (kind, level)
            if all(sum(k == target and n >= minimum for k, n in latest.values()) >= count
                   for target, minimum, count in recipe.room_requirements):
                room_unlocked = True
        return room_unlocked and set(recipe.stage_requirements) <= completed_stages


def validate_table(table, items, stages, *, data_hash='manufacture-validation-only'):
    if type(table) is not dict or 'manufactFormulas' not in table:
        return None
    return ManufactureCatalog(table, items, stages, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data.items, data.stages, data_hash=data.manifest['hash'])
