"""Matched trading phases/items and explicitly sourced ordinary-order rules.

The client table has phase limits, not the ordinary order prices/distribution.
Those facts are an independent, versioned base policy; special orders and skill
effects are deliberately outside this catalog until their sources are bound.
"""
import copy
import math
from dataclasses import asdict, dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'base-trading-catalog-v1'
RULE_SOURCE = 'https://prts.wiki/w/%E8%B4%B8%E6%98%93%E7%AB%99'
POLICY = {'schema': 'ordinary-trading-prts-v1', 'scope': 'ordinary-orders-without-skills',
          'selection': 'caller-supplied-uniform-integer-0-through-99',
          'native_consumption_verified': False}
WEIGHTS = {1: (100, 0, 0), 2: (60, 40, 0), 3: (30, 50, 20)}
STRATEGIES = {'O_GOLD', 'O_DIAMOND'}


def _int(value, low=0, high=2_147_483_647):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('贸易定义需要范围内的明确整数')
    return value


def _text(value):
    if type(value) is not str or not value or len(value) > 256:
        raise ValueError('贸易定义缺少明确标识')
    return value


def _number(value, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('贸易速度需要有限数值')
    result = Fraction(str(value))
    if result < 0 or positive and not result or result > 2_147_483_647:
        raise ValueError('贸易速度不在匹配范围')
    return result


@dataclass(frozen=True)
class Bundle:
    item_id: str
    item_type: str
    count: int


@dataclass(frozen=True)
class OrderRule:
    rule_id: str
    strategy: str
    rarity: int
    work: int
    delivery: Bundle
    gain: Bundle


class TradingCatalog:
    def __init__(self, table, items, *, data_hash):
        try:
            self.data_hash = _text(data_hash)
            phases, rooms = table['tradingData']['phases'], table['rooms']['TRADING']['phases']
            if type(phases) is not list or not phases or len(phases) != len(rooms):
                raise ValueError('贸易设施阶段与房间等级不一致')
            self.limits = tuple(_int(row['orderLimit'], 1, 10_000) for row in phases)
            self.rarities = tuple(_int(row['orderRarity'], 1, 3) for row in phases)
            self.speeds = tuple(_number(row['orderSpeed'], positive=True) for row in phases)
            self.staff_limits = tuple(_int(row['maxStationedNum'], 1, 128) for row in rooms)
            self.worker_speed = _number(table['tradingData']['basicSpeedBuff'])
            self.strategy_unlock_level = _int(table['tradingStrategyUnlockLevel'], 1, len(phases))
            self.labor_cost_unit = _int(table['tradingLaborCostUnit'], 1)
            self.labor_reduce_time = _int(table['tradingReduceTimeUnit'], 1)
            roles = {}
            for role, formula_type in (('gold', 'F_GOLD'), ('shard', 'F_DIAMOND')):
                identifiers = set()
                for ident, raw in table['manufactFormulas'].items():
                    if raw.get('formulaType') == formula_type:
                        if raw['formulaId'] != ident:
                            raise ValueError('贸易供给配方标识不匹配')
                        _int(raw['count'], 1)
                        identifiers.add(_text(raw['itemId']))
                if len(identifiers) != 1:
                    raise ValueError('贸易供给需要唯一匹配的赤金/源石碎片物品')
                roles[role] = self._item(items, identifiers.pop(), 'MATERIAL')
            for role, kind in (('money', 'GOLD'), ('orundum', 'DIAMOND_SHD')):
                matches = [ident for ident, raw in items.items() if raw.get('itemType') == kind]
                if len(matches) != 1:
                    raise ValueError('贸易报酬需要唯一匹配的龙门币/合成玉物品')
                roles[role] = self._item(items, matches[0], kind)
            if len({ident for ident, _ in roles.values()}) != 4:
                raise ValueError('贸易供给与报酬物品身份不能重叠')
            self.roles = roles
            self.rules = {}
            for count, work, rarity in ((2, 8640, 1), (3, 12600, 2), (4, 16560, 3)):
                ident = 'GOLD_' + str(count)
                self.rules[ident] = OrderRule(ident, 'O_GOLD', rarity, work,
                    Bundle(*roles['gold'], count), Bundle(*roles['money'], count * 500))
            self.rules['DIAMOND_2'] = OrderRule('DIAMOND_2', 'O_DIAMOND', 1, 7200,
                Bundle(*roles['shard'], 2), Bundle(*roles['orundum'], 20))
            self.hash = fingerprint({'schema': SCHEMA, 'data_hash': self.data_hash, 'policy': POLICY,
                'source': RULE_SOURCE, 'tradingData': copy.deepcopy(table['tradingData']),
                'staff_limits': self.staff_limits, 'unlock': self.strategy_unlock_level,
                'labor_cost_unit': self.labor_cost_unit, 'labor_reduce_time': self.labor_reduce_time,
                'roles': roles, 'rules': {key: asdict(rule) for key, rule in self.rules.items()}, 'weights': WEIGHTS})
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError('贸易目录缺少匹配的阶段、物品、配方或计量参数') from error

    @staticmethod
    def _item(items, ident, kind):
        row = items[ident]
        if row['itemId'] != ident or row['itemType'] != kind:
            raise ValueError('贸易物品键、身份或类型不匹配')
        return _text(ident), kind

    def phase(self, level):
        if type(level) is not int or not 1 <= level <= len(self.limits):
            raise DomainError('BUILDING_TRADING_LEVEL', '贸易站等级不在当前匹配范围', 409)
        n = level - 1
        return self.limits[n], self.rarities[n], self.speeds[n], self.staff_limits[n]

    def strategy(self, strategy, level):
        self.phase(level)
        if type(strategy) is not str or strategy not in STRATEGIES:
            raise DomainError('BUILDING_TRADING_STRATEGY', '当前没有匹配的贸易策略', 409)
        if strategy == 'O_DIAMOND' and level < self.strategy_unlock_level:
            raise DomainError('BUILDING_TRADING_STRATEGY_LOCKED', '当前贸易站尚未解锁源石订单', 409)

    def rule(self, ident):
        if type(ident) is not str or ident not in self.rules:
            raise DomainError('BUILDING_TRADING_ORDER_SOURCE', '贸易订单没有匹配的普通规则来源', 409)
        return self.rules[ident]

    def choose(self, strategy, level, draw):
        self.strategy(strategy, level)
        if type(draw) is not int or not 0 <= draw < 100:
            raise DomainError('BUILDING_TRADING_DRAW', '贸易选择需要明确的0到99整数来源', 409)
        if strategy == 'O_DIAMOND':
            return self.rules['DIAMOND_2']
        threshold = 0
        for number, weight in zip((2, 3, 4), WEIGHTS[self.rarities[level - 1]], strict=True):
            threshold += weight
            if draw < threshold:
                return self.rules['GOLD_' + str(number)]
        raise DomainError('BUILDING_TRADING_DRAW', '贸易选择没有取得有效区间', 503)


def validate_table(table, items, *, data_hash='trading-validation-only'):
    if type(table) is not dict or 'tradingData' not in table:
        return None
    formulas = table.get('manufactFormulas')
    # Minimal authored inputs for unrelated systems do not establish this capability.
    if type(formulas) is not dict or not any(type(raw) is dict and raw.get('formulaType') in {'F_GOLD', 'F_DIAMOND'}
                                           for raw in formulas.values()):
        return None
    return TradingCatalog(table, items, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data.items, data_hash=data.manifest['hash'])
