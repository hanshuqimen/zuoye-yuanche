"""Whole fixed single-recipient dorm rules, separate from legacy effect hashes.

This source does not choose recipients or activate saved trajectories. A
versioned consumer must retain target locks and model assignment boundaries.
"""
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'cn-2.7.71-dorm-single-source-v2'
POLICY = {'scope': 'whole-fixed-other-recipient-with-optional-self-recovery',
    'recipient': 'other-stationed-not-full-worker',
    'same_kind_text': 'highest-clause-is-not-proof-of-provider-priority',
    'target_lifetime': 'independent-versioned-consumer-required-no-per-read-reselection',
    'unknown_condition': 'whole-skill-unmatched-no-known-prefix-execution',
    'legacy_fixed_catalog': 'unchanged', 'saved_trajectories_enabled': False,
    'native_verified': False}
_NUMBER = r'\+((?:0|[1-9]\d*)(?:\.\d{1,3})?)'
_TEXT = (r'进驻宿舍时，使该宿舍内除自身以外心情未满的某个干员每小时恢复' + _NUMBER
    + r'（同种效果取最高）(?:；同时自身心情每小时恢复' + _NUMBER + r')?')


def _ratio(value):
    return {'numerator': value.numerator, 'denominator': value.denominator}


@dataclass(frozen=True)
class DormSingleRule:
    other: Fraction
    own: Fraction

    def definition(self):
        return {'other_hourly': _ratio(self.other), 'own_hourly': _ratio(self.own)}


def compile_rule(raw):
    if (type(raw) is not dict or raw.get('roomType') != 'DORMITORY'
            or type(raw.get('description')) is not str or raw.get('targets') != []
            or type(raw.get('efficiency')) not in (int, float) or raw['efficiency'] != 0):
        return None
    match = re.fullmatch(_TEXT, plain(raw['description']) or '')
    if match is None:
        return None
    other, own = Fraction(match[1]), Fraction(match[2]) if match[2] is not None else Fraction(0)
    if not 0 < other <= 10 or not 0 <= own <= 10:
        raise ValueError('单人宿舍恢复的完整固定数值不在明确范围内')
    return DormSingleRule(other, own)


def bad():
    return DomainError('BUILDING_DORM_SINGLE_QUALIFICATION', '单人宿舍技能需要匹配完整角色与养成来源', 409)


@dataclass(frozen=True, init=False)
class DormSingleCatalog:
    data_hash: str
    staff_hash: str
    hash: str
    rules: object
    _definition: str
    _assignments: object
    _limits: object

    def __init__(self, staff):
        rules = {ident: rule for ident, raw in staff.buffs.items() if (rule := compile_rule(raw)) is not None}
        if not rules:
            raise ValueError('没有完整的固定单人宿舍技能来源')
        assignments = {char: tuple(tuple((entry['phase'], entry['level'], entry['buff_id'],
            staff.buffs[entry['buff_id']]['roomType']) for entry in group) for group in row['groups'])
            for char, row in staff.characters.items()}
        limits = {char: tuple(values) for char, values in staff.level_limits.items()}
        definition = {'schema': SCHEMA, 'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'policy': POLICY,
            'rules': {ident: rule.definition() for ident, rule in sorted(rules.items())},
            'sources': {ident: staff.buffs[ident] for ident in rules},
            'qualification_groups': assignments, 'qualification_limits': limits}
        raw = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
        for key, value in {'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'hash': fingerprint(json.loads(raw)),
                'rules': MappingProxyType(rules), '_definition': raw,
                '_assignments': MappingProxyType(assignments), '_limits': MappingProxyType(limits)}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def active(self, char_id, *, phase, level):
        """All selected dorm IDs, including ones this separate source cannot run."""
        limits = self._limits.get(char_id) if type(char_id) is str else None
        if (limits is None or type(phase) is not int or not 0 <= phase < len(limits)
                or type(level) is not int or not 1 <= level <= limits[phase]):
            raise bad()
        result = []
        for group in self._assignments[char_id]:
            eligible = [row for row in group if row[:2] <= (phase, level)]
            if eligible and eligible[-1][3] == 'DORMITORY':
                result.append(eligible[-1][2])
        return tuple(result)


def catalog(data):
    staff = getattr(data, 'building_staff_catalog', None) if data is not None else None
    if staff is None or not any(compile_rule(raw) is not None for raw in staff.buffs.values()):
        return None
    return DormSingleCatalog(staff)
