"""Independent, immutable training modifiers from complete clear descriptions.

This catalog does not enable saved assistants or change legacy training jobs.
The global fixed-effect catalog and its identities remain independent.
"""

import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

SCHEMA = "building-training-skill-source-v1"
PROFESSIONS = {"先锋": "PIONEER", "近卫": "WARRIOR", "重装": "TANK", "狙击": "SNIPER",
    "术师": "CASTER", "医疗": "MEDIC", "辅助": "SUPPORT", "特种": "SPECIAL"}
ALL = tuple(sorted(PROFESSIONS.values()))
NUMBER = r"(?:0|[1-9]\d*)(?:\.\d{1,3})?"
POLICY = {"scope": "ordinary-profession-mastery-subclass-and-explicit-morale-only",
    "unknown": "reject-entire-active-skill-including-nonmatching-profession",
    "fatigue": "strictly-above-matched-AP-threshold", "idle": "no-speed-bonus-or-AP-cost",
    "conditional_cost": "only-where-full-description-explicitly-conditions-the-cost",
    "basic_assistant_bonus": "matched-trainingData.basicSpeedBuff-once-when-working-and-not-tired",
    "legacy_jobs_and_global_catalog": "unchanged-independent-consumer-required",
    "native_consumption_verified": False}


def ratio(value):
    value = Fraction(value)
    return {"numerator": value.numerator, "denominator": value.denominator}


def _number(text):
    value = Fraction(text)
    return value if 0 <= value <= 1000 else None


def _professions(text):
    labels = text.split("与") if text else []
    if not labels:
        return ALL
    if len(labels) > 2 or len(set(labels)) != len(labels) or any(label not in PROFESSIONS for label in labels):
        return None
    return tuple(sorted(PROFESSIONS[label] for label in labels))


@dataclass(frozen=True)
class TrainingRule:
    professions: tuple[str, ...]
    base_speed: Fraction = Fraction(0)
    target_level: int | None = None
    subclass: str | None = None
    additional_speed: Fraction = Fraction(0)
    additional_ap_per_hour: Fraction = Fraction(0)
    cost_professions: tuple[str, ...] = ()
    cost_target_level: int | None = None

    def definition(self):
        return {"professions": list(self.professions), "base_speed": ratio(self.base_speed),
            "target_level": self.target_level, "subclass": self.subclass,
            "additional_speed": ratio(self.additional_speed),
            "additional_ap_per_hour": ratio(self.additional_ap_per_hour),
            "cost_professions": list(self.cost_professions), "cost_target_level": self.cost_target_level}


def _compile(raw, subclasses):
    text, efficiency = plain(raw["description"]), Fraction(str(raw["efficiency"]))
    targets = raw["targets"]
    if (text is None or len(set(targets)) != len(targets)
            or any(target not in ALL for target in targets)):
        return None
    target_set = tuple(sorted(targets))
    match = re.fullmatch(r"进驻训练室协助(.+)干员训练专精技能至([123])级时，心情每小时消耗\+(" + NUMBER + ")", text)
    if match:
        professions, cost = _professions(match[1]), _number(match[3])
        if professions is None or professions != target_set or cost is None or efficiency != 0:
            return None
        return TrainingRule(professions, additional_ap_per_hour=cost,
            cost_professions=professions, cost_target_level=int(match[2]))
    match = re.fullmatch(r"进驻训练室协助位时，如果本次训练专精技能至([123])级，专精技能训练速度\+(" + NUMBER + ")%", text)
    if match:
        speed = _number(match[2])
        if target_set != ALL or efficiency != 0 or speed is None:
            return None
        return TrainingRule(ALL, target_level=int(match[1]), additional_speed=speed / 100)
    match = re.fullmatch(r"进驻训练室协助位时，(.*?)干员的专精技能训练速度\+(" + NUMBER + r")%(.*)", text)
    if match is None:
        return None
    professions, speed = _professions(match[1]), _number(match[2])
    if professions is None or professions != target_set or speed is None or efficiency != speed:
        return None
    tail, cost = match[3], Fraction(0)
    cost_match = re.search(r"，心情每小时消耗\+(" + NUMBER + ")$", tail)
    if cost_match:
        cost = _number(cost_match[1])
        if cost is None:
            return None
        tail = tail[:cost_match.start()]
    target, subclass, additional = None, None, Fraction(0)
    if tail:
        rank_match = re.fullmatch(r"，如果本次训练专精技能至([123])级，则训练速度额外\+(" + NUMBER + ")%", tail)
        branch_match = re.fullmatch(r"，如果训练位干员分支为(.+)，则训练速度额外\+(" + NUMBER + ")%", tail)
        if rank_match:
            target, additional = int(rank_match[1]), _number(rank_match[2])
        elif branch_match:
            choices = subclasses.get(branch_match[1], ())
            if len(choices) != 1:
                return None
            subclass, additional = choices[0], _number(branch_match[2])
        else:
            return None
        if additional is None:
            return None
        additional /= 100
    return TrainingRule(professions, speed / 100, target, subclass, additional, cost)


