"""Atomically bind the source and existing/new ordinary training consumers."""
from terralocal.server.domain import building_control_training_state as state
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production


def _append(ctx, last, point, frame, reason):
    command = {'op': 'ADOPT', 'reason': reason, 'context': state.context(ctx.data)}
    result = state.action(ctx.data, frame, point.production, last.definition['members'], command)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], result.frame, last.definition['members'],
        last.definition['reason'], {'control_training': command}, data=ctx.data, production=result.production)
    return morale._append(ctx, last, 'INPUTS', definition)


def adopt(ctx, *, reason):
    last, point, frame = manufacture._point(ctx, require_joint=False)
    if not production.is_joint(last.definition):
        manufacture.adopt(ctx, reason='Control training binds ordinary queues and base AP before global skills')
        last, point, frame = manufacture._point(ctx)
    _append(ctx, last, point, frame, reason)
    if any(room['kind'] == 'TRAINING' for room in frame['rooms'].values()):
        from terralocal.server.domain import building_training as training
        from terralocal.server.domain import building_training_assist as assist

        room, _, _ = training._room(ctx)
        assist.ensure(ctx, room)
    morale.history(ctx)
    return {}
