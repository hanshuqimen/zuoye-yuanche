"""Furniture decomposition inputs, independent of physical DIY and material recipes."""

import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-decomposition-inputs-v1"
DECLARED = {
    "canBeDestroy", "processedProductId", "processedProductCount",
    "processedByProductPercentage", "processedByProductGroup",
}
KNOWN_FIELDS = {
    "canBeDestroy", "category", "comfort", "depth", "description", "enableRoomType", "enableRotate",
    "groupId", "height", "iconId", "id", "interactType", "isOnly", "location", "musicId", "name",
    "obtainApproach", "processedByProductGroup", "processedByProductPercentage", "processedProductCount",
    "processedProductId", "quantity", "rarity", "sortId", "subType", "themeId", "type", "usage",
    "validOnRotate", "width",
}
POLICY = {
    "eligibility": "explicit-canBeDestroy",
    "payout": "matched-imported-furniture-product-and-count",
    "inventory": "gross-owned-minus-current-physical-diy-reservations",
    "keep_one": "client-selected-times-no-request-flag",
    "cost": "furniture-only-no-gold-or-instant-worker-ap",
    "byproducts": "nonzero-or-nonempty-declarations-unavailable",
    "legacy_dorm": "requires-an-explicit-bound-physical-layout",
    "native_consumption_verified": False,
}


def _int(value, low=0, high=2_147_483_647):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("家具分解目录需要明确的范围内整数")
    return value


def _text(value):
    if type(value) is not str or not 1 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("家具分解标识不是明确的有界字符串")
    return value


@dataclass(frozen=True)
class FurnitureRecipe:
    id: str
    allowed: bool
    product_id: str
    product_count: int
    supported: bool


@dataclass(frozen=True, init=False)
class DecompositionCatalog:
    data_hash: str
    recipes: Mapping[str, FurnitureRecipe]
    hash: str
    _definition: str

    def __init__(self, table, items, *, data_hash):
        try:
            _text(data_hash)
            room = table["rooms"]["WORKSHOP"]
            if (
                room["id"] != "WORKSHOP" or type(room["maxCount"]) is not int
                or room["maxCount"] != 1 or type(room["phases"]) is not list or not room["phases"]
            ):
                raise ValueError("家具分解缺少唯一加工站或设施阶段")
            furniture = table["customData"]["furnitures"]
            if type(furniture) is not dict or not 1 <= len(furniture) <= 65536:
                raise ValueError("家具分解不是明确的有界目录")
            recipes, definitions = {}, {}
            for ident, raw in furniture.items():
                if (
                    type(raw) is not dict or not DECLARED | {"id"} <= raw.keys()
                    or not raw.keys() <= KNOWN_FIELDS or _text(ident) != raw["id"]
                    or type(raw["canBeDestroy"]) is not bool
                    or ident in items and items[ident]["itemType"] != "FURN"
                ):
                    raise ValueError("家具分解字段、资格或物品存储类型不匹配")
                product = _text(raw["processedProductId"])
                if items[product]["itemType"] != "MATERIAL":
                    raise ValueError("家具分解产物不是匹配的材料物品")
                count = _int(raw["processedProductCount"])
                rate = _int(raw["processedByProductPercentage"])
                group = raw["processedByProductGroup"]
                if type(group) is not list:
                    raise ValueError("家具分解副产物声明不是明确列表")
                # No outcome is invented for a future version declaring byproducts.
                supported = raw["canBeDestroy"] and count > 0 and rate == 0 and group == []
                recipes[ident] = FurnitureRecipe(ident, raw["canBeDestroy"], product, count, supported)
                definitions[ident] = {key: raw[key] for key in sorted(DECLARED | {"id"})}
            definition = {
                "schema": SCHEMA, "data_hash": data_hash, "furnitures": definitions,
                "room_phases": room["phases"], "policy": POLICY,
            }
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            object.__setattr__(self, "data_hash", data_hash)
            object.__setattr__(self, "recipes", MappingProxyType(recipes))
            object.__setattr__(self, "hash", fingerprint(json.loads(encoded)))
            object.__setattr__(self, "_definition", encoded)
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError("家具分解目录、房间或产物引用不完整") from error

    def recipe(self, ident):
        if type(ident) is not str or ident not in self.recipes:
            raise DomainError("BUILDING_DECOMPOSITION_FURNITURE_UNKNOWN", "当前版本没有该家具", 404)
        return self.recipes[ident]

    def definition(self):
        return json.loads(self._definition)


def validate_table(table, items, *, data_hash="decomposition-validation-only"):
    if type(table) is not dict:
        return None
    furniture = table.get("customData", {}).get("furnitures", {})
    if type(furniture) is not dict:
        raise ValueError("家具分解目录不是对象")
    if not any(type(raw) is dict and DECLARED & raw.keys() for raw in furniture.values()):
        return None  # Preserve older datasets that never declared decomposition.
    return DecompositionCatalog(table, items, data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    return validate_table(data.table("building_data"), data.items, data_hash=data.manifest["hash"])
