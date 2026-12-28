"""Exact instant workshop conditions from the same versioned full morale frame."""

import json
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import TYPES, WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-environment-v1"
TEXT = {
    "workshop_formula_cost&dorm[000]": "进驻加工站加工精英材料时，宿舍内每有10名心情12以下的干员时，心情消耗为4的配方心情消耗全部-1",
    "workshop_formula_dorm[000]": "进驻加工站加工精英材料时，宿舍内每有1名心情4以下的干员，副产品的产出概率提升5%",
    "workshop_formula_dorm[001]": "进驻加工站加工精英材料时，宿舍内每有1名心情20以下的干员，副产品的产出概率提升5%",
    "workshop_formula_dorm[002]": "进驻加工站加工精英材料时，宿舍内每有1名心情12以下的干员，副产品的产出概率提升5%",
    "workshop_proc_probability&ext[001]": "进驻加工站加工任意类材料时，副产品的产出概率提升50%；如果白铁进驻在宿舍，则额外提升10%",
}
DORM_TEXT = {
    "dorm_rec_oneself2[000]": "进驻宿舍时，自身心情每小时恢复+0.7；如果该宿舍内有其他干员，则每人额外为自身心情每小时恢复+0.05",
}
REGISTERED = frozenset(TEXT) | frozenset(DORM_TEXT)
POLICY = {
    "scope": "instant-exact-dorm-occupancy-and-ap-from-bound-processing-frame",
    "threshold": "inclusive-display-units-without-flooring-or-wire-rounding",
    "cost_groups": "floor-eligible-dorm-worker-count-divided-by-ten",
    "recipe_cost_condition": "unmodified-recipe-cost",
    "companion": "unique-full-character-name-in-imported-data-and-current-dorm-slot",
    "no_frame": "reject-no-default-or-current-state-substitution-during-replay",
    "timing": "same-instant-for-whole-batch-no-duration-added",
    "legacy_sources": "unchanged-explicit-environment-consumer-required",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class EnvironmentRule:
    id: str
    threshold_units: int | None
    group_size: int
    base_probability_bonus: Fraction
    group_probability_bonus: Fraction
    original_cost_units: int | None
    group_reduction_units: int
    companion_id: str | None
    formula_types: tuple[str, ...]

    def definition(self):
        return {
            **{key: getattr(self, key) for key in ("threshold_units", "group_size", "original_cost_units",
                "group_reduction_units", "companion_id")},
            "formula_types": list(self.formula_types),
            **{key: {"numerator": getattr(self, key).numerator, "denominator": getattr(self, key).denominator}
                for key in ("base_probability_bonus", "group_probability_bonus")},
        }


@dataclass(frozen=True)
class DormRecoveryRule:
    base_hourly: Fraction
    per_other_hourly: Fraction

    def definition(self):
        return {key: {"numerator": getattr(self, key).numerator, "denominator": getattr(self, key).denominator}
            for key in ("base_hourly", "per_other_hourly")}


@dataclass(frozen=True, init=False)
class EnvironmentCatalog:
    workshop: WorkshopCatalog
    staff: StaffCatalog
    morale_rules: MoraleRules
    rules: Mapping[str, EnvironmentRule]
    dorm_rules: Mapping[str, DormRecoveryRule]
    data_hash: str
    display_factor: int
    hash: str
    _definition: str

    def __init__(self, table, characters, workshop, staff, morale_rules, *, data_hash):
        try:
            if (workshop.data_hash != data_hash or staff.data_hash != data_hash or morale_rules.data_hash != data_hash
                    or staff.display_factor != morale_rules.display_factor
                    or MoraleRules(table, staff).hash != morale_rules.hash):
                raise ValueError("宿舍加工条件、配方、干员和心情来源不匹配")
            buffs = table["buffs"]
            present = sorted(TEXT.keys() & buffs.keys())
            present_dorm = sorted(DORM_TEXT.keys() & buffs.keys())
            if not present and not present_dorm:
                raise ValueError("当前来源没有已声明的宿舍加工条件")
            companion = None
            if "workshop_proc_probability&ext[001]" in present:
                found = [key for key, value in characters.items() if value.get("name") == "白铁"]
                if len(found) != 1 or found[0] not in staff.characters:
                    raise ValueError("白铁名称缺失、歧义或没有匹配的基建身份")
                companion = found[0]
            rules, sources, dorm_rules, dorm_sources = {}, {}, {}, {}
            for ident in present:
                raw = buffs[ident]
                kinds = tuple(sorted(TYPES)) if ident == "workshop_proc_probability&ext[001]" else ("F_EVOLVE",)
                if (raw["buffId"] != ident or raw["roomType"] != "WORKSHOP"
                        or set(raw["targets"]) != set(kinds) or len(raw["targets"]) != len(kinds)
                        or plain(raw["description"]) != TEXT[ident]):
                    raise ValueError("宿舍加工条件的完整语义或目标发生变化")
                if ident == "workshop_formula_cost&dorm[000]":
                    rule = EnvironmentRule(ident, 12, 10, Fraction(0), Fraction(0), 4, 1, None, kinds)
                elif ident == "workshop_proc_probability&ext[001]":
                    rule = EnvironmentRule(ident, None, 1, Fraction(1, 2), Fraction(1, 10), None, 0, companion, kinds)
                else:
                    threshold = {"workshop_formula_dorm[000]": 4, "workshop_formula_dorm[001]": 20,
                        "workshop_formula_dorm[002]": 12}[ident]
                    rule = EnvironmentRule(ident, threshold, 1, Fraction(0), Fraction(1, 20), None, 0, None, kinds)
                rules[ident] = rule
                sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            for ident in present_dorm:
                raw = buffs[ident]
                if (raw["buffId"] != ident or raw["roomType"] != "DORMITORY" or raw["targets"] != []
                        or plain(raw["description"]) != DORM_TEXT[ident]):
                    raise ValueError("同宿舍人数恢复技能的完整语义或目标发生变化")
                dorm_rules[ident] = DormRecoveryRule(Fraction(7, 10), Fraction(1, 20))
                dorm_sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            definition = {
                "schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "staff_catalog_hash": staff.hash, "morale_rules_hash": morale_rules.hash,
                "display_factor": staff.display_factor, "sources": sources,
                "rules": {key: rule.definition() for key, rule in rules.items()}, "policy": dict(POLICY),
            }
            if dorm_rules:
                definition.update(dorm_sources=dorm_sources,
                    dorm_rules={key: rule.definition() for key, rule in dorm_rules.items()},
                    dorm_policy="base-plus-other-workers-in-same-dorm-only-without-ap-condition")
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for name, value in {
                "workshop": workshop, "staff": staff, "morale_rules": morale_rules, "rules": MappingProxyType(rules),
                "dorm_rules": MappingProxyType(dorm_rules),
                "data_hash": data_hash, "display_factor": staff.display_factor,
                "hash": fingerprint(json.loads(encoded)), "_definition": encoded,
            }.items():
                object.__setattr__(self, name, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("宿舍加工条件需要完整同版配方、干员和心情来源") from error

    def definition(self):
        return json.loads(self._definition)

    def quote(self, buff_id, formula_id, frame):
        if type(buff_id) is not str or buff_id not in self.rules:
            raise DomainError("BUILDING_WORKSHOP_ENVIRONMENT_UNKNOWN", "该宿舍加工条件未绑定当前版本", 404)
        recipe, rule = self.workshop.recipe(formula_id), self.rules[buff_id]
        current = morale.normalise(self.morale_rules, frame)
        dorm = [(ident, worker) for ident, worker in current["workers"].items()
            if worker["slot_id"] and current["rooms"][worker["slot_id"]]["kind"] == "DORMITORY"]
        if rule.companion_id is not None:
            eligible = [ident for ident, worker in dorm if worker["char_id"] == rule.companion_id]
            groups = int(bool(eligible))
        else:
            eligible = [ident for ident, worker in dorm if worker["ap"] <= rule.threshold_units * self.display_factor]
            groups = len(eligible) // rule.group_size
        matches = recipe.formula_type in rule.formula_types and (
            rule.original_cost_units is None or recipe.ap_cost == rule.original_cost_units * self.display_factor)
        bonus = rule.base_probability_bonus + groups * rule.group_probability_bonus if matches else Fraction(0)
        reduction = groups * rule.group_reduction_units * self.display_factor if matches else 0
        return {
            "schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "formula_id": formula_id, "matching_recipe": matches,
            "eligible_worker_ids": sorted(eligible, key=int), "groups": groups,
            "probability_bonus": {"numerator": bonus.numerator, "denominator": bonus.denominator},
            "ap_reduction": reduction,
        }

    def dorm_quote(self, buff_id, worker_id, frame):
        if type(buff_id) is not str or buff_id not in self.dorm_rules:
            raise DomainError("BUILDING_DORM_ENVIRONMENT_UNKNOWN", "同宿舍人数恢复规则未绑定当前版本", 404)
        current = morale.normalise(self.morale_rules, frame)
        worker = current["workers"].get(worker_id) if type(worker_id) is str else None
        if worker is None or not worker["slot_id"] or current["rooms"][worker["slot_id"]]["kind"] != "DORMITORY":
            raise DomainError("BUILDING_DORM_ENVIRONMENT_INPUT", "人数恢复需要明确的当前宿舍干员", 409)
        others = sorted((ident for ident, value in current["workers"].items()
            if ident != worker_id and value["slot_id"] == worker["slot_id"]), key=int)
        rule = self.dorm_rules[buff_id]
        bonus = rule.base_hourly + rule.per_other_hourly * len(others)
        return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "worker_id": worker_id, "slot_id": worker["slot_id"], "other_worker_ids": others,
            "hourly_bonus": {"numerator": bonus.numerator, "denominator": bonus.denominator}}


def validate_table(table, characters, items, stages, *, data_hash="workshop-environment-validation-only"):
    if type(table) is not dict or not REGISTERED & table.get("buffs", {}).keys():
        return None
    staff = StaffCatalog(table, characters, data_hash=data_hash)
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return EnvironmentCatalog(table, characters, workshop, staff, MoraleRules(table, staff), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not REGISTERED & table.get("buffs", {}).keys():
        return None
    return EnvironmentCatalog(table, data.characters, data.building_workshop_catalog, data.building_staff_catalog,
        data.building_morale_rules, data_hash=data.manifest["hash"])
