"""Authored complete recovery competitors and global clock fixtures."""
import copy
from types import SimpleNamespace

from worldly_fixture import source, values

from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog
from terralocal.server.gamedata.building_trading import TradingCatalog
from terralocal.server.gamedata.building_worldly_recovery import RecoveryCatalog


def inputs():
    tables, terms = values()
    building, chars = tables['building_data'], tables['character_table']
    for phase in building['rooms']['DORMITORY']['phases']:
        phase['maxStationedNum'] = 5
    building['buffs']['chong-recovery']['buffName'] = '孤光共照'
    for actor, name in [('banner', '旗手'), ('lonely', '公事人'), ('king', '魔王'), ('helper', '协助者')]:
        char = 'recovery_' + actor
        chars[char] = {**copy.deepcopy(chars['char_other']), 'name': name}
        building['chars'][char] = {'charId': char, 'maxManpower': 86400, 'buffChar': []}

    def add(ident, name, kind, description, char):
        building['buffs'][ident] = {'buffId': ident, 'buffName': name, 'roomType': kind,
            'description': description, 'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED'}
        building['chars'][char]['buffChar'].append({'buffData': [{'buffId': ident, 'cond': {'phase': 0, 'level': 1}}]})

    add('banner', '巴别塔之帜', 'CONTROL', '进驻控制中枢时，<$cc.c.room2>其他设施</>内处于工作状态的干员心情每小时恢复+0.1，当魔王进驻中枢时额外+0.1（与控制中枢加成有<$cc.c.sui2_1>特殊比较规则</>）', 'recovery_banner')
    add('lonely', '公事公办', 'CONTROL', '进驻控制中枢时，<$cc.c.room1>部分设施</>内处于工作状态的干员心情每小时恢复+0.1；同时控制中枢内<$cc.c.skill>部分技能</>可以为<$cc.c.room2>其他设施</>内处于工作状态的干员额外提供心情恢复', 'recovery_lonely')
    add('yu-dorm', '调众口', 'DORMITORY', '进驻宿舍时，基建内（不包含副手及活动室使用者）每名<$cc.g.sui>岁</>干员为该宿舍内所有干员心情每小时恢复速度+0.06（最多生效4名，且同种效果取最高）', 'world_yu')
    add('named-recovery', 'Named full recovery', 'CONTROL', '进驻控制中枢时，控制中枢内所有干员的心情每小时恢复+0.05', 'recovery_helper')
    terms['cc.c.room1'] = {'termId': 'cc.c.room1', 'termName': '部分设施', 'description': '包含以下设施\n发电站、人力办公室、会客室'}
    terms['cc.c.skill'] = {'termId': 'cc.c.skill', 'termName': '部分技能', 'description': '包含以下技能\nNamed full recovery'}
    return tables, terms


def data(raw=None):
    subject = source(inputs() if raw is None else raw)
    raw = subject.values
    staff = subject.staff
    recovery = RecoveryCatalog(staff, subject.catalog, subject.terms, raw['character_table'])
    return SimpleNamespace(building_worldly_catalog=subject.catalog, building_worldly_recovery_catalog=recovery,
        building_staff_catalog=staff, building_morale_rules=subject.morale, building_hire_rules=subject.hire,
        building_skill_effects_catalog=SkillEffectCatalog(staff),
        building_manufacture_catalog=ManufactureCatalog(raw['building_data'], raw['item_table']['items'], raw['stage_table']['stages'], data_hash=staff.data_hash),
        building_trading_catalog=TradingCatalog(raw['building_data'], raw['item_table']['items'], data_hash=staff.data_hash),
        subject=subject)


def frame(specs):
    rooms = {'cc': {'kind': 'CONTROL', 'level': 3, 'status': 'WORKING', 'comfort': 0},
        'power': {'kind': 'POWER', 'level': 1, 'status': 'WORKING', 'comfort': 0},
        'dorm': {'kind': 'DORMITORY', 'level': 1, 'status': 'REST', 'comfort': 0},
        'trade': {'kind': 'TRADING', 'level': 1, 'status': 'STOPPED', 'comfort': 0}}
    workers, qualified, counts = {}, {}, {}
    for index, (char, slot, AP) in enumerate(specs, 1):
        position = counts.get(slot, 0) if slot else -1
        counts[slot] = position + 1
        workers[str(index)] = {'char_id': char, 'slot_id': slot, 'index': position, 'ap': AP}
        qualified[str(index)] = {'phase': 2 if char == 'world_yu' else 0, 'level': 1}
    return {'rooms': rooms, 'workers': workers}, qualified
