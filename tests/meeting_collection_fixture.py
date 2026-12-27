"""Explicit authored meeting/AP/rate sources, not official natural production."""
from fractions import Fraction

from meeting_fixture import tables
from natural_building_fixture import command, qualify, start

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_meeting_collection as collection
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading


def extras():
    return {'function_c': {'policy': 'explicit-authored-extra-and-eligibility-not-official-default',
        'room_bonus': Fraction(0), 'worker_bonuses': {'2': Fraction(0)}, 'allow_tired': False}}


def make_runtime(tmp_path, *, adopted=True, meeting_ap=2000):
    runtime = start(tmp_path, tables())
    qualify(runtime, stage='main_00-02', stars=3)
    def prepare(ctx):
        ctx.change_item('material', 10000)
        placements = {'central': {'room_id': 'CONTROL', 'level': 3},
            'output_a': {'room_id': 'POWER', 'level': 3}, 'function_a': {'room_id': 'WORKSHOP', 'level': 1},
            'output_b': {'room_id': 'MANUFACTURE', 'level': 1}, 'output_c': {'room_id': 'TRADING', 'level': 1},
            'function_b': {'room_id': 'HIRE', 'level': 1}, 'function_c': {'room_id': 'MEETING', 'level': 1}}
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit legacy room QA for meeting adoption, not a natural construction claim')
        staffing.assign(ctx, 'function_b', [1])
        staffing.assign(ctx, 'function_c', [2])
        morale.prepare(ctx, {'1': 1000, '2': meeting_ap},
            {slot: 'WORKING' if slot in {'central', 'output_a', 'function_b', 'function_c'} else 'STOPPED'
                for slot in placements}, reason='Explicit authored meeting AP, no automatic refill')
        manufacture.adopt(ctx, reason='Existing authored manufacture source')
        trading.adopt(ctx, {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='Existing authored trade source')
        manufacture.plan(ctx, 'output_b', 'made-gold', 10)
        office.adopt(ctx, reason='Existing explicit office source')
        if adopted:
            collection.adopt(ctx, reason='Explicit authored meeting rate source', extras=extras())
    command(runtime, prepare)
    return runtime
