"""Authored player-save inputs for ordinary trading; no official tables or client data."""
import copy

from test_building_manufacture_math import inputs as manufacture_inputs
from test_building_staffing import NOW, start
from test_building_staffing import tables as staff_tables
from test_building_trading_math import inputs as trade_inputs

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain.context import Context
from terralocal.server.persistence import models as m


def tables():
    values = staff_tables()
    building, items, _ = manufacture_inputs()
    for recipe in building['manufactFormulas'].values():
        recipe['requireStages'], recipe['costPoint'] = [], 1200
        for cost in recipe['costs']:
            if cost['id'] == 'currency':
                cost['id'] = '4001'
    for ident, row in items.items():
        if ident != 'currency':
            values['item_table']['items'][ident] = {**row, 'name': 'Authored trade save ' + ident}
    for key, value in building.items():
        if key != 'rooms':
            values['building_data'][key] = copy.deepcopy(value)
    target = values['building_data']
    target.update(manpowerDisplayFactor=36000, laborAssistUnlockLevel=3)
    trade, _ = trade_inputs()
    for key in ('tradingData', 'tradingLaborCostUnit', 'tradingReduceTimeUnit', 'tradingStrategyUnlockLevel'):
        target[key] = copy.deepcopy(trade[key])
    target['rooms']['TRADING']['maxCount'] = 2
    for phase in target['rooms']['TRADING']['phases']:
        ident = phase['unlockCondId']
        target['roomUnlockConds'][ident]['number']['2'] = copy.deepcopy(target['roomUnlockConds'][ident]['number']['1'])
    for ident, kind, output in [('made-gold', 'F_GOLD', 'gold'), ('made-shard', 'F_DIAMOND', 'shard')]:
        recipe = copy.deepcopy(target['manufactFormulas']['free'])
        recipe.update(formulaId=ident, formulaType=kind, itemId=output, count=1)
        target['manufactFormulas'][ident] = recipe
        values['item_table']['items'][output] = {'itemId': output, 'itemType': 'MATERIAL', 'name': 'Authored ' + output}
    return values


def command(runtime, action, *, account=1):
    with runtime.database.transaction() as session:
        return action(Context(session, runtime.data, account))


def make_runtime(tmp_path, *, values=None):
    runtime = start(tmp_path, tables() if values is None else values)
    runtime._trading_reference = runtime.data._accepted_snapshot

    def prepare(ctx):
        construction.construct(ctx, 'output_b', 'MANUFACTURE')
        construction.construct(ctx, 'output_b', 'MANUFACTURE', target_level=2)
        construction.construct(ctx, 'output_c', 'TRADING')
        staffing.assign(ctx, 'output_b', [ctx.rows(m.Operator)[0].id])
        staffing.assign(ctx, 'output_c', [ctx.rows(m.Operator)[1].id])
        for ident in ('input', 'gold', 'shard', '4001'):
            ctx.change_item(ident, 1000)
        morale.prepare(ctx, {str(op.id): 5000 for op in ctx.rows(m.Operator)},
            {slot: 'WORKING' for slot in construction.history(ctx)[-1]},
            reason='Explicit authored trade-save preparation; not natural initialization')
        manufacture.adopt(ctx, reason='Authored old v2 source before explicit trading adoption')

    command(runtime, prepare)
    return runtime


def adopt(runtime, *, enabled=True):
    return command(runtime, lambda ctx: trading.adopt(ctx,
        {'output_c': {'strategy': 'O_GOLD', 'enabled': enabled}}, reason='Explicit authored trading adoption'))


def clock(runtime, delta):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = NOW + delta


def read(runtime, *, projected=False):
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        last, root = morale.history(ctx)
        point, frame = cursor.read(ctx, last, root)
        production = point.production
        if projected:
            result = cursor.project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), production)
            frame, production = result.frame, result.production
        base, _, _, _ = construction.history(ctx)
        return {'schema': last.definition['schema'], 'definition': copy.deepcopy(last.definition),
            'production': copy.deepcopy(production), 'frame': morale._pack(frame),
            'observed_at': point.observed_at, 'hash': point.state_hash,
            'versions': len(ctx.rows(m.BuildingMoraleVersion)),
            'balances': {ident: ctx.balance(ident) for ident in ('gold', 'shard', '4001', '4003', 'input', 'output', 'alternate')},
            'labor': (base.labor_value, base.labor_progress, base.last_observed_at),
            'labor_events': [(row.event_type, copy.deepcopy(row.payload)) for row in ctx.rows(m.DomainEvent)
                             if row.event_type in {'BuildingManufactureLaborUsed', 'BuildingTradingLaborUsed'}]}


def station(value, slot='output_c'):
    return value['production']['stations'][slot]
