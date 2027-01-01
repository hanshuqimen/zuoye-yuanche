"""Normal control assignment adopts group AP through a replayable boundary."""
from terralocal.server.domain import building_control_group_state as state
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production


def _append(ctx,last,point,frame,reason):
    command={'op':'ADOPT','reason':reason,'context':state.context(ctx.data)}
    result=state.action(ctx.data,frame,point.production,last.definition['members'],command)
    last=morale._freeze_observation(ctx,last,point,frame)
    definition=morale._definition(last.definition['bindings'],result.frame,last.definition['members'],
        last.definition['reason'],{'control_groups':command},data=ctx.data,production=result.production)
    return morale._append(ctx,last,'INPUTS',definition)


def adopt(ctx,*,reason):
    last,point,frame=manufacture._point(ctx,require_joint=False)
    if not production.is_joint(last.definition):
        manufacture.adopt(ctx,reason='Control group recovery binds existing queues and AP before new skills')
        last,point,frame=manufacture._point(ctx)
    _append(ctx,last,point,frame,reason)
    morale.history(ctx)
    return {}


def needed(data,members):
    result=getattr(data,'building_control_group_catalog',None)
    return result is not None and any(buff in result.rules for char,phase,level,room in members
        for buff in result.active(char,phase=phase,level=level,room=room))


def bind_current(ctx,last,point,frame):
    if state.enabled(point.production):
        return None
    current=[]
    for ident,worker in frame['workers'].items():
        room=frame['rooms'].get(worker['slot_id'])
        if room is not None:
            op=ctx.operator(int(ident))
            current.append((op.char_id,op.evolve_phase,op.level,room['kind']))
    if not needed(ctx.data,current):
        return None
    return _append(ctx,last,point,frame,'Current qualification unlocks complete control group recovery')
