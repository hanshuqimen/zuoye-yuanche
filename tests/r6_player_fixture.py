"""Explicit authored R6 roster/AP setup followed by ordinary player assignment routes."""

import copy
from types import SimpleNamespace

from building_r6_fixture import CHARACTERS, PEOPLE
from building_r6_fixture import tables as r6_tables
from fastapi.testclient import TestClient
from natural_building_fixture import command, qualify, start
from test_friend_relations import post

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m

DEFAULT_CONTROL = ('tachanka', 'zima', 'istina', 'gummy', 'leto')


def tables(*, positive_control=False):
    values = r6_tables()
    if positive_control:
        building = values['building_data']
        building['manpowerDisplayFactor'] *= 20
        building['controlData']['basicCostBuff'] = -1
        building['tiredApThreshold'] = 100
        for row in building['chars'].values():
            row['maxManpower'] *= 20
        for row in building['workshopFormulas'].values():
            row['apCost'] *= 20
    return values


def current_ap(person, key='frost'):
    return command(person.runtime, manufacture._point)[2]['workers'][str(person.ids[key])]['ap']


def assign(person, room, keys, *, key):
    return post(person, '/building/assignChar', {'roomSlotId': room,
        'charInstIdList': [person.ids[name] if type(name) is str else name for name in keys]}, key)


def make_room(tmp_path, *, values=None, control=DEFAULT_CONTROL, staffed=True, adopted=True, r6_adopted=False,
        frost_phase=2, ap=24, positive_control=False):
    values = tables(positive_control=positive_control) if values is None else copy.deepcopy(values)
    unit = values['building_data']['manpowerDisplayFactor']
    runtime = start(tmp_path, values)
    try:
        qualify(runtime, stage='main_00-02', stars=3)
        qualify(runtime, stage='main_00-11', stars=2)
        ids = {}

        def prepare(ctx):
            for char in CHARACTERS.values():
                ctx.acquire_operator(char)
            operators = {row.char_id: row for row in ctx.rows(m.Operator)}
            for key, char in CHARACTERS.items():
                op = operators[char]
                ids[key] = op.id
                op.evolve_phase = frost_phase if key == 'frost' else 2 if PEOPLE[key][1] == 'rainbow' else 0
                op.level = 1
            ctx.session.flush()
            ctx.change_item('material', 10000)
            ctx.change_item('7001', 10)
            ctx.change_item('7002', 10)
            placements = {'central': {'room_id': 'CONTROL', 'level': 3},
                'output_a': {'room_id': 'POWER', 'level': 3}, 'function_a': {'room_id': 'WORKSHOP', 'level': 3},
                'function_b': {'room_id': 'HIRE', 'level': 1}, 'output_b': {'room_id': 'MANUFACTURE', 'level': 1},
                'output_c': {'room_id': 'TRADING', 'level': 1}}
            construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
                labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
                reason='Explicit authored R6 rooms; not natural initialization')
            staffing.assign(ctx, 'function_b', [1])
            staffing.assign(ctx, 'output_b', [2])
            morale.prepare(ctx, {str(op.id): ap * unit for op in operators.values()},
                {slot: 'INSTANT' if row['room_id'] == 'WORKSHOP' else 'STOPPED' if row['room_id'] in {'MANUFACTURE', 'TRADING'}
                    else 'WORKING' for slot, row in placements.items()}, reason='Explicit authored R6 balances and qualifications')
            manufacture.adopt(ctx, reason='Existing manufacturing source')
            trading.adopt(ctx, {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='Existing trading source')
            manufacture.plan(ctx, 'output_b', 'made-gold', 10)
            office.adopt(ctx, reason='Existing power and office sources')
            if adopted:
                adoption.adopt(ctx, reason='Explicit old workshop consumer')
            for ident in ('material', 'book', 'token', 'crafted'):
                ctx.change_item(ident, 100 - ctx.balance(ident))
            ctx.change_item('4001', 10000 - ctx.balance('4001'))
            if r6_adopted:
                if not source.enabled(manufacture._point(ctx)[1].production):
                    adoption.adopt(ctx, reason='Explicit authored base capability')
                adoption.adopt(ctx, reason='Explicit authored R6 capability', r6=True)

        command(runtime, prepare)
        with TestClient(create_game_app(runtime)) as client:
            person = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token, id=1, ids=ids, unit=unit)
            if control:
                result = assign(person, 'central', control, key='r6-fixture-control')
                assert result.status_code == 200, (result.status_code, result.json().get('error', {}).get('code'))
            if staffed:
                result = assign(person, 'function_a', ['frost'], key='r6-fixture-workshop')
                assert result.status_code == 200, (result.status_code, result.json().get('error', {}).get('code'))
            yield person
    finally:
        runtime.database.close()
