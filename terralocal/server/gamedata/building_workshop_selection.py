"""Independent specified-material inputs; not an enabled instant/AP consumer."""

import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-material-selection-v1"
REGISTERED = {
    "workshop_formula_cost5[000]": ("晶体元件", "晶体电路", "晶体电子单元"),
    "workshop_formula_cost5[100]": ("异铁组",),
}
TEXT = {
    "workshop_formula_cost5[000]": "进驻加工站加工晶体类材料时，全部心情消耗-1",
    "workshop_formula_cost5[100]": "进驻加工站加工异铁组材料时，心情消耗为2的配方全部-1心情消耗",
}
POLICY = {
    "scope": "matched-specified-material-source-only",
    "members": "explicit-semantic-material-names-with-unique-imported-identities",
    "recipes": "exact-output-and-item-buildingProductList-bidirectional-match",
    "noncraftable_members": "retain-empty-explicit-source-without-inventing-recipe",
    "original_cost_condition": "before-any-instant-modification",
    "unlock": "room-and-stage-eligibility-remain-separate-required-checks",
    "existing_fixed_catalog": "unchanged-no-v8-activation",
    "zero-tired-insufficient-overload": "not-implemented-by-source-selection",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class SelectionRule:
    id: str
    item_ids: tuple[str, ...]
    formula_ids: tuple[str, ...]
    original_units: int | None


@dataclass(frozen=True, init=False)
class SelectionCatalog:
    workshop: WorkshopCatalog
    rules: Mapping[str, SelectionRule]
    data_hash: str
    display_factor: int
    hash: str
    _definition: str

    def __init__(self, table, items, workshop, *, data_hash):
        try:
            if workshop.data_hash != data_hash:
                raise ValueError("指定材料技能与加工配方的数据版本不匹配")
            unit = table["manpowerDisplayFactor"]
            if type(unit) is not int or not 1 <= unit <= 2_000_000_000:
                raise ValueError("指定材料加工缺少明确心情显示单位")
            buffs = table["buffs"]
            present = sorted(REGISTERED.keys() & buffs.keys())
            if not present:
                raise ValueError("指定材料目录没有已声明的匹配规则")
            rules, members, sources = {}, {}, {}
            for ident in present:
                raw = buffs[ident]
                if (
                    raw["buffId"] != ident or raw["roomType"] != "WORKSHOP"
                    or raw["targets"] != ["F_EVOLVE"] or plain(raw["description"]) != TEXT[ident]
                ):
                    raise ValueError("指定材料技能的目标或完整语义发生变化")
                item_ids, formula_ids = [], []
                for name in REGISTERED[ident]:
                    found = [(key, item) for key, item in items.items() if item.get("name") == name]
                    if len(found) != 1:
                        raise ValueError("指定材料名称缺失或无法唯一绑定物品")
                    item_id, item = found[0]
                    if type(item_id) is not str or not item_id or item["itemId"] != item_id or item["itemType"] != "MATERIAL":
                        raise ValueError("指定材料物品身份或类型不匹配")
                    references = item["buildingProductList"]
                    if type(references) is not list:
                        raise ValueError("指定材料缺少明确的生产引用列表")
                    declared = []
                    for value in references:
                        if type(value) is not dict or set(value) != {"roomType", "formulaId"}:
                            raise ValueError("指定材料生产引用字段不匹配")
                        if value["roomType"] == "WORKSHOP":
                            recipe = workshop.recipe(value["formulaId"])
                            if recipe.output.item_id != item_id or recipe.formula_type != "F_EVOLVE":
                                raise ValueError("指定材料生产引用指向其他物品或类别")
                            declared.append(recipe.id)
                    actual = sorted(recipe.id for recipe in workshop.recipes.values() if recipe.output.item_id == item_id)
                    if len(set(declared)) != len(declared) or sorted(declared) != actual:
                        raise ValueError("物品与加工配方的双向引用不一致")
                    if any(workshop.recipe(key).ap_cost < unit for key in actual):
                        raise ValueError("指定材料减少量超过原始成本，需要新的处理规则")
                    members[item_id] = {"name": name, "formula_ids": actual}
                    item_ids.append(item_id)
                    formula_ids.extend(actual)
                rules[ident] = SelectionRule(
                    ident, tuple(sorted(item_ids)), tuple(sorted(formula_ids)),
                    2 if ident == "workshop_formula_cost5[100]" else None,
                )
                sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            definition = {
                "schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "display_factor": unit, "sources": sources, "members": members,
                "rules": {key: {"item_ids": list(value.item_ids), "formula_ids": list(value.formula_ids),
                    "original_units": value.original_units, "reduction_units": 1} for key, value in rules.items()},
                "policy": dict(POLICY),
            }
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for name, value in {
                "workshop": workshop, "rules": MappingProxyType(rules), "data_hash": data_hash,
                "display_factor": unit, "hash": fingerprint(json.loads(encoded)), "_definition": encoded,
            }.items():
                object.__setattr__(self, name, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("指定材料加工技能、物品或配方引用不完整") from error

    def definition(self):
        return json.loads(self._definition)

    def quote(self, buff_id, formula_id):
        """Pure selection/cost only; no worker, room, stage, AP or wallet mutation."""
        if type(buff_id) is not str or buff_id not in self.rules:
            raise DomainError("BUILDING_WORKSHOP_SELECTION_UNKNOWN", "该指定材料规则未绑定当前版本", 404)
        recipe, rule = self.workshop.recipe(formula_id), self.rules[buff_id]
        selected = recipe.id in rule.formula_ids and (
            rule.original_units is None or recipe.ap_cost == rule.original_units * self.display_factor
        )
        return {
            "schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "formula_id": formula_id, "selected": selected,
            "original_ap_cost": recipe.ap_cost,
            "reduction": self.display_factor if selected else 0,
            "ap_cost": recipe.ap_cost - (self.display_factor if selected else 0),
        }


def validate_table(table, items, stages, *, data_hash="workshop-selection-validation-only"):
    if type(table) is not dict or not REGISTERED.keys() & table.get("buffs", {}).keys():
        return None
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return SelectionCatalog(table, items, workshop, data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not REGISTERED.keys() & table.get("buffs", {}).keys():
        return None
    return SelectionCatalog(table, data.items, data.building_workshop_catalog, data_hash=data.manifest["hash"])
