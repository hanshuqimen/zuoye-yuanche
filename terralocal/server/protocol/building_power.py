"""Matched power DTO fields projected from the same v5 charging clock.

The worker-plus-skill wire convention follows the independent public server
reference; original-client presentation remains an explicit acceptance gap.
"""
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_skill_state as skills

WIRE_POLICY = {'power_labor_speed': 'room-working-worker-plus-fixed-skill',
               'global_buff_speed': 'sum-of-room-bonuses', 'process_point': 'base-seconds-equivalent',
               'native_consumption_verified': False}


def snapshot(ctx):
    point = power.current(ctx)
    if point is None:
        return None
    details = skills.details(ctx.data, point.frame, point.production, 0)
    rules, morale = ctx.data.building_power_rules, ctx.data.building_morale_rules
    rooms = {}
    for slot, room in point.frame['rooms'].items():
        if room['kind'] != 'POWER':
            continue
        bonus = 0
        if room['status'] == 'WORKING':
            active = sum(worker['slot_id'] == slot and worker['ap'] > morale.tired_threshold
                         for worker in point.frame['workers'].values())
            bonus = active * rules.worker_speed + details.effects.rooms[slot].drone_speed
        rooms[slot] = {'buff': {'laborSpeed': float(bonus)}, 'presetQueue': []}
    return {'rooms': rooms, 'labor': {'buffSpeed': float(details.labor.speed - 1),
        'processPoint': float(point.battery.progress), 'value': point.battery.value,
        'lastUpdateTime': point.at, 'maxValue': point.battery.capacity}}
