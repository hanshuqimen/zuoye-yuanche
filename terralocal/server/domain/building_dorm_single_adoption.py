"""Bind future dorm locks atomically before ordinary placement or qualification."""
from terralocal.server.domain import building_dorm_single_state as state
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale


def _append(ctx, last, point, frame, reason):
    command = {'op': 'ADOPT', 'reason': reason, 'catalog_hash': state.clock.source(ctx.data)[0].hash}
    result = state.action(ctx.data, frame, point.production, last.definition['members'], command)
    last = morale._freeze_observation(ctx, last, point, frame)
    value = morale._definition(last.definition['bindings'], result.frame, last.definition['members'],
        last.definition['reason'], {'dorm_single': command}, data=ctx.data, production=result.production)
    return morale._append(ctx, last, 'INPUTS', value)


def adopt(ctx, *, reason):
    last, point, frame = manufacture._point(ctx, require_joint=False)
    _append(ctx, last, point, frame, reason)
    morale.history(ctx)
    return {}


def needed(data, members):
    source = getattr(data, 'building_dorm_single_catalog', None)
    return source is not None and any(buff in source.rules for char, phase, level, room in members
        if room == 'DORMITORY' for buff in source.active(char, phase=phase, level=level))


def bind_current(ctx, last, point, frame):
    if state.enabled(point.production):
        return None
    current = []
    for ident, worker in frame['workers'].items():
        room = frame['rooms'].get(worker['slot_id'])
        if room is not None and room['kind'] == 'DORMITORY':
            op = ctx.operator(int(ident))
            current.append((op.char_id, op.evolve_phase, op.level, room['kind']))
    if not needed(ctx.data, current):
        return None
    return _append(ctx, last, point, frame, 'Current qualification binds future complete single/own dorm recovery')
