"""Separate fixed workshop terms; never rewrite saved global skill identities."""

import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_workshop import TYPES
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-fixed-skill-inputs-v1"
LABELS = {
    "任意类材料": tuple(sorted(TYPES)),
    "基建材料": ("F_BUILDING",),
    "精英材料": ("F_EVOLVE",),
    "技巧概要": ("F_SKILL",),
    "芯片": ("F_ASC",),
}
POLICY = {
    "scope": "separate-fixed-instant-workshop-terms",
    "unknown": "reject-whole-active-skill",
    "probability_bonus": "add-relative-bonuses-then-multiply-recipe-base-cap-one",
    "ap_conditions": "original-recipe-ap",
    "multiple-cost-modifiers": "unverified-reject",
    "hourly-control-discounts": "not-instant-processing-modifiers",
    "native_consumption_verified": False,
}
SOURCE = "https://prts.wiki/w/罗德岛基建/加工站"


@dataclass(frozen=True)
class Skill:
    formula_types: tuple[str, ...]
    original_cost: int | None
    probability_bonus: Fraction
    cost_kind: str
    cost_amount: int
    threshold: int | None
    at_least: bool
    gold_free: bool

    def definition(self):
        return {
            **{
                name: getattr(self, name)
                for name in (
                    "original_cost",
                    "cost_kind",
                    "cost_amount",
                    "threshold",
                    "at_least",
                    "gold_free",
                )
            },
            "formula_types": list(self.formula_types),
            "probability_bonus": {
                "numerator": self.probability_bonus.numerator,
                "denominator": self.probability_bonus.denominator,
            },
        }


def compile_buff(buff):
    if buff["roomType"] != "WORKSHOP":
        return None
    text = plain(buff["description"])
    if text is None:
        return None
    match = re.fullmatch(r"进驻加工站加工(原始心情消耗为([1-9]\d*)的)?(.+?)时，(.+)", text)
    if not match or match[3] not in LABELS:
        return None
    kinds = LABELS[match[3]]
    if set(buff["targets"]) != set(kinds) or len(buff["targets"]) != len(kinds):
        return None
    original = int(match[2]) if match[2] else None
    if original is not None and original > 100:
        return None
    clauses = match[4].split("，同时")
    if not 1 <= len(clauses) <= 2:
        return None
    bonus, cost_kind, amount, threshold, at_least, free = Fraction(0), "NONE", 0, None, False, False
    seen = set()
    for clause in clauses:
        probability = re.fullmatch(r"副产品的产出概率提升([0-9]+(?:\.[0-9]{1,3})?)%", clause)
        reduction = re.fullmatch(r"心情消耗为([1-9]\d*)(以上)?的配方全部-([1-9]\d*)心情消耗", clause)
        division = re.fullmatch(r"心情消耗为([1-9]\d*)(以上)?的配方全部除以([1-9]\d*)心情消耗", clause)
        constant = re.fullmatch(r"相应配方的心情消耗恒定为([1-9]\d*)", clause)
        addition = re.fullmatch(r"相应配方全部\+([1-9]\d*)心情消耗", clause)
        if probability:
            if "probability" in seen or Fraction(probability[1]) > 1000:
                return None
            bonus = Fraction(probability[1]) / 100
            seen.add("probability")
        elif reduction or division or constant or addition:
            if "cost" in seen:
                return None
            seen.add("cost")
            if reduction or division:
                value = reduction or division
                threshold, at_least, amount = int(value[1]), bool(value[2]), int(value[3])
                cost_kind = "REDUCE" if reduction else "DIVIDE"
            else:
                amount = int((constant or addition)[1])
                cost_kind = "SET" if constant else "ADD"
            if amount > 100 or threshold is not None and threshold > 100:
                return None
        elif clause == "减免龙门币消耗" and "gold" not in seen:
            free = True
            seen.add("gold")
        else:
            return None
    return Skill(kinds, original, bonus, cost_kind, amount, threshold, at_least, free)


@dataclass(frozen=True)
class Terms:
    ap_cost: Fraction
    probability: Fraction
    gold_cost: int
    active_buff_ids: tuple[str, ...]


