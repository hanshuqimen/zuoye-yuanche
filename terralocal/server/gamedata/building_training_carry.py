"""Independent next-training initial-progress rules; ordinary identity is retained."""

import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_training_skills import (
    ALL,
    NUMBER,
    TrainingSkillCatalog,
    TrainingTerms,
    ratio,
)
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-training-carry-source-v1"
POLICY = {
    "scope": "complete-next-training-progress-description-and-qualified-ordinary-rules",
    "grant": "initial-progress-once-at-the-next-start-not-a-speed-multiplier",
    "charge": "one-lesson-qualified-assisting-seconds-explicitly-supplied-by-clock-consumer",
    "expiry": "either-role-leaves-or-changes",
    "multiple_active_carry_rules": "reject",
    "unsupported_other_skills": "reject-entire-active-skill",
    "ordinary_catalog": "unchanged",
    "player_and_native_consumption_verified": False,
}


@dataclass(frozen=True)
class CarryRule:
    assisted_seconds: Fraction
    initial_progress: Fraction

    def definition(self):
        return {
            "assisted_seconds": ratio(self.assisted_seconds),
            "initial_progress": ratio(self.initial_progress),
        }


def _compile(raw):
    text = plain(raw["description"])
    match = re.fullmatch(
        r"进驻训练室单次协助一名干员训练时长达("
        + NUMBER
        + r")小时，则该名干员下次训练所需时间-("
        + NUMBER
        + r")%（任意一方离开训练室时，效果消失）",
        text or "",
    )
    if (
        match is None
        or raw["roomType"] != "TRAINING"
        or Fraction(str(raw["efficiency"])) != 0
        or type(raw["targets"]) is not list
        or len(raw["targets"]) != len(ALL)
        or set(raw["targets"]) != set(ALL)
    ):
        return None
    seconds, progress = Fraction(match[1]) * 3600, Fraction(match[2]) / 100
    return CarryRule(seconds, progress) if 0 < seconds <= 3_600_000 and 0 < progress < 1 else None


@dataclass(frozen=True)
class CarryOffer:
    ordinary_terms: TrainingTerms
    rule_id: str | None
    rule: CarryRule | None
    data_hash: str
    catalog_hash: str
    active_buffs: tuple[str, ...]

    def definition(self):
        return {
            "schema": SCHEMA,
            "data_hash": self.data_hash,
            "carry_catalog_hash": self.catalog_hash,
            "ordinary_catalog_hash": self.ordinary_terms.catalog_hash,
            "active_buffs": list(self.active_buffs),
            "ordinary_terms": self.ordinary_terms.definition(),
            "rule_id": self.rule_id,
            "carry_rule": self.rule.definition() if self.rule is not None else None,
        }


@dataclass(frozen=True, init=False)
class CarryCatalog:
    ordinary: TrainingSkillCatalog
    data_hash: str
    hash: str
    rules: Mapping[str, CarryRule]
    providers: Mapping[str, tuple[str, ...]]
    _definition: str

    def __init__(self, ordinary):
        if type(ordinary) is not TrainingSkillCatalog:
            raise ValueError("训练继承需要明确同版普通训练来源")
        sources = ordinary.definition()["sources"]
        rules = {ident: rule for ident, raw in sources.items() if (rule := _compile(raw)) is not None}
        if not rules or set(rules) & set(ordinary.rules):
            raise ValueError("训练继承没有独立完整规则或与普通规则重叠")
        providers = {
            char: tuple(sorted({entry[2] for group in value.groups for entry in group if entry[2] in rules}))
            for char, value in ordinary.instructors.items()
        }
        providers = {char: ids for char, ids in providers.items() if ids}
        if {ident for ids in providers.values() for ident in ids} != set(rules):
            raise ValueError("训练继承规则缺少明确资格提供者")
        definition = {
            "schema": SCHEMA,
            "data_hash": ordinary.data_hash,
            "ordinary_catalog_hash": ordinary.hash,
            "sources": {ident: sources[ident] for ident in sorted(rules)},
            "rules": {ident: rules[ident].definition() for ident in sorted(rules)},
            "providers": {
                char: {
                    "level_limits": list(ordinary.instructors[char].level_limits),
                    "groups": [
                        [list(entry) for entry in group] for group in ordinary.instructors[char].groups
                    ],
                }
                for char in sorted(providers)
            },
            "policy": dict(POLICY),
        }
        encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False)
        for key, value in {
            "ordinary": ordinary,
            "data_hash": ordinary.data_hash,
            "hash": fingerprint(json.loads(encoded)),
            "rules": MappingProxyType(rules),
            "providers": MappingProxyType(providers),
            "_definition": encoded,
        }.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def active_buffs(self, char_id, *, phase, level):
        active = self.ordinary._selected_buffs(char_id, phase=phase, level=level)
        if any(ident not in self.ordinary.rules and ident not in self.rules for ident in active):
            raise DomainError(
                "TRAINING_CARRY_SKILL_UNSUPPORTED", "协助者还有未接通的完整训练条件，不能忽略", 501
            )
        carry = [ident for ident in active if ident in self.rules]
        if len(carry) > 1:
            raise DomainError("TRAINING_CARRY_COMPOSITION_UNVERIFIED", "多个继承技能的组合没有明确来源", 501)
        return active, carry[0] if carry else None

    def quote(self, instructor, *, trainee_char_id, target_level, running):
        base = self.ordinary
        profession, branch = base._quote_inputs(instructor, trainee_char_id, target_level, running)
        active, carry = (
            ((), None)
            if instructor is None
            else self.active_buffs(
                instructor["char_id"], phase=instructor["phase"], level=instructor["level"]
            )
        )
        ordinary = tuple(ident for ident in active if ident in base.rules)
        terms = base._quote_rules(instructor, profession, branch, target_level, running, ordinary)
        return CarryOffer(
            terms,
            carry,
            self.rules[carry] if carry is not None else None,
            self.data_hash,
            self.hash,
            active,
        )


def catalog(data):
    base = data.building_training_skill_catalog if data is not None else None
    if base is None or not any(_compile(raw) is not None for raw in base.definition()["sources"].values()):
        return None
    return CarryCatalog(base)
