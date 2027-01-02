"""Atomic whole Gnosis consumer, with explicit group and neutral trade inputs."""
import copy

from terralocal.server.domain import building_control_group_state as groups
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA='building-control-trade-team-consumer-v1'
TRAJECTORY_SCHEMA='building-production-morale-v16'
POLICY={'scope':'complete-control-Karlan-trade-penalty-and-capacity',
    'group_dependency':'same-complete-version-bound-control-group-consumer',
    'legacy_trade':'explicit-uninitialized-disabled-stations-no-stock-or-choice-rolls',
    'adoption':'zero-elapsed-preserve-AP-stock-pending-and-choice-identity',
    'future':'only-requote-after-committed-input-boundary','native_verified':False}


def bad():
    return DomainError('BUILDING_CONTROL_TRADE_STATE','中枢贸易来源、群体依赖或输入边界不匹配',503)


def enabled(value):
    return type(value) is dict and 'control_trade_context' in value


def source(data):
    result=getattr(data,'building_control_trade_catalog',None)
    fixed=getattr(data,'building_skill_effects_catalog',None)
    parent=groups.source(data)
    trading=getattr(data,'building_trading_catalog',None)
    if (result is None or fixed is None or trading is None or result.staff_hash!=fixed.staff.hash
            or result.data_hash!=data.building_morale_rules.data_hash or result.morale_hash!=data.building_morale_rules.hash
            or result.grouping.hash!=parent.hash or trading.data_hash!=result.data_hash):
        raise DomainError('BUILDING_CONTROL_TRADE_SOURCE','中枢贸易需要完整同版身份、心情及队列来源',501)
    return result


def context(data):
    result=source(data)
    return {'schema':SCHEMA,'data_hash':result.data_hash,'catalog_hash':result.hash,
        'fixed_catalog_hash':data.building_skill_effects_catalog.hash,'group_context':groups.context(data),
        'trading_catalog_hash':data.building_trading_catalog.hash,'policy':copy.deepcopy(POLICY)}


def bindings(data,value,group_context):
    expected=context(data)
    if not same_json_value(value,expected) or not same_json_value(group_context,expected['group_context']):
        raise bad()
    return expected


def action(data,frame,value,members,command):
    from terralocal.server.domain import building_production_state as production
    from terralocal.server.domain import building_skill_state as skills
    from terralocal.server.domain import building_trading_state as trading

    if (enabled(value) or type(command) is not dict or set(command)!={'op','reason','context'}
            or command['op']!='ADOPT' or type(command['reason']) is not str or not command['reason'].strip()
            or '\x00' in command['reason'] or len(command['reason'])>500):
        raise bad()
    expected=context(data)
    if not same_json_value(command['context'],expected):
        raise bad()
    bound=skills.context(data,members)
    if value is None:
        initial,delta=production.transition(data,frame,None,{'op':'ADOPT','reason':command['reason']})
        if delta:
            raise bad()
        frame,value=initial.frame,initial.production
    if skills.is_state(value):
        base,previous=skills.unpack(data,value)
        if not same_json_value(previous,bound):
            raise bad()
    else:
        base=value
    if base['schema']!=trading.SCHEMA:
        slots=trading.slots(frame)
        base=trading.pack(data,base,{slot:None for slot in slots},{slot:False for slot in slots})
    group_context=skills._control_groups(value) or expected['group_context']
    wrapped=skills.pack(data,base,bound,power_context=skills._power(value),hire_context=skills._hire(value),
        meeting_context=skills._meeting(value),workshop_context=skills._workshop(value),training_context=skills._training(value),
        worldly_context=skills._worldly(value),control_training_context=skills._control_training(value),
        control_group_context=group_context,control_trade_context=expected,dorm_single_context=skills._dorm(value),control_lda_context=skills._control_lda(value), control_support_context=skills._control_support(value))
    return skills.normalize(data,frame,wrapped)
