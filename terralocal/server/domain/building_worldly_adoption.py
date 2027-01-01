"""Player global AP adoption is an atomic replayable INPUTS boundary."""
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_worldly_state as worldly


def _append(ctx, last, point, frame, reason):
    command = {'op': 'ADOPT', 'reason': reason, 'context': worldly.context(ctx.data)}
    projected = worldly.action(ctx.data, frame, point.production, last.definition['members'], command)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], projected.frame, last.definition['members'],
        last.definition['reason'], {'worldly': command}, data=ctx.data, production=projected.production)
    return morale._append(ctx, last, 'INPUTS', definition)


def adopt(ctx, *, reason):
    last, point, frame = manufacture._point(ctx)
    _append(ctx, last, point, frame, reason)
    morale.history(ctx)
    return {}


def needed(data, members):
    source = getattr(data, 'building_worldly_catalog', None)
    recovery = getattr(data, 'building_worldly_recovery_catalog', None)
    if source is None or recovery is None:
        return False
    return any(buff in source.rules or buff in recovery.rules for char, phase, level, room in members
        for buff in source.active(char, phase, level, room=room))


def bind_current(ctx, last, point, frame):
    if worldly.enabled(point.production):
        return None
    current = []
    for ident, worker in frame['workers'].items():
        room = frame['rooms'].get(worker['slot_id'])
        if room is not None:
            op = ctx.operator(int(ident))
            current.append((op.char_id, op.evolve_phase, op.level, room['kind']))
    if not needed(ctx.data, current):
        return None
    return _append(ctx, last, point, frame, 'Current member gains a complete Worldly effect')
