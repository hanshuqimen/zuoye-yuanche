"""Explicit shared-wallet v5 QA; accepted authored data never hashes files."""
from skill_persistence_fixture import clock, command, make_runtime
from skill_persistence_fixture import tables as skill_tables

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.gamedata.building_power import PowerRules


def tables():
    values = skill_tables()
    building = values['building_data']
    building['powerData'] = {'basicSpeedBuff': 0.05, 'phases': None}
    building['laborRecoverTime'] = 10
    building['buffs']['authored-power'] = {'buffId': 'authored-power', 'buffName': 'Authored charging',
        'roomType': 'POWER', 'buffCategory': 'OUTPUT', 'description': '进驻发电站时，无人机充能速度+20%',
        'efficiency': 0, 'targets': []}
    building['chars']['char_staff_third']['buffChar'].append({'buffData': [
        {'buffId': 'authored-power', 'cond': {'phase': 0, 'level': 1}}]})
    PowerRules(building, data_hash='authored-before-runtime')
    return values


def create(tmp_path, *, enabled=True, cleared_slots=None, labor_value=50):
    runtime = make_runtime(tmp_path, tables(), cleared_slots=cleared_slots, labor_value=labor_value)
    if enabled:
        command(runtime, lambda ctx: power.adopt(ctx, reason='Explicit shared wallet charging QA'))
        def assign(ctx):
            staffing.assign(ctx, 'output_a', [3])
            morale.refresh(ctx)  # Same post-mutation input refresh used by Runtime.
        command(runtime, assign)
    return runtime


__all__ = ['clock', 'command', 'create', 'tables']
