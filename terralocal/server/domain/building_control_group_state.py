"""Explicit version-bound group recovery; never credit AP at adoption."""
import copy

from terralocal.server.domain.building_control_recovery import POLICY as CONTROL_POLICY
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA='building-control-group-recovery-consumer-v1'
TRAJECTORY_SCHEMA='building-production-morale-v15'
POLICY={'scope':'complete-LGD-Karlan-alter-control-group-AP',
    'clock':CONTROL_POLICY,'population':'stationed-members-even-if-fatigued',
    'provider':'working-and-above-fatigue','multiple':'sum-complete-provider-contributions',
    'base_only':'explicit-combined-empty-queue-adoption-with-zero-inventory-delta',
    'legacy':'explicit-zero-elapsed-no-retroactive-AP-or-work','native_verified':False}


def bad():
    return DomainError('BUILDING_CONTROL_GROUP_STATE','中枢群体恢复来源或输入边界不匹配',503)


def enabled(value):
    return type(value) is dict and 'control_group_context' in value


def source(data):
    result=getattr(data,'building_control_group_catalog',None)
    fixed=getattr(data,'building_skill_effects_catalog',None)
    if (result is None or fixed is None or result.staff_hash!=fixed.staff.hash
            or result.data_hash!=data.building_morale_rules.data_hash or result.morale_hash!=data.building_morale_rules.hash):
        raise DomainError('BUILDING_CONTROL_GROUP_SOURCE','中枢群体恢复需要完整同版心情与资格来源',501)
    return result


def context(data):
    result=source(data)
    return {'schema':SCHEMA,'data_hash':result.data_hash,'catalog_hash':result.hash,
        'fixed_catalog_hash':data.building_skill_effects_catalog.hash,'policy':copy.deepcopy(POLICY)}


def bindings(data,value):
    expected=context(data)
    if not same_json_value(value,expected):
        raise bad()
    return expected


def action(data,frame,value,members,command):
    from terralocal.server.domain import building_production_state as production
    from terralocal.server.domain import building_skill_state as skills

    if (enabled(value) or type(command) is not dict or set(command)!={'op','reason','context'}
            or command['op']!='ADOPT' or type(command['reason']) is not str or not command['reason'].strip()
            or '\x00' in command['reason'] or len(command['reason'])>500):
        raise bad()
    bound=bindings(data,command['context'])
    expected=skills.context(data,members)
    if value is None:
        initial,delta=production.transition(data,frame,None,{'op':'ADOPT','reason':command['reason']})
        if delta:
            raise bad()
        frame,value=initial.frame,initial.production
    if skills.is_state(value):
        _,previous=skills.unpack(data,value)
        if not same_json_value(previous,expected):
            raise bad()
        updated=copy.deepcopy(value)
    else:
        updated=skills.pack(data,value,expected)
    updated['control_group_context']=bound
    return skills.normalize(data,frame,updated)
