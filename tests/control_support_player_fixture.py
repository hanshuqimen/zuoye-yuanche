"""Explicit authored collection/AP setup followed by ordinary player URLs."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

from control_support_fixture import AAK, AMIYA, LEE, PAIR, values
from fastapi.testclient import TestClient
from natural_building_fixture import command, start

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as hire
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_meeting_collection as collection
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m


def make_world(tmp_path, *, adopted=True, phase=2):
    runtime = start(tmp_path, values())
    def prepare(ctx):
        ids = {}
        for char in (LEE, PAIR, AAK, AMIYA):
            op, new = ctx.acquire_operator(char)
            assert new
            op.evolve_phase = phase if char in (LEE, PAIR) else 0
            ids[char] = op.id
        ctx.change_item('material', 10000)
        placements = {'central': {'room_id': 'CONTROL', 'level': 3},
            'output_a': {'room_id': 'POWER', 'level': 3}, 'function_a': {'room_id': 'WORKSHOP', 'level': 1},
            'output_b': {'room_id': 'MANUFACTURE', 'level': 1}, 'output_c': {'room_id': 'TRADING', 'level': 1},
            'function_b': {'room_id': 'HIRE', 'level': 1}, 'function_c': {'room_id': 'MEETING', 'level': 1},
            'dorm_a': {'room_id': 'DORMITORY', 'level': 1}}
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Explicit authored old facilities, not natural construction acceptance')
        staffing.assign(ctx, 'function_b', [1])
        staffing.assign(ctx, 'function_c', [2])
        morale.prepare(ctx, {str(op.id): 5000 for op in ctx.rows(m.Operator)},
            {slot: 'WORKING' if slot in {'central', 'output_a', 'function_b', 'function_c'} else
                'REST' if slot == 'dorm_a' else 'STOPPED' for slot in placements},
            reason='Explicit authored AP/qualification setup, no production refill')
        manufacture.adopt(ctx, reason='Authored existing queues')
        trading.adopt(ctx, {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='Authored existing trade')
        hire.adopt(ctx, reason='Authored existing office')
        if adopted:
            collection.adopt(ctx, reason='Authored complete declared collection rates', extras={
                'function_c': {'policy': 'authored-zero-extra-not-a-natural-character-formula',
                    'room_bonus': F(0), 'worker_bonuses': {'2': F(0)}, 'allow_tired': False}})
        return ids, ctx.now
    ids, now = command(runtime, prepare)
    try:
        with TestClient(create_game_app(runtime)) as client:
            yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, ids=ids, now=now)
    finally:
        runtime.database.close()


def post(world, key, people=None):
    ids = [world.ids[char] for char in (LEE, PAIR, AAK, AMIYA)] if people is None else people
    return world.client.post('/building/assignChar', json={'roomSlotId': 'central', 'charInstIdList': ids},
        headers={'secret': world.token, 'seqnum': key})


def clock(world, seconds):
    command(world.runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), 'fixed_at', world.now + seconds))


def inspect(world):
    with world.runtime.database.transaction(write=False) as session:
        point = session.get(m.BuildingMoraleCursor, 1)
        return SimpleNamespace(frame=copy.deepcopy(point.frame), production=copy.deepcopy(point.production))
