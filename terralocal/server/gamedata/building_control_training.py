"""Complete frozen control-room mastery offers and its LGD companion effect."""
import copy
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.building_morale_math import normalise
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_training_skills import NUMBER, ratio
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'cn-2.7.71-control-training-source-v1'
POLICY = {'control_provider': 'working-and-above-matched-fatigue-threshold',
    'training_offer': 'highest-same-kind-applies-only-to-bound-running-mastery',
    'helper': 'not-required-for-control-offer', 'LGD': 'explicit-term-names-only-no-alters-by-affiliation',
    'colleague': 'another-active-worker-in-the-same-control-room',
    'factory_output': 'competes-with-other-same-kind-global-manufacture-modifiers',
    'unknown_effects': 'whole-skill-rejection', 'native_verified': False}
SPECS = (
    ('TRAIN', '进驻控制中枢时，如训练室有干员在进行技能专精，则该干员的专精技能训练速度+#%（同种效果取最高）', set()),
    ('LGD', '当与龙门近卫局干员进驻控制中枢一起工作时，所有制造站生产力+#%（同种效果取最高）', {'cc.g.lgd'}),
)


def _shape(raw):
    if raw['roomType'] != 'CONTROL' or raw['targets'] != [] or Fraction(str(raw['efficiency'])) != 0:
        return None
    for kind, text, refs in SPECS:
        match = re.fullmatch(re.escape(text).replace(r'\#', '('+NUMBER+')'), plain(raw['description']) or '')
        if match is None or set(re.findall(r'<\$([^<>]+)>', raw['description'])) != refs:
            continue
        amount = Fraction(match[1])/100
        if not 0 < amount <= 1:
            raise ValueError('中枢训练或制造增益需要明确正数百分比')
        return kind, amount
    return None


@dataclass(frozen=True)
class Quote:
    training_offer: Fraction
    manufacture_offer: Fraction | None
    training_providers: tuple
    manufacture_providers: tuple


@dataclass(frozen=True, init=False)
class ControlTrainingCatalog:
    data_hash: str
    staff_hash: str
    morale_hash: str
    hash: str
    rules: object
    lgd: frozenset
    _definition: str
    _assignments: object
    _limits: object
    _morale: object

    def __init__(self, staff, morale, terms, characters):
        if staff.data_hash != morale.data_hash:
            raise ValueError('中枢训练与心情需要同版来源')
        rules = {ident: rule for ident, raw in staff.buffs.items() if (rule := _shape(raw)) is not None}
        if not any(kind == 'TRAIN' for kind, _ in rules.values()):
            raise ValueError('缺少完整中枢训练来源')
        term, resolved = None, {}
        if any(kind == 'LGD' for kind, _ in rules.values()):
            term = terms.get('cc.g.lgd')
            if (type(term) is not dict or term.get('termId') != 'cc.g.lgd' or term.get('termName') != '龙门近卫局'
                    or type(term.get('description')) is not str):
                raise ValueError('近卫局同事条件缺少完整术语')
            text = plain(term['description']) or ''
            if not text.startswith('包含以下干员\n'):
                raise ValueError('近卫局必须为明确角色枚举')
            for name in text.removeprefix('包含以下干员\n').split('、'):
                matches = [char for char in staff.characters if characters[char].get('name') == name
                    and characters[char].get('isNotObtainable') is False]
                if not name or name != name.strip() or name in resolved or len(matches) != 1:
                    raise ValueError('近卫局成员缺失、重名或不可进驻')
                resolved[name] = matches[0]
        assignments = {char: tuple(tuple((row['phase'], row['level'], row['buff_id'], staff.buffs[row['buff_id']]['roomType'])
            for row in group) for group in source['groups']) for char, source in staff.characters.items()}
        definition = {'schema': SCHEMA, 'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'morale_hash': morale.hash,
            'policy': POLICY, 'LGD_term': term, 'resolved_LGD': resolved, 'assignments': assignments,
            'limits': staff.level_limits, 'sources': {ident: staff.buffs[ident] for ident in rules},
            'rules': {ident: {'kind': kind, 'amount': ratio(amount)} for ident, (kind, amount) in rules.items()}}
        raw = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
        for key, value in {'data_hash': staff.data_hash, 'staff_hash': staff.hash, 'morale_hash': morale.hash,
                'hash': fingerprint(json.loads(raw)),
                'rules': MappingProxyType(rules), 'lgd': frozenset(resolved.values()), '_definition': raw,
                '_assignments': MappingProxyType(assignments), '_limits': MappingProxyType({key: tuple(value) for key, value in staff.level_limits.items()}),
                '_morale': copy.deepcopy(morale)}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def active(self, char_id, *, phase, level, room='CONTROL'):
        limits = self._limits.get(char_id) if type(char_id) is str else None
        if (limits is None or type(phase) is not int or not 0 <= phase < len(limits)
                or type(level) is not int or not 1 <= level <= limits[phase]):
            raise DomainError('BUILDING_CONTROL_TRAINING_INPUT', '中枢训练需要明确的同版角色资格', 409)
        result = []
        for group in self._assignments[char_id]:
            eligible = [row for row in group if row[:2] <= (phase, level)]
            if eligible and eligible[-1][3] == room:
                result.append(eligible[-1][2])
        return tuple(result)

    def quote(self, frame, qualifications):
        frame = normalise(self._morale, frame)
        if type(qualifications) is not dict or set(qualifications) != set(frame['workers']):
            raise DomainError('BUILDING_CONTROL_TRAINING_INPUT', '中枢训练需要完整位置和资格', 409)
        selected, stationed = {}, []
        for ident, worker in frame['workers'].items():
            qualification = qualifications[ident]
            if type(qualification) is not dict or set(qualification) != {'phase', 'level'}:
                raise DomainError('BUILDING_CONTROL_TRAINING_INPUT', '中枢训练资格字段不匹配', 409)
            selected[ident] = self.active(worker['char_id'], **qualification)
            if worker['slot_id']:
                stationed.append(worker['char_id'])
        if len(stationed) != len(set(stationed)):
            raise DomainError('BUILDING_CONTROL_TRAINING_INPUT', '同一角色不能重复计算中枢同事', 409)
        active = {ident for ident, worker in frame['workers'].items() if worker['ap'] > self._morale.tired_threshold
            and frame['rooms'].get(worker['slot_id'], {}).get('kind') == 'CONTROL'
            and frame['rooms'][worker['slot_id']]['status'] == 'WORKING'}
        training, manufacture = [], []
        for ident in active:
            worker = frame['workers'][ident]
            for buff in selected[ident]:
                rule = self.rules.get(buff)
                if rule is None:
                    continue
                kind, amount = rule
                if kind == 'TRAIN':
                    training.append((ident, buff, amount))
                elif any(other != ident and frame['workers'][other]['slot_id'] == worker['slot_id']
                        and frame['workers'][other]['char_id'] in self.lgd for other in active):
                    manufacture.append((ident, buff, amount))
        return Quote(max((row[2] for row in training), default=Fraction(0)),
            max((row[2] for row in manufacture), default=None), tuple(sorted(training)), tuple(sorted(manufacture)))


def catalog(data):
    staff = getattr(data, 'building_staff_catalog', None) if data is not None else None
    if staff is None or not any((rule := _shape(raw)) is not None and rule[0] == 'TRAIN' for raw in staff.buffs.values()):
        return None
    return ControlTrainingCatalog(staff, data.building_morale_rules, data.constants['termDescriptionDict'], data.characters)
