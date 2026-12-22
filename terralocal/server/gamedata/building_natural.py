"""Version-bound normal-base bootstrap facts and independent initial-state policy."""
import copy

from terralocal.server.gamedata.repository import fingerprint

POLICY = {'schema': 'ordinary-base-initialization-v1', 'unlock': 'ordinary-main-0-11-pass',
    'control': 'automatic-free-level-one', 'labor': 'zero-empty-capacity-then-root-clearing-grant',
    'first_operator_ap': 'matched-maximum-on-first-ownership', 'new_trade': 'only-initial-level-O_GOLD',
    'native_initialization_verified': False}
SOURCES = {'unlock': 'https://prts.wiki/w/%E5%9F%BA%E5%BB%BA',
    'control': 'https://prts.wiki/w/%E6%8E%A7%E5%88%B6%E4%B8%AD%E6%9E%A2',
    'initial_ap': 'https://github.com/loongling/LocalArknights/blob/217e76c1725e293ada213ccd8ccb78ec2fdc8400/src/main/java/com/hypergryph/arknights/game/gacha.java'}


class NaturalCatalog:
    def __init__(self, data, stage_id):
        source = data.construction_catalog
        self.stage_id, self.control_slot_id = stage_id, source.control_slot_id
        self.control = source.room(self.control_slot_id, 'CONTROL', 1)
        self.clearing = source.clean(self.control_slot_id, [])
        if (source.initial_capacity != 0 or self.control['items'] or self.control['labor'] or self.control['duration']
                or self.control['electricity'] or self.control['requirement'] != {'type': 'NONE', 'count': 0, 'level': 0}
                or self.clearing['items'] or self.clearing['labor'] or self.clearing['storey_id']):
            raise ValueError('当前数据没有匹配的免费初始中枢及空基建来源')
        self.labor = self.clearing['capacity_added']
        self.definition = {'schema': 'ordinary-base-initial-catalog-v1', 'data_hash': data.manifest['hash'],
            'policy': copy.deepcopy(POLICY), 'sources': dict(SOURCES), 'stage_id': stage_id,
            'stage': copy.deepcopy(data.stages[stage_id]), 'control': copy.deepcopy(self.control),
            'root_clearing': copy.deepcopy(self.clearing), 'construction_hash': source.hash,
            'staff_hash': data.building_staff_catalog.hash, 'morale_hash': data.building_morale_rules.hash,
            'manufacture_hash': data.building_manufacture_catalog.hash, 'trading_hash': data.building_trading_catalog.hash}
        self.hash = fingerprint(self.definition)


def catalog(data):
    if data is None or any(getattr(data, key, None) is None for key in (
        'construction_catalog', 'building_staff_catalog', 'building_morale_rules',
        'building_manufacture_catalog', 'building_trading_catalog')):
        return None
    if data.construction_catalog.initial_capacity != 0:
        return None  # No initial balance can be inferred from a positive capacity.
    matches = [ident for ident, stage in data.stages.items() if stage.get('code') == '0-11'
               and stage.get('stageType') == 'MAIN' and stage.get('difficulty') == 'NORMAL']
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('普通主线0-11来源不唯一')
    return NaturalCatalog(data, matches[0])
