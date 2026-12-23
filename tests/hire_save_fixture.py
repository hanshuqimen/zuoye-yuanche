"""Authored v3 base and valid recruit data for office-source adoption tests."""
import copy

from hire_persistence_fixture import tables as office_tables
from natural_building_fixture import command, qualify, start
from test_building_skill_simulation import edit

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading


def tables():
    values = office_tables()
    edit(values)
    table = values['building_data']
    table['powerData'] = {'basicSpeedBuff': 0.05, 'phases': None}
    table['laborRecoverTime'] = 10
    table['buffs'] = {}
    for ident, kind, description, targets in [
        ('office-fixed', 'HIRE', '进驻人力办公室时，人脉资源的联络速度+20%', []),
        ('factory-fixed', 'MANUFACTURE', '进驻制造站时，生产力+20%', ['F_GOLD']),
    ]:
        table['buffs'][ident] = {'buffId': ident, 'buffName': 'Authored ' + ident, 'roomType': kind,
            'buffCategory': 'AUTHORED', 'description': description, 'efficiency': 0, 'targets': targets}
    for char, ident in [('char_synthetic', 'office-fixed'), ('char_other', 'factory-fixed')]:
        table['chars'][char]['buffChar'] = [{'buffData': [{'buffId': ident, 'cond': {'phase': 0, 'level': 1}}]}]
    for char in list(table['chars']):
        if char not in {'char_synthetic', 'char_other'}:
            table['chars'][char]['buffChar'] = []
    for char in values['character_table']:
        if char.startswith('char_office_'):
            row = copy.deepcopy(table['chars']['char_other'])
            row.update(charId=char, buffChar=[])
            table['chars'][char] = row
    return values


def make_runtime(tmp_path, *, adopted=True, staffed=True, office_present=True):
    runtime = start(tmp_path, tables())
    qualify(runtime, stage='main_00-02', stars=3)
    def prepare(ctx):
        ctx.change_item('material', 10000)
        ctx.change_item('7001', 10)
        ctx.change_item('7002', 10)
        placements = {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_a': {'room_id': 'WORKSHOP', 'level': 1},
            'output_b': {'room_id': 'MANUFACTURE', 'level': 1}, 'output_c': {'room_id': 'TRADING', 'level': 1}}
        if office_present:
            placements['function_b'] = {'room_id': 'HIRE', 'level': 1}
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit legacy v3 office QA, not a natural initialization claim')
        if staffed and office_present:
            staffing.assign(ctx, 'function_b', [1])
        staffing.assign(ctx, 'output_b', [2])
        statuses = {
            'central': 'WORKING', 'output_a': 'WORKING', 'function_a': 'STOPPED',
            'output_b': 'STOPPED', 'output_c': 'STOPPED'}
        if office_present:
            statuses['function_b'] = 'WORKING' if staffed else 'STOPPED'
        morale.prepare(ctx, {'1': 1000, '2': 2000}, statuses,
            reason='Explicit AP; new office adoption must not refill it')
        manufacture.adopt(ctx, reason='Existing v2 manufacturing source')
        trading.adopt(ctx, {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='Existing v3 trade source')
        manufacture.plan(ctx, 'output_b', 'made-gold', 10)
        if adopted:
            office.adopt(ctx, reason='Explicit office source starting at zero contacts')
    command(runtime, prepare)
    return runtime
