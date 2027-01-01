"""Frozen term-defined training groups, independent of battle affiliations.

This pure source/context owns no assignment, account, job or saved clock. A
player consumer must supply the complete validated base population and bind
this new source explicitly; ordinary and carry catalog identities stay intact.
"""

import json
import re
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_training_skills import (
    ALL,
    NUMBER,
    TrainingSkillCatalog,
    _number,
    ratio,
)
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

SCHEMA = "cn-2.7.71-training-group-source-v1"
CONTEXT_SCHEMA = "training-group-population-context-v1"
KINDS = {"BASE", "VICE", "ACTIVITY", "UNASSIGNED"}  # Local roles, not client enum values.
BASE_ROOMS = {"CONTROL", "POWER", "HIRE", "MEETING", "MANUFACTURE", "TRADING", "DORMITORY", "WORKSHOP", "TRAINING"}
POLICY = {"membership": "explicit-frozen-term-names-resolved-uniquely-to-placeable-characters",
    "battle_affiliations": "never-substituted", "population": "complete-validated-base-assignments-required",
    "excluded": ["VICE", "ACTIVITY", "UNASSIGNED"], "fatigued_members": "still-stationed-and-counted",
    "self_and_trainee": "count-if-stationed-and-explicitly-listed",
    "speed": "additive-per-member-up-to-each-complete-rule-cap",
    "unknown": "reject-entire-active-skill", "duplicate_same_term_rules": "reject-unverified-combination",
    "ordinary_and_carry_sources": "unchanged", "native_consumption_verified": False}


def _shape(raw):
    text = plain(raw["description"])
    match = re.fullmatch(r"进驻训练室协助位时，(?:心情每小时消耗\+(" + NUMBER + r")，)?"
        r"基建内（不包含副手及活动室使用者）每名(.+)干员为当前干员的专精技能训练速度\+("
        + NUMBER + r")%（最多生效([1-9]\d*)名）", text or "")
    if match is None:
        return None
    tags = re.findall(r"<\$([^<>]+)>", raw["description"])
    targets = raw["targets"]
    if (raw["roomType"] != "TRAINING" or type(raw["efficiency"]) not in (int, float)
            or Fraction(str(raw["efficiency"])) != 0 or type(targets) is not list
            or len(targets) != len(ALL) or set(targets) != set(ALL) or len(tags) != 1):
        return None
    cost, speed, limit = _number(match[1] or "0"), _number(match[3]), int(match[4])
    if cost is None or speed is None or limit > 1000:
        return None
    return tags[0], match[2], speed / 100, limit, cost


@dataclass(frozen=True)
class GroupRule:
    term_id: str
    members: frozenset[str]
    per_member: Fraction
    limit: int
    additional_ap_per_hour: Fraction

    def definition(self):
        return {"term_id": self.term_id, "members": sorted(self.members),
            "per_member": ratio(self.per_member), "limit": self.limit,
            "additional_ap_per_hour": ratio(self.additional_ap_per_hour)}


@dataclass(frozen=True)
class Placement:
    operator_id: int
    char_id: str
    kind: str

    def __post_init__(self):
        if (type(self.operator_id) is not int or not 1 <= self.operator_id <= 2_147_483_647
                or type(self.char_id) is not str or not self.char_id or type(self.kind) is not str or self.kind not in KINDS):
            raise DomainError("TRAINING_GROUP_CONTEXT", "训练群体位置需要明确实例、角色及本地位置类别", 409)

    def definition(self):
        return {"operator_id": self.operator_id, "char_id": self.char_id, "kind": self.kind}


