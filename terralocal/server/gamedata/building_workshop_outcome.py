"""Versioned exact T3 byproduct identities; original chance, pool ticket and quantity stay separate."""

import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-specified-outcome-v1"
TARGETS = {
    "workshop_formula_drop[020]": "聚酸酯组",
    "workshop_formula_drop[030]": "异铁组",
    "workshop_formula_drop[040]": "固源岩组",
}
TEXT = {key: "进驻加工站加工精英材料产出T3品质的副产品时，副产品必定为" + value for key, value in TARGETS.items()}
RARITIES = frozenset(f"TIER_{value}" for value in range(1, 7))
POLICY = {
    "scope": "realized-TIER_3-byproduct-only-from-F_EVOLVE",
    "target": "exact-complete-statement-and-unique-imported-material-name",
    "target_recipes": "bidirectional-item-buildingProductList-and-formula-output",
    "rolls": "unchanged-original-success-ticket-and-weighted-outcome-ticket",
    "quantity": "preserve-the-realized-original-outcome-count",
    "primary": "never-modified",
    "multiple_targets": "reject-before-roll-when-recipe-has-eligible-T3",
    "legacy_sources": "unchanged-explicit-outcome-consumer-required",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class OutcomeRule:
    id: str
    item_id: str


@dataclass(frozen=True, init=False)
class OutcomeCatalog:
    workshop: WorkshopCatalog
    staff: StaffCatalog
    rules: Mapping[str, OutcomeRule]
    qualities: Mapping[str, str]
    data_hash: str
    hash: str
    _definition: str

    def __init__(self, table, items, workshop, staff, *, data_hash):
        try:
            if workshop.data_hash != data_hash or staff.data_hash != data_hash:
                raise ValueError("指定副产物、配方和干员版本不匹配")
            present = sorted(TARGETS.keys() & table["buffs"].keys())
            if not present:
                raise ValueError("指定副产物目录没有已声明规则")
            rules, sources, targets, qualities, pools = {}, {}, {}, {}, {}
            for ident in present:
                raw = table["buffs"][ident]
                if (raw["buffId"] != ident or raw["roomType"] != "WORKSHOP" or raw["targets"] != ["F_EVOLVE"]
                        or plain(raw["description"]) != TEXT[ident]):
                    raise ValueError("指定副产物的完整语义或目标发生变化")
                found = [(key, value) for key, value in items.items() if value.get("name") == TARGETS[ident]]
                if len(found) != 1:
                    raise ValueError("指定副产物名称缺失或无法唯一绑定")
                item_id, item = found[0]
                if (type(item_id) is not str or not item_id or item["itemId"] != item_id
                        or item["itemType"] != "MATERIAL" or item["rarity"] != "TIER_3"):
                    raise ValueError("指定副产物必须为匹配身份的T3材料")
                references = item["buildingProductList"]
                if type(references) is not list:
                    raise ValueError("指定副产物需要明确生产引用")
                declared = []
                for value in references:
                    if type(value) is not dict or set(value) != {"roomType", "formulaId"}:
                        raise ValueError("指定副产物生产引用字段不匹配")
                    if value["roomType"] == "WORKSHOP":
                        recipe = workshop.recipe(value["formulaId"])
                        if recipe.output.item_id != item_id or recipe.formula_type != "F_EVOLVE":
                            raise ValueError("指定副产物生产引用指向其他物品或类别")
                        declared.append(recipe.id)
                actual = sorted(recipe.id for recipe in workshop.recipes.values() if recipe.output.item_id == item_id)
                if len(declared) != len(set(declared)) or sorted(declared) != actual:
                    raise ValueError("指定副产物的配方引用不一致")
                targets[item_id] = {"name": TARGETS[ident], "rarity": "TIER_3", "formula_ids": actual}
                rules[ident] = OutcomeRule(ident, item_id)
                sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            for recipe in workshop.recipes.values():
                entries = []
                for item_id, count, weight in recipe.secondary:
                    item = items[item_id]
                    if item["itemId"] != item_id or item["itemType"] != "MATERIAL" or item["rarity"] not in RARITIES:
                        raise ValueError("副产物池缺少匹配的物品品质")
                    qualities[item_id] = item["rarity"]
                    entries.append({"item_id": item_id, "count": count, "weight": weight, "rarity": item["rarity"]})
                pools[recipe.id] = entries
            definition = {
                "schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "staff_catalog_hash": staff.hash, "sources": sources, "targets": targets,
                "rules": {key: {"target_item_id": rule.item_id} for key, rule in rules.items()},
                "pool_qualities": pools, "policy": dict(POLICY),
            }
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for name, value in {
                "workshop": workshop, "staff": staff, "rules": MappingProxyType(rules),
                "qualities": MappingProxyType(qualities), "data_hash": data_hash,
                "hash": fingerprint(json.loads(encoded)), "_definition": encoded,
            }.items():
                object.__setattr__(self, name, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("指定副产物技能、目标物品或品质来源不完整") from error

    def definition(self):
        return json.loads(self._definition)

    def configuration(self, buff_ids, formula_id):
        if (type(buff_ids) not in (list, tuple) or any(type(value) is not str or value not in self.rules for value in buff_ids)
                or len(buff_ids) != len(set(buff_ids))):
            raise DomainError("BUILDING_WORKSHOP_OUTCOME_SOURCE_INVALID", "指定副产物需要唯一的已绑定技能列表", 503)
        recipe = self.workshop.recipe(formula_id)
        eligible = recipe.formula_type == "F_EVOLVE" and any(self.qualities[key] == "TIER_3" for key, _, _ in recipe.secondary)
        if eligible and len(buff_ids) > 1:
            raise DomainError("BUILDING_WORKSHOP_OUTCOME_COMPOSITION_UNVERIFIED", "多个指定副产物修改的组合尚未绑定", 501)
        return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "formula_id": recipe.id, "active_buff_ids": sorted(buff_ids), "has_eligible_outcome": eligible}

    def quote(self, buff_ids, formula_id, *, item_id, count):
        binding = self.configuration(buff_ids, formula_id)
        recipe = self.workshop.recipe(formula_id)
        if (type(item_id) is not str or type(count) is not int
                or not any(key == item_id and number == count for key, number, _ in recipe.secondary)):
            raise DomainError("BUILDING_WORKSHOP_OUTCOME_SOURCE_INVALID", "实际副产物必须来自原配方池及数量", 503)
        original = {"id": item_id, "type": "MATERIAL", "count": count}
        selected = bool(buff_ids) and recipe.formula_type == "F_EVOLVE" and self.qualities[item_id] == "TIER_3"
        result = {**original, "id": self.rules[buff_ids[0]].item_id} if selected else original.copy()
        return {**binding, "selected": selected, "original": original, "result": result}


def validate_table(table, characters, items, stages, *, data_hash="workshop-outcome-validation-only"):
    if type(table) is not dict or not TARGETS.keys() & table.get("buffs", {}).keys():
        return None
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return OutcomeCatalog(table, items, workshop, StaffCatalog(table, characters, data_hash=data_hash), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not TARGETS.keys() & table.get("buffs", {}).keys():
        return None
    return OutcomeCatalog(table, data.items, data.building_workshop_catalog, data.building_staff_catalog,
        data_hash=data.manifest["hash"])
