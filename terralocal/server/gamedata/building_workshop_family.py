"""Versioned material-family probability inputs, independent of saved fixed skills."""

import json
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-material-probability-v1"
REGISTERED = {
    "workshop_formula_device[000]": ("破损装置", "装置", "全新装置", "改量装置"),
    "workshop_formula_device[020]": ("异铁碎片", "异铁", "异铁组", "异铁块"),
    "workshop_formula_device[021]": ("异铁组",),
    "workshop_formula_device[030]": ("酯原料", "聚酸酯", "聚酸酯组", "聚酸酯块"),
    "workshop_formula_device[050]": ("源岩", "固源岩", "固源岩组", "提纯源岩"),
    "workshop_formula_device[060]": ("双酮", "酮凝集", "酮凝集组", "酮阵列"),
    "workshop_formula_device[070]": ("晶体元件", "晶体电路", "晶体电子单元"),
    "workshop_formula_device[111]": ("炽合金块",),
}
TEXT = {
    "workshop_formula_device[000]": "进驻加工站加工装置类材料时，副产品的产出概率提升90%",
    "workshop_formula_device[020]": "进驻加工站加工异铁类材料时，副产品的产出概率提升90%",
    "workshop_formula_device[021]": "进驻加工站加工异铁组材料时，副产品的产出概率提升90%",
    "workshop_formula_device[030]": "进驻加工站加工聚酸酯类材料时，副产品的产出概率提升90%",
    "workshop_formula_device[050]": "进驻加工站加工源岩类材料时，副产品的产出概率提升90%",
    "workshop_formula_device[060]": "进驻加工站加工酮凝集类材料时，副产品的产出概率提升80%",
    "workshop_formula_device[070]": "进驻加工站加工晶体类材料时，副产品的产出概率提升80%",
    "workshop_formula_device[111]": "进驻加工站加工炽合金块材料时，副产品的产出概率提升100%",
}
BONUSES = {key: Fraction(4, 5) if key in {"workshop_formula_device[060]", "workshop_formula_device[070]"}
    else Fraction(1) if key == "workshop_formula_device[111]" else Fraction(9, 10) for key in REGISTERED}
POLICY = {
    "scope": "matched-material-probability-source",
    "members": "explicit-semantic-names-with-unique-imported-identities-no-id-prefix",
    "recipes": "exact-output-and-item-buildingProductList-bidirectional-match",
    "noncraftable_members": "explicit-empty-reference-without-invented-formulas",
    "probability": "relative-bonus-added-to-other-supported-bonuses-before-base-multiply-and-cap-one",
    "unlock": "room-stage-and-worker-qualification-remain-separate",
    "legacy_inputs": "unchanged-require-explicit-family-consumer-version",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class FamilyRule:
    id: str
    item_ids: tuple[str, ...]
    formula_ids: tuple[str, ...]
    probability_bonus: Fraction


@dataclass(frozen=True, init=False)
class FamilyCatalog:
    workshop: WorkshopCatalog
    rules: Mapping[str, FamilyRule]
    data_hash: str
    display_factor: int
    hash: str
    _definition: str

    def __init__(self, table, items, workshop, *, data_hash):
        try:
            if workshop.data_hash != data_hash:
                raise ValueError("材料概率技能与加工配方版本不匹配")
            unit, buffs = table["manpowerDisplayFactor"], table["buffs"]
            if type(unit) is not int or not 1 <= unit <= 2_000_000_000:
                raise ValueError("材料概率技能缺少明确心情单位")
            present = sorted(REGISTERED.keys() & buffs.keys())
            if not present:
                raise ValueError("材料概率目录没有已声明规则")
            rules, members, sources = {}, {}, {}
            for ident in present:
                raw = buffs[ident]
                if (raw["buffId"] != ident or raw["roomType"] != "WORKSHOP"
                        or raw["targets"] != ["F_EVOLVE"] or plain(raw["description"]) != TEXT[ident]):
                    raise ValueError("材料概率技能的目标或完整语义发生变化")
                item_ids, formula_ids = [], []
                for name in REGISTERED[ident]:
                    found = [(key, value) for key, value in items.items() if value.get("name") == name]
                    if len(found) != 1:
                        raise ValueError("材料名称缺失或无法唯一绑定")
                    item_id, item = found[0]
                    if (type(item_id) is not str or not item_id or item["itemId"] != item_id
                            or item["itemType"] != "MATERIAL"):
                        raise ValueError("材料物品身份或类型不匹配")
                    references = item["buildingProductList"]
                    if type(references) is not list:
                        raise ValueError("材料生产引用必须明确提供列表")
                    declared = []
                    for value in references:
                        if type(value) is not dict or set(value) != {"roomType", "formulaId"}:
                            raise ValueError("材料生产引用字段不匹配")
                        if value["roomType"] == "WORKSHOP":
                            recipe = workshop.recipe(value["formulaId"])
                            if recipe.output.item_id != item_id or recipe.formula_type != "F_EVOLVE":
                                raise ValueError("材料生产引用指向其他物品或类别")
                            declared.append(recipe.id)
                    actual = sorted(recipe.id for recipe in workshop.recipes.values() if recipe.output.item_id == item_id)
                    if len(declared) != len(set(declared)) or sorted(declared) != actual:
                        raise ValueError("材料与加工配方的双向引用不一致")
                    members[item_id] = {"name": name, "formula_ids": actual}
                    item_ids.append(item_id)
                    formula_ids.extend(actual)
                rules[ident] = FamilyRule(ident, tuple(sorted(item_ids)), tuple(sorted(formula_ids)), BONUSES[ident])
                sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            definition = {
                "schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "display_factor": unit, "policy": dict(POLICY), "sources": sources, "members": members,
                "rules": {key: {"item_ids": list(rule.item_ids), "formula_ids": list(rule.formula_ids),
                    "probability_bonus": {"numerator": rule.probability_bonus.numerator,
                        "denominator": rule.probability_bonus.denominator}} for key, rule in rules.items()},
            }
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for name, value in {
                "workshop": workshop, "rules": MappingProxyType(rules), "data_hash": data_hash,
                "display_factor": unit, "hash": fingerprint(json.loads(encoded)), "_definition": encoded,
            }.items():
                object.__setattr__(self, name, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("材料概率技能、物品或配方引用不完整") from error

    def definition(self):
        return json.loads(self._definition)

    def quote(self, buff_id, formula_id):
        if type(buff_id) is not str or buff_id not in self.rules:
            raise DomainError("BUILDING_WORKSHOP_FAMILY_UNKNOWN", "材料概率规则未绑定当前版本", 404)
        recipe, rule = self.workshop.recipe(formula_id), self.rules[buff_id]
        selected = recipe.id in rule.formula_ids
        bonus = rule.probability_bonus if selected else Fraction(0)
        probability = min(Fraction(1), recipe.secondary_rate * (1 + bonus))
        return {
            "schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "formula_id": formula_id, "selected": selected,
            "probability_bonus": {"numerator": bonus.numerator, "denominator": bonus.denominator},
            "probability": {"numerator": probability.numerator, "denominator": probability.denominator},
        }


def validate_table(table, items, stages, *, data_hash="workshop-family-validation-only"):
    if type(table) is not dict or not REGISTERED.keys() & table.get("buffs", {}).keys():
        return None
    return FamilyCatalog(table, items, WorkshopCatalog(table, items, stages, data_hash=data_hash), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not REGISTERED.keys() & table.get("buffs", {}).keys():
        return None
    return FamilyCatalog(table, data.items, data.building_workshop_catalog, data_hash=data.manifest["hash"])