@dataclass(frozen=True)
class GroupContext:
    catalog: object
    placements: tuple[Placement, ...]
    stationed: frozenset[str]
    counts: object

    @property
    def display_factor(self):
        return self.catalog.ordinary.display_factor

    @property
    def tired_threshold(self):
        return self.catalog.ordinary.tired_threshold

    def definition(self):
        return {"schema": CONTEXT_SCHEMA, "data_hash": self.catalog.data_hash, "catalog_hash": self.catalog.hash,
            "placements": [row.definition() for row in self.placements]}

    def quote(self, instructor, *, trainee_char_id, target_level, running):
        ordinary = self.catalog.ordinary
        profession, branch = ordinary._quote_inputs(instructor, trainee_char_id, target_level, running)
        active = () if instructor is None else self.catalog.active_buffs(
            instructor["char_id"], phase=instructor["phase"], level=instructor["level"])
        if instructor is not None and instructor["char_id"] not in self.stationed:
            raise DomainError("TRAINING_GROUP_CONTEXT", "协助者不在本次明确基建进驻集合内", 409)
        fixed = tuple(ident for ident in active if ident in ordinary.rules)
        base = ordinary._quote_rules(instructor, profession, branch, target_level, running, fixed)
        speed, cost = Fraction(0), Fraction(0)
        if base.effective:
            for ident in active:
                rule = self.catalog.rules.get(ident)
                if rule is not None:
                    speed += min(self.counts[rule.term_id], rule.limit) * rule.per_member
                    cost += rule.additional_ap_per_hour
        return replace(base, catalog_hash=self.catalog.hash, active_buffs=active,
            skill_speed=base.skill_speed + speed, additional_ap_per_hour=base.additional_ap_per_hour + cost)


