"""Independent v19 whole meeting and named-companion control support."""
import copy

from terralocal.server.domain.building_control_recovery import POLICY as CONTROL_POLICY
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-control-meeting-companion-consumer-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v19'
POLICY = {'scope': 'whole-highest-meeting-speed-and-named-companion-recovery', 'clock': CONTROL_POLICY,
    'source': 'frozen-complete-statements-and-explicit-unique-companion-identities',
    'companion': 'same-working-control-stationing-condition-including-fatigued-companion',
    'meeting': 'existing-explicit-collection-rates-and-pools-required-not-defaulted',
    'adoption': 'zero-elapsed-preserve-AP-queues-orders-and-all-parent-contexts',
    'legacy': 'independent-no-reinterpretation-of-v18-or-earlier', 'native_verified': False}


def bad():
    return DomainError('BUILDING_CONTROL_SUPPORT_STATE', '中枢会客或指定同伴完整来源与输入边界不匹配', 503)


def enabled(value):
    return type(value) is dict and 'control_support_context' in value


def source(data):
    result = getattr(data, 'building_control_support_catalog', None)
    fixed = getattr(data, 'building_skill_effects_catalog', None)
    rules = getattr(data, 'building_morale_rules', None)
    if (result is None or fixed is None or rules is None or result.staff_hash != fixed.staff.hash
            or result.data_hash != rules.data_hash or result.morale_hash != rules.hash):
        raise DomainError('BUILDING_CONTROL_SUPPORT_SOURCE', '中枢辅助需要完整同版会客、同伴身份及心情来源', 501)
    return result


def context(data):
    result = source(data)
    return {'schema': SCHEMA, 'data_hash': result.data_hash, 'catalog_hash': result.hash,
        'fixed_catalog_hash': data.building_skill_effects_catalog.hash, 'policy': copy.deepcopy(POLICY)}


def bindings(data, value):
    expected = context(data)
    if not same_json_value(value, expected):
        raise bad()
    return expected


def action(data, frame, value, members, command):
    from terralocal.server.domain import building_production_state as production
    from terralocal.server.domain import building_skill_state as skills

    if (enabled(value) or type(command) is not dict or set(command) != {'op', 'reason', 'context'}
            or command['op'] != 'ADOPT' or type(command['reason']) is not str or not command['reason'].strip()
            or '\x00' in command['reason'] or len(command['reason']) > 500):
        raise bad()
    bound = bindings(data, command['context'])
    expected = skills.context(data, members)
    if value is None:
        initial, delta = production.transition(data, frame, None, {'op': 'ADOPT', 'reason': command['reason']})
        if delta:
            raise bad()
        frame, value = initial.frame, initial.production
    if skills.is_state(value):
        _, previous = skills.unpack(data, value)
        if not same_json_value(previous, expected):
            raise bad()
        updated = copy.deepcopy(value)
    else:
        updated = skills.pack(data, value, expected)
    updated['control_support_context'] = bound
    return skills.normalize(data, frame, updated)
