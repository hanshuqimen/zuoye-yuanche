"""Authored office and recruitment definitions with an accepted local snapshot."""
import copy

from natural_building_fixture import command, qualify, start
from natural_building_fixture import tables as base_tables

from terralocal.server.domain import building_construction as construction


def tables():
    values = base_tables()
    building = values['building_data']
    building['humanResourceLimit'] = 91
    building['hireData'] = {'basicSpeedBuff': 0.1, 'phases': [
        {'economizeRate': 0.0, 'refreshTimes': limit, 'resSpeed': speed}
        for speed, limit in [(7, 2), (11, 3), (13, 4)]]}
    for room in building['rooms'].values():
        for phase in room['phases']:
            phase['buildCost']['time'] = 0
    constants = values['gamedata_const']
    constants['normalRecruitLockedString'] = ['通关0-2后解锁'] * 2 + ['人力办公室2级后解锁', '人力办公室3级后解锁']
    constants['initRecruitTagList'] = [1, 2, 3, 4, 5]
    prototype = values['character_table']['char_synthetic']
    for rarity in range(6):
        ident = 'char_office_' + str(rarity)
        values['character_table'][ident] = {**copy.deepcopy(prototype), 'name': 'Office recruit ' + str(rarity),
            'rarity': 'TIER_' + str(rarity + 1), 'profession': 'WARRIOR', 'position': 'MELEE', 'tagList': ['Output']}
        values['charword_table']['voiceLangDict'][ident] = {'dict': {'JP': {'voiceLangType': 'JP'}}}
        values['charword_table']['charDefaultTypeDict'][ident] = 'JP'
    values['gacha_table'] = {
        'gachaTags': [{'tagId': tag, 'tagName': label} for tag, label in {
            1: 'Guard', 2: 'Sniper', 3: 'Defender', 4: 'Medic', 5: 'Supporter',
            9: 'Melee', 11: 'Top', 14: 'Senior', 19: 'Output'}.items()],
        'recruitPool': {'recruitConstants': {'maxRecruitTime': 540, 'tagPriceList': {str(i): i * 10 for i in range(4)}},
            'recruitTimeTable': [{'timeLength': 10, 'recruitPrice': 5}, {'timeLength': 540, 'recruitPrice': 30}]},
        'recruitRarityTable': {'10': {'rarityStart': 2, 'rarityEnd': 3}, '540': {'rarityStart': 2, 'rarityEnd': 4}},
        'specialTagRarityTable': {'11': [5], '14': [4]},
        'recruitDetail': '\n-----\n'.join('★' * (i + 1) + '\\nOffice recruit ' + str(i) for i in range(6)),
    }
    for item, kind in [('7001', 'TKT_RECRUIT'), ('7002', 'TKT_INST_FIN'), ('4004', 'HGG_SHD'), ('4005', 'LGG_SHD')]:
        values['item_table']['items'][item] = {'itemId': item, 'name': item, 'itemType': kind}
    raw = copy.deepcopy(values['stage_table']['stages']['main_00-11'])
    raw.update(stageId='main_00-02', code='0-2')
    values['stage_table']['stages']['main_00-02'] = raw
    return values


def make_runtime(tmp_path, *, level=1, story=True, delay=0, values=None):
    values = tables() if values is None else values
    values['building_data']['rooms']['HIRE']['phases'][1]['buildCost']['time'] = delay
    runtime = start(tmp_path, values)
    if story:
        qualify(runtime, stage='main_00-02', stars=3)

    def prepare(ctx):
        ctx.change_item('material', 10000)
        ctx.change_item('7001', 10)
        ctx.change_item('7002', 10)
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_a': {'room_id': 'WORKSHOP', 'level': 1}, 'function_b': {'room_id': 'HIRE', 'level': level}},
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit office unlock QA baseline; no natural story or contact-balance claim')
    command(runtime, prepare)
    return runtime