@dataclass(frozen=True, init=False)
class TrainingGroupCatalog:
    ordinary: TrainingSkillCatalog
    data_hash: str
    hash: str
    rules: object
    members: object
    _definition: str

    def __init__(self, ordinary, terms, characters):
        if type(ordinary) is not TrainingSkillCatalog or type(terms) is not dict or type(characters) is not dict:
            raise ValueError("训练群体需要同版普通训练及完整明文术语/角色来源")
        names = {}
        for ident in ordinary.instructors:
            character = characters[ident]
            if character.get("isNotObtainable") is False and type(character.get("name")) is str:
                names.setdefault(character["name"], []).append(ident)
        rules, selected, consumed, groups = {}, {}, {}, {}
        for ident, raw in ordinary.definition()["sources"].items():
            shape = _shape(raw)
            if shape is None:
                continue
            term_id, label, speed, limit, cost = shape
            term = terms.get(term_id)
            if (type(term) is not dict or term.get("termId") != term_id or term.get("termName") != label
                    or type(term.get("description")) is not str):
                raise ValueError("训练群体术语身份或完整名称没有同版来源")
            declaration = plain(term["description"])
            match = re.fullmatch(r"包含以下干员\n([^\n]+)", declaration or "")
            if match is None:
                raise ValueError("训练群体不是明确的完整成员枚举")
            labels = match[1].split("、")
            if (len(labels) != len(set(labels)) or any(not name or name != name.strip() or len(names.get(name, ())) != 1 for name in labels)):
                raise ValueError("训练群体成员为空、重名、重复或不能唯一对应可进驻角色")
            members = frozenset(names[name][0] for name in labels)
            if term_id in groups and groups[term_id] != members:
                raise ValueError("同一训练群体出现不同的成员来源")
            groups[term_id] = members
            rules[ident] = GroupRule(term_id, members, speed, limit, cost)
            selected[ident] = raw
            consumed[term_id] = {"term": term, "resolved_names": {name: names[name][0] for name in labels}}
        definition = {"schema": SCHEMA, "data_hash": ordinary.data_hash, "ordinary_catalog_hash": ordinary.hash,
            "policy": POLICY, "sources": selected, "terms": consumed,
            "rules": {ident: rule.definition() for ident, rule in rules.items()}}
        encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
        for key, value in {"ordinary": ordinary, "data_hash": ordinary.data_hash,
                "hash": fingerprint(json.loads(encoded)), "rules": MappingProxyType(rules),
                "members": MappingProxyType(groups), "_definition": encoded}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def handles(self, char_id, *, phase, level):
        return any(ident in self.rules for ident in self.ordinary._selected_buffs(char_id, phase=phase, level=level))

    def active_buffs(self, char_id, *, phase, level):
        active = self.ordinary._selected_buffs(char_id, phase=phase, level=level)
        if any(ident not in self.rules and ident not in self.ordinary.rules for ident in active):
            raise DomainError("TRAINING_GROUP_SKILL_UNSUPPORTED", "协助者尚有未绑定完整消费者的训练技能", 501)
        terms = [self.rules[ident].term_id for ident in active if ident in self.rules]
        if len(set(terms)) != len(terms):
            raise DomainError("TRAINING_GROUP_COMBINATION_UNVERIFIED", "同群体的多条同时生效训练技能尚需独立依据", 501)
        return active

    def bind(self, placements):
        if type(placements) not in (list, tuple) or any(type(row) is not Placement for row in placements):
            raise DomainError("TRAINING_GROUP_CONTEXT", "训练群体需要完整的明确位置对象集合", 409)
        seen, actors, stationed, identities = set(), set(), set(), {}
        for row in placements:
            key = row.operator_id, row.kind
            if (key in seen or row.char_id not in self.ordinary.instructors
                    or row.operator_id in identities and identities[row.operator_id] != row.char_id):
                raise DomainError("TRAINING_GROUP_CONTEXT", "训练群体位置重复或角色没有同版进驻来源", 409)
            seen.add(key)
            identities[row.operator_id] = row.char_id
            if row.kind == "BASE":
                if row.operator_id in actors or row.char_id in stationed:
                    raise DomainError("TRAINING_GROUP_CONTEXT", "同一持有实例或角色不能重复计算基建人数", 409)
                actors.add(row.operator_id)
                stationed.add(row.char_id)
        ordered = tuple(sorted(placements, key=lambda row: (row.operator_id, row.kind, row.char_id)))
        counts = MappingProxyType({term: len(stationed & members) for term, members in self.members.items()})
        return GroupContext(self, ordered, frozenset(stationed), counts)

    def load_context(self, value):
        try:
            if type(value) is not dict or set(value) != {"schema", "data_hash", "catalog_hash", "placements"}:
                raise ValueError("训练群体上下文字段不匹配")
            rows = value["placements"]
            if type(rows) is not list or any(type(row) is not dict or set(row) != {"operator_id", "char_id", "kind"} for row in rows):
                raise ValueError("训练群体位置字段不匹配")
            result = self.bind([Placement(**row) for row in rows])
            if not same_json_value(value, result.definition()):
                raise ValueError("训练群体上下文不是当前规范版本")
            return result
        except (DomainError, ValueError, KeyError, TypeError) as error:
            raise DomainError("TRAINING_GROUP_CONTEXT_SOURCE", "训练群体上下文来源或位置不匹配", 503) from error

    def bind_frame(self, morale_rules, frame):
        from terralocal.server.domain.building_morale_math import normalise

        if (morale_rules.data_hash != self.data_hash or morale_rules.display_factor != self.ordinary.display_factor
                or morale_rules.tired_threshold != self.ordinary.tired_threshold):
            raise DomainError("TRAINING_GROUP_CONTEXT_SOURCE", "群体人数与基础心情必须属于同版来源", 503)
        frame = normalise(morale_rules, frame)
        if any(room["kind"] not in BASE_ROOMS for room in frame["rooms"].values()):
            raise DomainError("TRAINING_GROUP_ROOM_UNVERIFIED", "新位置类别须先匹配群体计数的排除范围", 501)
        return self.bind([Placement(int(ident), row["char_id"], "BASE" if row["slot_id"] else "UNASSIGNED")
                          for ident, row in frame["workers"].items()])


def catalog(data):
    if data is None or getattr(data, "building_training_skill_catalog", None) is None:
        return None
    ordinary = data.building_training_skill_catalog
    if not any(_shape(raw) is not None for raw in ordinary.definition()["sources"].values()):
        return None
    return TrainingGroupCatalog(ordinary, data.constants["termDescriptionDict"], data.characters)