@dataclass(frozen=True)
class InstructorSource:
    maximum_ap: int
    level_limits: tuple[int, ...]
    groups: tuple[tuple[tuple[int, int, str], ...], ...]


@dataclass(frozen=True)
class TrainingTerms:
    data_hash: str
    catalog_hash: str
    active_buffs: tuple[str, ...]
    working: bool
    effective: bool
    basic_speed: Fraction
    skill_speed: Fraction
    additional_ap_per_hour: Fraction

    @property
    def speed(self):
        return 1 + self.basic_speed + self.skill_speed

    def definition(self):
        return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.catalog_hash,
            "active_buffs": list(self.active_buffs), "working": self.working, "effective": self.effective,
            "speed": ratio(self.speed), "basic_speed": ratio(self.basic_speed),
            "skill_speed": ratio(self.skill_speed), "additional_ap_per_hour": ratio(self.additional_ap_per_hour)}


@dataclass(frozen=True, init=False)
class TrainingSkillCatalog:
    data_hash: str
    staff_catalog_hash: str
    hash: str
    display_factor: int
    tired_threshold: int
    basic_speed: Fraction
    rules: Mapping[str, TrainingRule]
    unsupported: tuple[str, ...]
    training_buff_ids: frozenset[str]
    instructors: Mapping[str, InstructorSource]
    trainees: Mapping[str, tuple[str, str]]
    _definition: str

    def __init__(self, table, characters, staff, *, data_hash, subclasses=None):
        try:
            basic = table["trainingData"]["basicSpeedBuff"]
            if type(basic) not in (int, float) or not 0 <= basic <= 1 or staff.data_hash != data_hash:
                raise ValueError("训练协助基础倍率或干员版本不匹配")
            basic = Fraction(str(basic))
            branch_names, branch_sources = {}, {}
            if subclasses is not None:
                if type(subclasses) is not dict:
                    raise ValueError("训练分支目录必须是明确对象")
                for ident, row in subclasses.items():
                    if (type(ident) is not str or row["subProfessionId"] != ident
                            or type(row["subProfessionName"]) is not str or not row["subProfessionName"]):
                        raise ValueError("训练分支名称/身份不匹配")
                    branch_names.setdefault(row["subProfessionName"], []).append(ident)
                    branch_sources[ident] = {"id": ident, "name": row["subProfessionName"]}
            raw_buffs = {ident: raw for ident, raw in staff.buffs.items() if raw["roomType"] == "TRAINING"}
            selected = {ident: {key: raw[key] for key in ("buffId", "buffName", "roomType", "buffCategory",
                "description", "efficiency", "targets")} for ident, raw in table["buffs"].items() if raw["roomType"] == "TRAINING"}
            if not same_json_value(selected, raw_buffs):
                raise ValueError("训练协助与资格目录的技能来源不一致")
            rules = {ident: rule for ident, raw in raw_buffs.items() if (rule := _compile(raw, branch_names)) is not None}
            trainees = {ident: (raw["profession"], raw["subProfessionId"]) for ident, raw in characters.items()}
            if any(type(ident) is not str or not ident or any(type(value) is not str or not value for value in raw)
                    for ident, raw in trainees.items()):
                raise ValueError("训练学员的职业或分支缺少明确身份")
            for rule in rules.values():
                if rule.subclass is not None and not any(
                        branch == rule.subclass and profession in rule.professions for profession, branch in trainees.values()):
                    raise ValueError("训练分支没有同版同职业的角色引用")
            instructors = {ident: InstructorSource(raw["maximum_ap"], tuple(staff.level_limits[ident]),
                tuple(tuple((entry["phase"], entry["level"], entry["buff_id"]) for entry in group)
                    for group in raw["groups"])) for ident, raw in staff.characters.items()}
            unsupported = tuple(sorted(set(raw_buffs) - set(rules)))
            definition = {"schema": SCHEMA, "data_hash": data_hash, "staff_catalog_hash": staff.hash,
                "display_factor": staff.display_factor, "tired_threshold": staff.tired_threshold,
                "basic_speed": ratio(basic), "sources": raw_buffs, "subclasses": branch_sources,
                "trainees": trainees, "rules": {ident: rule.definition() for ident, rule in rules.items()},
                "unsupported": list(unsupported), "policy": dict(POLICY)}
            encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False)
            for key, value in {"data_hash": data_hash, "hash": fingerprint(json.loads(encoded)),
                "staff_catalog_hash": staff.hash,
                "display_factor": staff.display_factor, "tired_threshold": staff.tired_threshold,
                "basic_speed": basic, "rules": MappingProxyType(rules), "unsupported": unsupported,
                "training_buff_ids": frozenset(raw_buffs),
                "instructors": MappingProxyType(instructors), "trainees": MappingProxyType(trainees), "_definition": encoded}.items():
                object.__setattr__(self, key, value)
        except (KeyError, TypeError, AttributeError, ArithmeticError) as error:
            raise ValueError("训练协助来源缺少同版明文数据或引用") from error

    def definition(self):
        return json.loads(self._definition)

    def _selected_buffs(self, char_id, *, phase, level):
        if type(char_id) is not str or char_id not in self.instructors:
            raise DomainError("TRAINING_ASSIST_CHARACTER", "协助者没有匹配的基建定义", 501)
        source = self.instructors[char_id]
        if (type(phase) is not int or not 0 <= phase < len(source.level_limits)
                or type(level) is not int or not 1 <= level <= source.level_limits[phase]):
            raise DomainError("TRAINING_ASSIST_INPUT", "协助者养成资格非法", 409)
        active = []
        for group in source.groups:
            eligible = [entry for entry in group if entry[:2] <= (phase, level)]
            if eligible and (ident := eligible[-1][2]) in self.training_buff_ids:
                active.append(ident)
        if len(active) != len(set(active)):
            raise DomainError("TRAINING_ASSIST_SOURCE_INVALID", "同一训练技能被重复解锁组引用，不能重复叠加", 503)
        return tuple(active)

    def active_buffs(self, char_id, *, phase, level):
        """Validate a placed assistant even while no trainee or plan is present."""
        active = self._selected_buffs(char_id, phase=phase, level=level)
        if any(ident not in self.rules for ident in active):
            raise DomainError("TRAINING_ASSIST_SKILL_UNSUPPORTED", "协助者含尚未完整接通的训练技能，不能丢弃条件", 501)
        return tuple(active)

    def _quote_inputs(self, instructor, trainee_char_id, target_level, running):
        if type(target_level) is not int or not 1 <= target_level <= 3 or type(running) is not bool:
            raise DomainError("TRAINING_ASSIST_INPUT", "训练协助需要明确的专精阶段和运行状态", 409)
        if type(trainee_char_id) is not str or trainee_char_id not in self.trainees:
            raise DomainError("TRAINING_ASSIST_TRAINEE", "学员没有匹配的职业及分支来源", 501)
        profession, branch = self.trainees[trainee_char_id]
        if profession not in ALL:
            raise DomainError("TRAINING_ASSIST_TRAINEE", "该学员职业没有可匹配的训练规则", 501)
        if instructor is None:
            return profession, branch
        if type(instructor) is not dict or set(instructor) != {"char_id", "phase", "level", "ap"}:
            raise DomainError("TRAINING_ASSIST_INPUT", "协助者需要明确身份、养成资格和心情", 409)
        char, phase, level, ap = (instructor[key] for key in ("char_id", "phase", "level", "ap"))
        if type(char) is not str or char not in self.instructors:
            raise DomainError("TRAINING_ASSIST_CHARACTER", "协助者没有匹配的基建定义", 501)
        source = self.instructors[char]
        if (type(phase) is not int or not 0 <= phase < len(source.level_limits)
                or type(level) is not int or not 1 <= level <= source.level_limits[phase]
                or type(ap) not in (int, Fraction) or not 0 <= ap <= source.maximum_ap):
            raise DomainError("TRAINING_ASSIST_INPUT", "协助者养成资格或精确心情非法", 409)
        return profession, branch

    def _quote_rules(self, instructor, profession, branch, target_level, running, active):
        if any(ident not in self.rules for ident in active):
            raise DomainError("TRAINING_ASSIST_SKILL_UNSUPPORTED", "普通倍率计算缺少完整的独立技能消费者", 501)
        if instructor is None:
            return TrainingTerms(self.data_hash, self.hash, (), False, False, Fraction(0), Fraction(0), Fraction(0))
        ap = instructor["ap"]
        effective = running and ap > self.tired_threshold
        speed, cost = Fraction(0), Fraction(0)
        if effective:
            for ident in active:
                rule = self.rules[ident]
                if profession in rule.professions:
                    speed += rule.base_speed
                    if ((rule.target_level is None or target_level == rule.target_level)
                            and (rule.subclass is None or branch == rule.subclass)):
                        speed += rule.additional_speed
                if ((not rule.cost_professions or profession in rule.cost_professions)
                        and (rule.cost_target_level is None or target_level == rule.cost_target_level)):
                    cost += rule.additional_ap_per_hour
        return TrainingTerms(self.data_hash, self.hash, tuple(active), running, effective,
            self.basic_speed if effective else Fraction(0), speed, cost)

    def quote(self, instructor, *, trainee_char_id, target_level, running):
        profession, branch = self._quote_inputs(instructor, trainee_char_id, target_level, running)
        active = () if instructor is None else self.active_buffs(
            instructor["char_id"], phase=instructor["phase"], level=instructor["level"])
        return self._quote_rules(instructor, profession, branch, target_level, running, active)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not any(raw.get("roomType") == "TRAINING" for raw in table.get("buffs", {}).values()):
        return None
    staff = data.building_staff_catalog
    if staff is None:
        raise ValueError("训练协助来源缺少基建资格目录")
    subclasses = data.table("uniequip_table").get("subProfDict") if "uniequip_table" in data.manifest["tables"] else None
    return TrainingSkillCatalog(table, data.characters, staff, data_hash=data.manifest["hash"], subclasses=subclasses)
