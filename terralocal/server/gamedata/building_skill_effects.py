"""Versioned fixed RIIC effects; unsupported statements never become zero bonuses.

The clear staff table binds identities and qualification groups. These original
rules implement documented fixed modifiers, not recovered protected methods.
"""
import re
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-fixed-skill-effects-v1'
SOURCES = {
    'manufacture': 'https://prts.wiki/w/%E5%88%B6%E9%80%A0%E7%AB%99',
    'trading': 'https://prts.wiki/w/%E8%B4%B8%E6%98%93%E7%AB%99',
    'dormitory': 'https://prts.wiki/w/%E5%AE%BF%E8%88%8D',
    'eligibility': 'https://prts.wiki/w/%E5%9F%BA%E5%BB%BA',
}
POLICY = {'scope': 'fixed-stationing-modifiers', 'unknown': 'explicitly-unsupported-whole-skill',
    'efficiency': 'not-an-execution-parameter', 'ordinary_modifiers': 'additive',
    'same_kind_dorm_all': 'highest', 'control_global_output': 'highest-per-output-kind',
    'default_saved_trajectories_enabled': False, 'training_trainee': 'no-instructor-skill',
    'native_consumption_verified': False}
PREFIX = {'MANUFACTURE': '进驻制造站时，', 'TRADING': '进驻贸易站时，', 'POWER': '进驻发电站时，',
    'DORMITORY': '进驻宿舍时，', 'CONTROL': '进驻控制中枢时，', 'HIRE': '进驻人力办公室时，',
    'MEETING': '进驻会客室时，'}
NUMBER = r'([+-](?:0|[1-9]\d*)(?:\.\d{1,3})?)'
FORMULA_LABELS = {'贵金属': 'F_GOLD', '作战记录': 'F_EXP', '源石': 'F_DIAMOND'}


@dataclass(frozen=True)
class Effect:
    metric: str
    amount: Fraction
    targets: tuple[str, ...] = ()

    def definition(self):
        return {'metric': self.metric, 'amount': {'numerator': self.amount.numerator,
            'denominator': self.amount.denominator}, 'targets': list(self.targets)}


def plain(value):
    text = re.sub(r'<[^<>]+>', '', value)
    return text if '<' not in text and '>' not in text else None


def _effect(metric, match, *, percentage=False, targets=()):
    amount = Fraction(match.group(1)) / (100 if percentage else 1)
    maximum = 10 if metric.endswith(('ap_cost', 'ap_recovery', 'dorm_all_recovery', 'control_room_recovery')) else 1000
    if abs(amount) > maximum or metric in {'manufacture_capacity', 'trading_limit'} and amount.denominator != 1:
        return None
    return Effect(metric, amount, tuple(sorted(targets)))


def _clause(kind, text, targets):
    fixed = {
        'MANUFACTURE': [('生产力', '%', 'manufacture_speed', True),
                        ('仓库容量上限', '', 'manufacture_capacity', False)],
        'TRADING': [('订单获取效率', '%', 'trading_speed', True), ('订单上限', '', 'trading_limit', False)],
        'POWER': [('无人机充能速度', '%', 'drone_speed', True)],
        'HIRE': [('人脉资源的联络速度', '%', 'hire_speed', True)],
        'MEETING': [('线索搜集速度', '%', 'meeting_speed', True)],
    }
    for before, after, metric, percentage in fixed.get(kind, ()):
        # The meeting table also uses an unsigned "increase" spelling.
        candidate = text.replace('线索搜集速度提升', '线索搜集速度+') if kind == 'MEETING' else text
        match = re.fullmatch(re.escape(before) + NUMBER + re.escape(after), candidate)
        if match:
            if metric == 'manufacture_speed' and not targets:
                return None
            return _effect(metric, match, percentage=percentage,
                targets=targets if metric == 'manufacture_speed' else ())
    if kind == 'MANUFACTURE':
        for label, formula_type in FORMULA_LABELS.items():
            match = re.fullmatch(label + '类配方的生产力' + NUMBER + '%', text)
            if match:
                return (_effect('manufacture_speed', match, percentage=True, targets=targets)
                    if set(targets) == {formula_type} else None)
    if kind in {'MANUFACTURE', 'TRADING', 'POWER', 'HIRE', 'MEETING', 'CONTROL'}:
        match = re.fullmatch('(?:自身)?心情每小时消耗' + NUMBER, text)
        if match:
            return _effect('self_ap_cost', match)
    if kind == 'DORMITORY':
        match = re.fullmatch('自身心情每小时恢复' + NUMBER, text)
        if match:
            return _effect('self_ap_recovery', match)
        match = re.fullmatch('该宿舍内所有干员(?:的)?心情每小时恢复' + NUMBER + '（同种效果取最高）', text)
        if match:
            return _effect('dorm_all_recovery', match)
    if kind == 'CONTROL':
        match = re.fullmatch('控制中枢内所有干员(?:的)?心情每小时恢复' + NUMBER, text)
        if match:
            return _effect('control_room_recovery', match)
        for before, metric in [('所有制造站生产力', 'global_manufacture_speed'),
                               ('所有贸易站订单效率', 'global_trading_speed')]:
            match = re.fullmatch(before + NUMBER + '%（同种效果取最高）', text)
            if match:
                return _effect(metric, match, percentage=True)
    return None


def compile_buff(buff):
    kind, text = buff['roomType'], plain(buff['description'])
    prefix = PREFIX.get(kind)
    if prefix is None or text is None or not text.startswith(prefix):
        return None
    clauses = re.split(r'，(?:且|同时)?|；(?:同时)?', text[len(prefix):])
    effects = [_clause(kind, clause, buff['targets']) for clause in clauses]
    # An unknown condition may cancel/replace a recognized bonus. Do not apply a prefix.
    return tuple(effects) if effects and all(effect is not None for effect in effects) else None


class SkillEffectCatalog:
    def __init__(self, staff):
        self.staff, self.supported, self.unsupported = staff, {}, {}
        for ident, buff in staff.buffs.items():
            effects = compile_buff(buff)
            if effects is None:
                self.unsupported[ident] = 'statement-or-condition-not-implemented'
            else:
                self.supported[ident] = effects
        self.definition = {'schema': SCHEMA, 'data_hash': staff.data_hash, 'staff_catalog_hash': staff.hash,
            'policy': dict(POLICY), 'sources': dict(SOURCES),
            'effects': {ident: [effect.definition() for effect in effects] for ident, effects in sorted(self.supported.items())},
            'unsupported': dict(sorted(self.unsupported.items()))}
        self.hash = fingerprint(self.definition)

    def effects(self, ident):
        if ident not in self.staff.buffs:
            raise DomainError('BUILDING_SKILL_ID', '当前数据中没有这个基建技能', 409)
        return self.supported.get(ident)

    def inspect(self):
        return {'catalog_hash': self.hash, 'total': len(self.staff.buffs), 'supported': len(self.supported),
            'unsupported': len(self.unsupported),
            'supported_by_room': dict(Counter(self.staff.buffs[ident]['roomType'] for ident in self.supported)),
            'default_saved_trajectories_enabled': False, 'native_consumption_verified': False}


def catalog(data):
    staff = getattr(data, 'building_staff_catalog', None) if data is not None else None
    return SkillEffectCatalog(staff) if staff is not None else None
