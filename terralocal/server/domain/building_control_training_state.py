"""Explicit control training/aura consumer; no retroactive work or AP credit."""
import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-control-training-consumer-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v14'
POLICY = {'scope': 'complete-control-training-and-LGD-companion-global-output',
    'adoption': 'explicit-zero-elapsed-no-retroactive-work-or-AP',
    'training': 'bound-running-work-independent-of-assistant',
    'same_kind': 'highest-not-stacked', 'legacy_jobs': 'explicit-training-adoption-preserves-paid-work',
    'native_verified': False}


def bad():
    return DomainError('BUILDING_CONTROL_TRAINING_STATE', '中枢训练来源或输入边界不匹配', 503)


def enabled(value):
    return type(value) is dict and 'control_training_context' in value


def active(ctx):
    from terralocal.server.persistence import models as m

    point = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
    return point is not None and enabled(point.production)


def source(data):
    result = getattr(data, 'building_control_training_catalog', None)
    fixed = getattr(data, 'building_skill_effects_catalog', None)
    if (result is None or fixed is None or result.staff_hash != fixed.staff.hash
            or result.data_hash != data.building_morale_rules.data_hash
            or result.morale_hash != data.building_morale_rules.hash):
        raise DomainError('BUILDING_CONTROL_TRAINING_SOURCE', '中枢训练需要完整同版技能来源', 501)
    return result


def context(data):
    catalog = source(data)
    return {'schema': SCHEMA, 'data_hash': catalog.data_hash, 'catalog_hash': catalog.hash,
        'fixed_catalog_hash': data.building_skill_effects_catalog.hash, 'policy': copy.deepcopy(POLICY)}


def bindings(data, value):
    expected = context(data)
    if not same_json_value(expected, value):
        raise bad()
    return expected


def action(data, frame, value, members, command):
    from terralocal.server.domain import building_skill_state as skills

    if (enabled(value) or type(command) is not dict or set(command) != {'op', 'reason', 'context'}
            or command['op'] != 'ADOPT' or type(command['reason']) is not str
            or not command['reason'].strip() or '\x00' in command['reason'] or len(command['reason']) > 500):
        raise bad()
    bound = bindings(data, command['context'])
    base, binding = skills.unpack(data, value) if skills.is_state(value) else (value, skills.context(data, members))
    if not same_json_value(binding, skills.context(data, members)):
        raise bad()
    wrapped = skills.pack(data, base, binding, power_context=skills._power(value), hire_context=skills._hire(value),
        meeting_context=skills._meeting(value), workshop_context=skills._workshop(value), training_context=skills._training(value),
        worldly_context=skills._worldly(value), control_training_context=bound, control_group_context=skills._control_groups(value), control_trade_context=skills._control_trade(value),
        dorm_single_context=skills._dorm(value),control_lda_context=skills._control_lda(value), control_support_context=skills._control_support(value))
    return skills.normalize(data, frame, wrapped)
