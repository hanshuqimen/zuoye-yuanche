"""Owned authored global Worldly transactions, not native/retail acceptance."""
import copy
from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, start
from training_assist_player_fixture import SLOT
from training_assist_player_fixture import tables as ordinary_tables
from worldly_clock_fixture import inputs

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_skills as skills
from terralocal.server.domain import building_training as training
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m


def tables():
    result = ordinary_tables()
    authored, terms = inputs()
    building = result['building_data']
    building['rooms']['CONTROL']['phases'][2]['maxStationedNum'] = 5
    building['rooms']['DORMITORY']['phases'][0]['maxStationedNum'] = 5
    for char, source in authored['building_data']['chars'].items():
        if not char.startswith(('world_', 'recovery_')):
            continue
        actual = 'char_' + char
        result['character_table'][actual] = copy.deepcopy(authored['character_table'][char])
        building['chars'][actual] = {**copy.deepcopy(source), 'charId': actual}
        if 'charword_table' in result:
            words = result['charword_table']['voiceLangDict']
            words[actual] = copy.deepcopy(words['char_other'])
            defaults = result['charword_table']['charDefaultTypeDict']
            defaults[actual] = defaults['char_other']
        for group in source['buffChar']:
            for row in group['buffData']:
                building['buffs'][row['buffId']] = copy.deepcopy(authored['building_data']['buffs'][row['buffId']])
    result['gamedata_const']['termDescriptionDict'] = terms
    result['gamedata_const']['normalRecruitLockedString'] = ['通关0-2后解锁']*2+['人力办公室2级后解锁','人力办公室3级后解锁']
    return result


def world(tmp_path, *, values=None):
    runtime = start(tmp_path, tables() if values is None else values)
    ids = {}
    def prepare(ctx):
        for char in ('world_dusk','world_ling','world_chong','world_yu','world_nian','world_nothing'):
            op, _ = ctx.acquire_operator('char_'+char)
            ids[char] = op.id
            if char in {'world_ling','world_chong','world_yu'}:
                op.evolve_phase = 2
        for item in ('material','book'):
            ctx.change_item(item,1000)
        ctx.change_item('4001',100000)
        ctx.operator(1).evolve_phase, ctx.operator(1).skill_level = 2, 7
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central':{'room_id':'CONTROL','level':3}, 'output_a':{'room_id':'POWER','level':3},
            'output_b':{'room_id':'TRADING','level':1}, 'function_b':{'room_id':'HIRE','level':1},
            SLOT:{'room_id':'TRAINING','level':3}, 'dorm_a':{'room_id':'DORMITORY','level':1}},
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit owned Worldly room and qualification QA')
        training._room(ctx)
        balances = {str(op.id):10000 for op in ctx.rows(m.Operator)}
        balances[str(ids['world_dusk'])] = 43219
        balances[str(ids['world_ling'])] = 54000
        balances[str(ids['world_chong'])] = 86400
        balances[str(ids['world_yu'])] = 0
        morale.prepare(ctx,balances,{'central':'WORKING','output_a':'WORKING','output_b':'STOPPED',
            'function_b':'STOPPED',SLOT:'TRAINEE','dorm_a':'REST'},reason='Explicit AP, no adoption refill')
        manufacture.adopt(ctx,reason='Explicit authored ordinary source')
        skills.adopt(ctx,reason='Existing ordinary skilled source; new consumer is not enabled')
    command(runtime,prepare)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime,client=client,token=runtime._test_token,ids=ids)
    runtime.database.close()
