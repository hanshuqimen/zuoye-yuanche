"""Authored ordinary-base entry data; no official client or table fixtures."""
import copy

from test_building_clearing import tables as clearing_tables
from test_building_construction import accepted_authored_snapshot
from test_building_staffing import NOW
from trading_persistence_fixture import tables as trade_tables

from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime

STAGE = 'main_00-11'


def tables():
    values = trade_tables()
    building = values['building_data']
    building['initMaxLabor'] = 0
    building['rooms']['CONTROL']['phases'][0]['buildCost'] = {'items': [], 'labor': 0, 'time': 0}
    building['layouts']['v0']['slots'][building['controlSlotId']]['costLabor'] = 0
    positions = clearing_tables()['building_data']['layouts']['v0']['slots']
    for ident, row in building['layouts']['v0']['slots'].items():
        row['offset'] = copy.deepcopy(positions[ident]['offset'])
    for kind in ('CORRIDOR', 'ELEVATOR'):
        for phase in building['rooms'][kind]['phases']:
            phase['buildCost'] = {'items': [], 'labor': 0, 'time': 0}
    for storey in building['layouts']['v0']['storeys'].values():
        storey['unlockControlLevel'] = 1  # Explicit small authored map, not the official storey progression.
    building['manufactFormulas']['made-gold']['requireRooms'] = [
        {'roomId': 'MANUFACTURE', 'roomLevel': 1, 'roomCount': 1}]
    values['gamedata_const']['initCharIdList'] = ['char_synthetic', 'char_other']
    stages = values['stage_table']['stages']
    raw = copy.deepcopy(next(iter(stages.values())))
    raw.update(stageId=STAGE, code='0-11', stageType='MAIN', difficulty='NORMAL', unlockCondition=[])
    stages[STAGE] = raw
    stages[STAGE + '#f#'] = {**copy.deepcopy(raw), 'stageId': STAGE + '#f#', 'difficulty': 'FOUR_STAR'}
    return values


def start(tmp_path, values=None):
    settings, accepted = accepted_authored_snapshot(tmp_path, tables() if values is None else values)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    runtime._natural_reference = accepted
    with runtime.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = 'fixed', NOW
        accounts.create_account(session, runtime.data, 'Doctor')
        runtime._test_token = accounts.login(session, settings, name='Doctor')['secret']
    return runtime


def command(runtime, action, account=1):
    with runtime.database.transaction() as session:
        return action(Context(session, runtime.data, account))


def qualify(runtime, *, stars=1, clears=1, stage=STAGE):
    def action(ctx):
        row = ctx.session.get(m.StageProgress, (ctx.account_id, stage))
        if row is None:
            row = m.StageProgress(account_id=ctx.account_id, stage_id=stage)
            ctx.session.add(row)
        row.stars, row.clear_count, row.unlocked = stars, clears, True
    command(runtime, action)
