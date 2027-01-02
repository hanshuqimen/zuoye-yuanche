"""Whole LDA recovery with a frozen, explicitly non-official historical erratum."""
import copy
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.building_morale_math import normalise
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_training_skills import ratio
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'cn-2.7.71-control-lda-recovery-source-v1'
SKILL = 'control_mp_cost&faction2[000]'
TERM = 'cc.g.lda'
POLICY = {'scope': 'whole-LDA-control-recovery-both-recipient-classes',
    'basis': {'kind': 'pre-client-public-erratum-compatibility-policy-not-recovered-official-code',
        'revision': 424875, 'timestamp': '2026-09-06T05:11:18Z',
        'url': 'https://prts.wiki/index.php?title=Template:BaseSkill/info&oldid=424875'},
    'displayed_all_rate_is_not_execution_rate': True,
    'population': 'all-same-control-stationed-LDA-members-including-fatigued-and-provider',
    'provider': 'working-control-and-strictly-above-matched-fatigue',
    'all_recipients_hourly_per_member': ratio(Fraction(1, 20)),
    'LDA_extra_hourly_per_member': ratio(Fraction(1, 5)),
    'multiple_providers': 'sum-complete-offers-no-highest-clause',
    'identity': 'exact-four-name-enumeration-not-battle-affiliation',
    'legacy': 'independent-source-no-change-to-v15-or-fixed-catalog', 'native_verified': False}


def bad():
    return DomainError('BUILDING_CONTROL_LDA_INPUT', '鲤氏中枢恢复需要完整同版房间、角色和资格', 409)


def _shape(raw):
    text = ('进驻控制中枢时，控制中枢内每个鲤氏侦探事务所干员可使该派系干员额外恢复心情，'
        '同时每人可使控制中枢内所有干员的心情每小时恢复+0.2')
    return (raw['roomType'] == 'CONTROL' and raw['targets'] == [] and Fraction(str(raw['efficiency'])) == 0
        and plain(raw['description']) == text and re.findall(r'<\$([^<>]+)>', raw['description']) == [TERM])


@dataclass(frozen=True)
class LDAQuote:
    by_worker: object
    by_provider: object
    counts: object
    contributions: tuple


@dataclass(frozen=True, init=False)
class ControlLDACatalog:
    data_hash: str
    staff_hash: str
    morale_hash: str
    hash: str
    rules: object
    members: frozenset
    _definition: str
    _assignments: object
    _limits: object
    _morale: object

    def __init__(self, staff, morale, terms, characters):
        if staff.data_hash != morale.data_hash or SKILL not in staff.buffs or not _shape(staff.buffs[SKILL]):
            raise ValueError('鲤氏恢复需要同版完整双项技能，不能截取文案数值')
        term = terms.get(TERM)
        if (type(term) is not dict or term.get('termId') != TERM or term.get('termName') != '鲤氏侦探事务所'
                or type(term.get('description')) is not str or not term['description'].startswith('包含以下干员\n')):
            raise ValueError('鲤氏恢复缺少完整显式成员术语')
        selected = {}
        for name in term['description'].removeprefix('包含以下干员\n').split('、'):
            found = [char for char in staff.characters if characters[char].get('name') == name]
            if not name or name != name.strip() or name in selected or len(found) != 1:
                raise ValueError('鲤氏成员缺失、重名或不能进驻')
            selected[name] = found[0]
        if len(selected) != 4:
            raise ValueError('当前冻结鲤氏恢复仅有明确四人成员来源')
        assignments = {char: tuple(tuple((row['phase'], row['level'], row['buff_id'], staff.buffs[row['buff_id']]['roomType'])
            for row in group) for group in value['groups']) for char, value in staff.characters.items()}
        definition = {'schema': SCHEMA, 'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'morale_hash': morale.hash,
            'policy': POLICY, 'sources': {SKILL: staff.buffs[SKILL]}, 'term': copy.deepcopy(term),
            'members': sorted(selected.values()), 'rules': {SKILL: {'all': ratio(Fraction(1, 20)), 'extra': ratio(Fraction(1, 5))}},
            'assignments': assignments, 'limits': staff.level_limits}
        raw = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
        for key, value in {'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'morale_hash': morale.hash,
            'hash': fingerprint(json.loads(raw)), 'rules': MappingProxyType({SKILL: (Fraction(1, 20), Fraction(1, 5))}),
            'members': frozenset(selected.values()), '_definition': raw, '_assignments': MappingProxyType(assignments),
            '_limits': MappingProxyType({key: tuple(value) for key, value in staff.level_limits.items()}),
            '_morale': copy.deepcopy(morale)}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def active(self, char_id, *, phase, level, room='CONTROL'):
        limits = self._limits.get(char_id) if type(char_id) is str else None
        if (limits is None or type(phase) is not int or not 0 <= phase < len(limits)
                or type(level) is not int or not 1 <= level <= limits[phase]):
            raise bad()
        result = []
        for group in self._assignments[char_id]:
            eligible = [row for row in group if row[:2] <= (phase, level)]
            if eligible and eligible[-1][3] == room:
                result.append(eligible[-1][2])
        return tuple(result)

    def quote(self, frame, qualifications):
        frame = normalise(self._morale, frame)
        if type(qualifications) is not dict or set(qualifications) != set(frame['workers']):
            raise bad()
        selected, seen = {}, set()
        for ident, worker in frame['workers'].items():
            value = qualifications[ident]
            if type(value) is not dict or set(value) != {'phase', 'level'}:
                raise bad()
            selected[ident] = self.active(worker['char_id'], **value)
            if worker['slot_id']:
                if worker['char_id'] in seen:
                    raise bad()
                seen.add(worker['char_id'])
        counts = {slot: sum(worker['slot_id'] == slot and worker['char_id'] in self.members
            for worker in frame['workers'].values()) for slot, room in frame['rooms'].items() if room['kind'] == 'CONTROL'}
        by_worker = {ident: Fraction(0) for ident in frame['workers']}
        by_provider, contributions = {}, []
        for ident, worker in frame['workers'].items():
            slot = worker['slot_id']
            room = frame['rooms'].get(slot)
            if (room is None or room['kind'] != 'CONTROL' or room['status'] != 'WORKING'
                    or worker['ap'] <= self._morale.tired_threshold):
                continue
            for buff in selected[ident]:
                if buff not in self.rules:
                    continue
                all_amount, extra = (value * counts[slot] for value in self.rules[buff])
                for target, recipient in frame['workers'].items():
                    if recipient['slot_id'] == slot:
                        by_worker[target] += all_amount + (extra if recipient['char_id'] in self.members else 0)
                by_provider[ident] = by_provider.get(ident, Fraction(0)) + all_amount + (
                    extra if worker['char_id'] in self.members else 0)
                contributions.append((ident, buff, slot, counts[slot], all_amount, extra))
        return LDAQuote(MappingProxyType(by_worker), MappingProxyType(by_provider), MappingProxyType(counts),
            tuple(sorted(contributions)))


def catalog(data):
    staff = getattr(data, 'building_staff_catalog', None) if data is not None else None
    if staff is None or SKILL not in staff.buffs:
        return None
    return ControlLDACatalog(staff, data.building_morale_rules, data.constants['termDescriptionDict'], data.characters)
