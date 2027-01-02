"""Whole frozen meeting-speed and named-companion control effects.

These sources are separate from the immutable legacy fixed-effect catalog.
Unknown clauses are never consumed by matching an otherwise known prefix.
"""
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

SCHEMA = 'cn-2.7.71-control-meeting-companion-source-v1'
POLICY = {'scope': 'whole-highest-meeting-speed-and-explicit-named-companion-recovery',
    'provider': 'working-control-and-above-matched-fatigue',
    'companion': 'explicit-unique-staff-name-stationed-in-same-working-control',
    'companion_fatigue': 'stationing-condition-not-a-second-provider',
    'meeting': 'highest-across-this-full-fixed-family-additive-with-local-room-effects',
    'recovery': 'all-in-control-or-provider-and-all-matching-companions-as-stated',
    'qualification': 'highest-eligible-in-each-frozen-group',
    'unimplemented_clauses': 'reject-whole-skill', 'native_verified': False}
NUMBER = r'(?:0|[1-9]\d*)(?:\.\d{1,3})?'
SHAPES = (
    ('MEETING', r'进驻控制中枢时，会客室线索搜集速度\+(?P<amount>' + NUMBER + r')%（同种效果取最高）'),
    ('ALL', r'当与(?P<name>[^，]+)进驻控制中枢一起工作时，控制中枢内所有干员心情每小时恢复\+(?P<amount>' + NUMBER + r')'),
    ('PAIR', r'当与(?P<name>[^，]+)一起进驻控制中枢时，自身和(?P=name)心情每小时恢复\+(?P<amount>' + NUMBER + r')'),
)


def bad():
    return DomainError('BUILDING_CONTROL_SUPPORT_INPUT', '中枢会客与指定同伴恢复需要完整同版位置、身份及资格', 409)


@dataclass(frozen=True)
class Rule:
    kind: str
    amount: Fraction
    companion: str | None


def _shape(raw, staff, characters):
    if (raw['roomType'] != 'CONTROL' or raw['targets'] != [] or Fraction(str(raw['efficiency'])) != 0
            or re.search(r'<\$', raw['description'])):
        return None
    for kind, pattern in SHAPES:
        match = re.fullmatch(pattern, plain(raw['description']) or '')
        if match is None:
            continue
        amount = Fraction(match['amount']) / (100 if kind == 'MEETING' else 1)
        if not 0 < amount <= 10:
            raise ValueError('完整中枢辅助规则需要正的有界明确数值')
        companion = None
        if kind != 'MEETING':
            name = match['name']
            found = [ident for ident in staff.characters if characters[ident].get('name') == name]
            if name != name.strip() or len(found) != 1:
                raise ValueError('指定同伴必须绑定唯一可进驻身份，不能按前缀或同名角色猜测')
            companion = found[0]
        return Rule(kind, amount, companion)
    return None


@dataclass(frozen=True)
class SupportQuote:
    meeting_offer: Fraction
    by_worker: object
    by_provider: object
    contributions: tuple


@dataclass(frozen=True, init=False)
class ControlSupportCatalog:
    data_hash: str
    staff_hash: str
    morale_hash: str
    hash: str
    rules: object
    _definition: str
    _assignments: object
    _limits: object
    _morale: object

    def __init__(self, staff, morale, characters):
        if staff.data_hash != morale.data_hash:
            raise ValueError('中枢辅助与心情来源必须是同版')
        rules = {ident: rule for ident, raw in staff.buffs.items()
            if (rule := _shape(raw, staff, characters)) is not None}
        if not rules:
            raise ValueError('没有完整中枢会客或指定同伴来源')
        assignments = {char: tuple(tuple((row['phase'], row['level'], row['buff_id'], staff.buffs[row['buff_id']]['roomType'])
            for row in group) for group in value['groups']) for char, value in staff.characters.items()}
        definition = {'schema': SCHEMA, 'data_hash': staff.data_hash, 'staff_hash': staff.hash,
            'morale_hash': morale.hash, 'policy': POLICY, 'sources': {key: staff.buffs[key] for key in rules},
            'rules': {key: {'kind': rule.kind, 'amount': ratio(rule.amount), 'companion': rule.companion}
                for key, rule in rules.items()}, 'assignments': assignments, 'limits': staff.level_limits}
        raw = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
        for key, value in {'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'morale_hash': morale.hash,
            'hash': fingerprint(json.loads(raw)), 'rules': MappingProxyType(rules), '_definition': raw,
            '_assignments': MappingProxyType(assignments), '_limits': MappingProxyType({
                key: tuple(value) for key, value in staff.level_limits.items()}), '_morale': copy.deepcopy(morale)}.items():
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
            qualified = qualifications[ident]
            if type(qualified) is not dict or set(qualified) != {'phase', 'level'}:
                raise bad()
            selected[ident] = self.active(worker['char_id'], **qualified)
            if worker['slot_id']:
                if worker['char_id'] in seen:
                    raise bad()
                seen.add(worker['char_id'])
        offer, by_worker, by_provider, contributions = Fraction(0), {
            ident: Fraction(0) for ident in frame['workers']}, {}, []
        for ident, worker in frame['workers'].items():
            slot = worker['slot_id']
            room = frame['rooms'].get(slot)
            if (room is None or room['kind'] != 'CONTROL' or room['status'] != 'WORKING'
                    or worker['ap'] <= self._morale.tired_threshold):
                continue
            for buff in selected[ident]:
                rule = self.rules.get(buff)
                if rule is None:
                    continue
                if rule.kind == 'MEETING':
                    offer = max(offer, rule.amount)
                    contributions.append((ident, buff, ()))
                    continue
                peers = tuple(target for target, other in frame['workers'].items()
                    if other['slot_id'] == slot and other['char_id'] == rule.companion and target != ident)
                if not peers:
                    continue
                recipients = tuple(target for target, other in frame['workers'].items()
                    if other['slot_id'] == slot) if rule.kind == 'ALL' else (ident, *peers)
                for target in recipients:
                    by_worker[target] += rule.amount
                by_provider[ident] = by_provider.get(ident, Fraction(0)) + rule.amount
                contributions.append((ident, buff, recipients))
        return SupportQuote(offer, MappingProxyType(by_worker), MappingProxyType(by_provider),
            tuple(sorted(contributions)))


def catalog(data):
    staff = getattr(data, 'building_staff_catalog', None) if data is not None else None
    if staff is None or not any(_shape(raw, staff, data.characters) is not None for raw in staff.buffs.values()):
        return None
    return ControlSupportCatalog(staff, data.building_morale_rules, data.characters)
