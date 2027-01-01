"""Explicit global Worldly consumer input; no balances or retroactive adoption."""
import copy

from terralocal.server.domain import building_worldly_clock as clock
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_worldly_recovery import POLICY as RECOVERY_POLICY
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-worldly-consumer-inputs-v1'
TRAJECTORY_SCHEMA = 'building-production-morale-v12'
POLICY = {'scope': 'version-bound-global-worldly-AP-and-output', 'clock': clock.POLICY,
    'recovery': RECOVERY_POLICY, 'adoption': 'explicit-zero-elapsed-no-AP-or-retroactive-work',
    'training': 'independent-training-consumer-required', 'native_verified': False}


def bad():
    return DomainError('BUILDING_WORLDLY_STATE_INVALID', '烟火共同时间轴来源或输入边界不匹配', 503)


def enabled(value):
    return type(value) is dict and 'worldly_context' in value


def context(data):
    source = getattr(data, 'building_worldly_catalog', None)
    recovery = getattr(data, 'building_worldly_recovery_catalog', None)
    if source is None or recovery is None or recovery.worldly is not source:
        raise DomainError('BUILDING_WORLDLY_SOURCE_REQUIRED', '烟火消费者需要完整同版来源', 501)
    return {'schema': SCHEMA, 'data_hash': source.data_hash, 'catalog_hash': source.hash,
        'recovery_catalog_hash': recovery.hash, 'policy': copy.deepcopy(POLICY)}


def bindings(data, value):
    expected = context(data)
    if not same_json_value(value, expected):
        raise bad()
    return expected


def action(data, frame, value, members, command):
    from terralocal.server.domain import building_skill_state as skills

    if (not skills.is_state(value) or enabled(value) or type(command) is not dict
            or set(command) != {'op', 'reason', 'context'} or command['op'] != 'ADOPT'
            or type(command['reason']) is not str or not command['reason'].strip()
            or '\x00' in command['reason'] or len(command['reason']) > 500):
        raise bad()
    bound = bindings(data, command['context'])
    _, previous = skills.unpack(data, value)
    if not same_json_value(previous, skills.context(data, members)):
        raise bad()
    updated = copy.deepcopy(value)
    updated['worldly_context'] = bound
    return skills.normalize(data, frame, updated)
