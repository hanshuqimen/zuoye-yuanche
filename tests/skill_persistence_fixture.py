"""Explicit legacy v3 QA base for versioned fixed-skill adoption."""
from natural_building_fixture import command, start
from test_building_skill_simulation import source

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.persistence import models as m


def tables():
    value = source([[('MANUFACTURE', '进驻制造站时，生产力+20%，仓库容量上限+2，心情每小时消耗-0.25', ['F_GOLD'])],
        [('TRADING', '进驻贸易站时，订单获取效率+20%，且订单上限+1', [])],
        [('CONTROL', '进驻控制中枢时，所有制造站生产力+2%（同种效果取最高）', [])]])
    return value.raw_tables


def make_runtime(tmp_path, values=None, *, cleared_slots=None, labor_value=50):
    runtime = start(tmp_path, tables() if values is None else values)
    def prepare(ctx):
        ctx.acquire_operator('char_staff_third')
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids) if cleared_slots is None else cleared_slots, {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'output_b': {'room_id': 'MANUFACTURE', 'level': 1}, 'output_c': {'room_id': 'TRADING', 'level': 1}},
            labor_value=labor_value, reason='Explicit legacy base for fixed-skill transaction QA')
        for slot, ident in [('output_b', 1), ('output_c', 2), ('central', 3)]:
            staffing.assign(ctx, slot, [ident])
        morale.prepare(ctx, {'1': 10000, '2': 20000, '3': 1000},
            {'central': 'WORKING', 'output_a': 'WORKING', 'output_b': 'STOPPED', 'output_c': 'STOPPED'},
            reason='Explicit legacy AP; adoption must never refill it')
        manufacture.adopt(ctx, reason='Existing legacy manufacturing source')
        trading.adopt(ctx, {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='Existing legacy trade source')
        manufacture.plan(ctx, 'output_b', 'made-gold', 10)
    command(runtime, prepare)
    return runtime


def clock(runtime, seconds):
    from test_building_staffing import NOW

    command(runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), 'fixed_at', NOW + seconds))
