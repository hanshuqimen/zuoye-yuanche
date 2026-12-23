"""Office fields from one durable v6 pool, never from empty-room defaults.

EMPTY/HIRING wire ordinals and inactive buff presentation are compatibility
policies pending native acceptance; counts, work and AP have real sources.
"""
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_hire_state as state
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError


def snapshot(ctx):
    point = office.current(ctx)
    if point is None:
        return None
    rooms = state.unpack(ctx.data, point.production['hire_context'])
    if any(row['pool'] is None for row in rooms.values()):
        raise DomainError('BUILDING_HIRE_NOT_INITIALIZED', '办公室联络来源尚未初始化', 503)
    details = skills.details(ctx.data, point.frame, point.production, 0)
    working = {slot for slot in rooms if point.frame['rooms'][slot]['status'] == 'WORKING'}
    # Fixed skills have bounded state changes. A full pure forecast finds the
    # first contact across fatigue/control changes without changing any pool.
    future = skills.details(ctx.data, point.frame, point.production, 253_402_300_799) if working else None
    result = {}
    for slot, row in rooms.items():
        pool, deadline = row['pool'], future.contact_deadlines.get(slot) if future is not None else None
        rate = details.hire_rates[slot]
        base = state.source(ctx.data).phase(row['level'])[0]
        finish = point.at + (deadline.numerator + deadline.denominator - 1) // deadline.denominator if deadline is not None else -1
        result[slot] = {'buff': {'speed': float(rate / base - 1) if slot in working else 0.0},
            'recruitSlotId': 0, 'state': 1 if slot in working else 0, 'processPoint': float(pool.progress),
            'speed': float(rate), 'lastUpdateTime': point.at, 'refreshCount': pool.count,
            'completeWorkTime': finish, 'presetQueue': []}
    return result
