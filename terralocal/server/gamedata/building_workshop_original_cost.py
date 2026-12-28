"""Exact original-recipe-cost probability, separate from all previously saved skill identities."""

import json
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-original-cost-probability-v1"
RULE = "workshop_formula_rub[000]"
TEXT = "进驻加工站加工原始心情消耗为2的精英材料时，副产品的产出概率额外提升40%"
POLICY = {
    "scope": "original-two-display-AP-F_EVOLVE-relative-probability-only",
    "cost_condition": "unmodified-matched-recipe-apCost",
    "bonus": "add-to-existing-relative-probability-before-multiplying-base-rate",
    "wallet-AP-primary-secondary": "no-direct-modification",
    "legacy_sources": "unchanged-explicit-original-cost-consumer-required",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class OriginalCostRule:
    original_units: int = 2
    probability_bonus: Fraction = Fraction(2, 5)


@dataclass(frozen=True, init=False)
class OriginalCostCatalog:
    workshop: WorkshopCatalog
    staff: StaffCatalog
    rules: Mapping[str, OriginalCostRule]
    data_hash: str
    display_factor: int
    hash: str
    _definition: str

    def __init__(self, table, workshop, staff, *, data_hash):
        try:
            raw = table["buffs"][RULE]
            if workshop.data_hash != data_hash or staff.data_hash != data_hash:
                raise ValueError("原始心情条件、配方和干员版本不匹配")
            if (raw["buffId"] != RULE or raw["roomType"] != "WORKSHOP" or raw["targets"] != ["F_EVOLVE"]
                    or plain(raw["description"]) != TEXT):
                raise ValueError("原始心情概率条件的完整语义发生变化")
            definition = {"schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "staff_catalog_hash": staff.hash, "display_factor": staff.display_factor,
                "sources": {RULE: {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}},
                "rules": {RULE: {"original_units": 2, "formula_types": ["F_EVOLVE"],
                    "probability_bonus": {"numerator": 2, "denominator": 5}}}, "policy": dict(POLICY)}
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for key, value in {"workshop": workshop, "staff": staff, "data_hash": data_hash,
                "display_factor": staff.display_factor, "rules": MappingProxyType({RULE: OriginalCostRule()}),
                "hash": fingerprint(json.loads(encoded)), "_definition": encoded}.items():
                object.__setattr__(self, key, value)
        except (DomainError, KeyError, TypeError, AttributeError) as error:
            raise ValueError("原始心情概率来源不完整") from error

    def definition(self):
        return json.loads(self._definition)

    def quote(self, buff_id, formula_id):
        if type(buff_id) is not str or buff_id not in self.rules:
            raise DomainError("BUILDING_WORKSHOP_ORIGINAL_COST_SOURCE_INVALID", "原始心情条件需要已声明的同版技能", 503)
        recipe = self.workshop.recipe(formula_id)
        selected = recipe.formula_type == "F_EVOLVE" and recipe.ap_cost == 2 * self.display_factor
        return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "formula_id": recipe.id, "formula_type": recipe.formula_type,
            "original_ap_cost": recipe.ap_cost, "selected": selected,
            "probability_bonus": {"numerator": 2, "denominator": 5} if selected else {"numerator": 0, "denominator": 1}}


def validate_table(table, characters, items, stages, *, data_hash="workshop-original-cost-validation-only"):
    if type(table) is not dict or RULE not in table.get("buffs", {}):
        return None
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return OriginalCostCatalog(table, workshop, StaffCatalog(table, characters, data_hash=data_hash), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if RULE not in table.get("buffs", {}):
        return None
    return OriginalCostCatalog(table, data.building_workshop_catalog, data.building_staff_catalog, data_hash=data.manifest["hash"])