@dataclass(frozen=True, init=False)
class WorkshopSkills:
    staff: object
    workshop: object
    supported: Mapping[str, Skill]
    unsupported: Mapping[str, str]
    hash: str
    _definition: str

    def __init__(self, staff, workshop):
        if staff.data_hash != workshop.data_hash:
            raise ValueError("加工技能、配方和干员来源版本不匹配")
        supported, unsupported = {}, {}
        for ident, raw in staff.buffs.items():
            if raw["roomType"] != "WORKSHOP":
                continue
            effect = compile_buff(raw)
            if effect is None:
                unsupported[ident] = "history-environment-item-selector-or-statement-not-implemented"
            else:
                supported[ident] = effect
        definition = {
            "schema": SCHEMA,
            "data_hash": staff.data_hash,
            "staff_catalog_hash": staff.hash,
            "workshop_catalog_hash": workshop.hash,
            "display_factor": staff.display_factor,
            "policy": dict(POLICY),
            "source": SOURCE,
            "supported": {ident: value.definition() for ident, value in sorted(supported.items())},
            "unsupported": dict(sorted(unsupported.items())),
        }
        for name, value in {
            "staff": staff,
            "workshop": workshop,
            "supported": MappingProxyType(supported),
            "unsupported": MappingProxyType(unsupported),
            "hash": fingerprint(definition),
            "_definition": json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True),
        }.items():
            object.__setattr__(self, name, value)

    def definition(self):
        return json.loads(self._definition)

    def terms(self, char_id, *, phase, level, recipe, selection=None, family=None, environment=None, frame=None, outcome=None,
            original_cost=None, r6=None, qualifications=None, bonus=None):
        if recipe is not self.workshop.recipe(recipe.id):
            raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "加工技能需要同一版本的配方", 503)
        if selection is not None:
            from terralocal.server.gamedata.building_workshop_selection import SelectionCatalog

            if (type(selection) is not SelectionCatalog or selection.workshop is not self.workshop
                    or selection.data_hash != self.staff.data_hash
                    or selection.display_factor != self.staff.display_factor):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "指定材料来源与当前加工技能不匹配", 503)
        if family is not None:
            from terralocal.server.gamedata.building_workshop_family import FamilyCatalog

            if (type(family) is not FamilyCatalog or family.workshop is not self.workshop
                    or family.data_hash != self.staff.data_hash or family.display_factor != self.staff.display_factor):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "材料概率来源与当前加工技能不匹配", 503)
        if environment is not None:
            from terralocal.server.gamedata.building_workshop_environment import EnvironmentCatalog

            if (type(environment) is not EnvironmentCatalog or environment.workshop is not self.workshop
                    or environment.staff is not self.staff or environment.data_hash != self.staff.data_hash
                    or environment.display_factor != self.staff.display_factor or type(frame) is not dict):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "宿舍加工条件需要同版来源和完整心情帧", 503)
        elif frame is not None and r6 is None:
            raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "未绑定宿舍条件时不能传入额外心情帧", 503)
        if r6 is not None:
            from terralocal.server.gamedata.building_r6_conditions import R6Conditions

            if (type(r6) is not R6Conditions or r6.workshop is not self.workshop or r6.staff is not self.staff
                    or r6.data_hash != self.staff.data_hash or type(frame) is not dict or type(qualifications) is not dict):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "R6加工条件需要同版完整心情帧和资格", 503)
            r6_quotes = r6.quotes(frame, qualifications)
            matches = [ident for ident, worker in frame["workers"].items() if worker["char_id"] == char_id]
            if (len(matches) != 1 or qualifications[matches[0]] != {"phase": phase, "level": level}
                    or frame["rooms"].get(frame["workers"][matches[0]]["slot_id"], {}).get("kind") != "WORKSHOP"):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "R6加工干员的进驻和资格必须与同一帧一致", 503)
        elif qualifications is not None:
            raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "未绑定R6条件时不能传入额外资格帧", 503)
        if outcome is not None:
            from terralocal.server.gamedata.building_workshop_outcome import OutcomeCatalog

            if (type(outcome) is not OutcomeCatalog or outcome.workshop is not self.workshop
                    or outcome.staff is not self.staff or outcome.data_hash != self.staff.data_hash):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "指定副产物需要同版配方和干员来源", 503)
        buffs = self.staff.active_buffs(char_id, phase=phase, level=level, room_id="WORKSHOP")
        if bonus is not None:
            from terralocal.server.gamedata.building_workshop_bonus import BonusCatalog

            if (type(bonus) is not BonusCatalog or bonus.workshop is not self.workshop or bonus.staff is not self.staff
                    or bonus.data_hash != self.staff.data_hash):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "加工累计需要同版完整来源", 503)
        if original_cost is not None:
            from terralocal.server.gamedata.building_workshop_original_cost import OriginalCostCatalog

            if (type(original_cost) is not OriginalCostCatalog or original_cost.workshop is not self.workshop
                    or original_cost.staff is not self.staff or original_cost.data_hash != self.staff.data_hash):
                raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "原始心情概率条件需要同版技能与配方来源", 503)
        unit, cost, probability_bonus, free = self.staff.display_factor, Fraction(recipe.ap_cost), Fraction(0), False
        changes = []
        for buff in buffs:
            effect = self.supported.get(buff["buffId"])
            if effect is None and selection is not None and buff["buffId"] in selection.rules:
                picked = selection.quote(buff["buffId"], recipe.id)
                if not picked["selected"]:
                    continue
                effect = Skill((recipe.formula_type,), None, Fraction(0), "REDUCE", 1, None, False, False)
            if effect is None and family is not None and buff["buffId"] in family.rules:
                picked = family.quote(buff["buffId"], recipe.id)
                if not picked["selected"]:
                    continue
                effect = Skill((recipe.formula_type,), None, family.rules[buff["buffId"]].probability_bonus,
                    "NONE", 0, None, False, False)
            if effect is None and environment is not None and buff["buffId"] in environment.rules:
                picked = environment.quote(buff["buffId"], recipe.id, frame)
                if not picked["matching_recipe"]:
                    continue
                amount = picked["ap_reduction"] // unit
                effect = Skill((recipe.formula_type,), None, Fraction(**picked["probability_bonus"]),
                    "REDUCE" if amount else "NONE", amount, None, False, False)
            if effect is None and outcome is not None and buff["buffId"] in outcome.rules:
                effect = Skill(("F_EVOLVE",), None, Fraction(0), "NONE", 0, None, False, False)
            if effect is None and original_cost is not None and buff["buffId"] in original_cost.rules:
                picked = original_cost.quote(buff["buffId"], recipe.id)
                if not picked["selected"]:
                    continue
                effect = Skill(("F_EVOLVE",), None, original_cost.rules[buff["buffId"]].probability_bonus,
                    "NONE", 0, None, False, False)
            if effect is None and r6 is not None and buff["buffId"] in r6.rules:
                picked = r6_quotes[buff["buffId"]]
                effect = Skill(tuple(picked["formula_types"]), None, Fraction(**picked["probability_bonus"]),
                    "NONE", 0, None, False, False)
            if effect is None and bonus is not None and buff["buffId"] in bonus.rules:
                if char_id not in bonus.owners:
                    raise DomainError("BUILDING_WORKSHOP_SKILL_SOURCE_INVALID", "加工累计干员与专属计数来源不匹配", 503)
                effect = Skill(tuple(TYPES), None, Fraction(0), "NONE", 0, None, False, False)
            if effect is None:
                raise DomainError(
                    "BUILDING_WORKSHOP_SKILL_UNIMPLEMENTED", "当前加工技能含未实现的条件或历史规则", 501
                )
            if (
                recipe.formula_type not in effect.formula_types
                or effect.original_cost is not None
                and recipe.ap_cost != effect.original_cost * unit
            ):
                continue
            probability_bonus += effect.probability_bonus
            free = free or effect.gold_free
            if effect.cost_kind != "NONE" and (
                effect.threshold is None
                or effect.at_least
                and recipe.ap_cost >= effect.threshold * unit
                or not effect.at_least
                and recipe.ap_cost == effect.threshold * unit
            ):
                changes.append(effect)
        if len(changes) > 1:
            raise DomainError(
                "BUILDING_WORKSHOP_COST_COMPOSITION_UNVERIFIED", "多个瞬时心情修改的顺序尚未绑定", 501
            )
        if changes:
            effect = changes[0]
            if effect.cost_kind == "REDUCE":
                cost -= effect.cost_amount * unit
            elif effect.cost_kind == "DIVIDE":
                cost /= effect.cost_amount
            elif effect.cost_kind == "SET":
                cost = Fraction(effect.cost_amount * unit)
            elif effect.cost_kind == "ADD":
                cost += effect.cost_amount * unit
        if cost < 0:
            raise DomainError(
                "BUILDING_WORKSHOP_NEGATIVE_COST_UNVERIFIED", "修改后的负心情成本未绑定处理规则", 501
            )
        probability = min(Fraction(1), recipe.secondary_rate * (1 + probability_bonus))
        return Terms(
            cost, probability, 0 if free else recipe.gold_cost, tuple(buff["buffId"] for buff in buffs)
        )


def catalog(data):
    workshop = getattr(data, "building_workshop_catalog", None) if data is not None else None
    staff = getattr(data, "building_staff_catalog", None) if data is not None else None
    return WorkshopSkills(staff, workshop) if workshop is not None and staff is not None else None
