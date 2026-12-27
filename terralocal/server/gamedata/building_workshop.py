"""Immutable, version-bound material recipes; furniture has a separate route."""

import json
import math
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import Material
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-material-inputs-v1"
KEYS = {
    "apCost",
    "buffType",
    "costs",
    "count",
    "extraOutcomeGroup",
    "extraOutcomeRate",
    "formulaId",
    "formulaType",
    "goldCost",
    "itemId",
    "rarity",
    "requireRooms",
    "requireStages",
    "sortId",
}
TYPES = {"F_BUILDING": "W_BUILDING", "F_EVOLVE": "W_EVOLVE", "F_SKILL": "W_SKILL", "F_ASC": "W_ASC"}
POLICY = {
    "scope": "material-recipes",
    "room_eligibility": "completed-current-facilities",
    "stage_rank": "saved-clear-stars-at-least-declared-rank",
    "without_worker": "no-ap-cost-no-secondary-output",
    "staffed_processing": "separate-ap-and-skill-consumer-required",
    "furniture": "separate-request-and-source",
    "native_consumption_verified": False,
}


def _int(value, low=0, high=2_147_483_647):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("加工站输入需要范围内的明确整数")
    return value


def _text(value):
    if type(value) is not str or not 1 <= len(value) <= 128 or "\x00" in value:
        raise ValueError("加工站标识不是明确的有界字符串")
    return value


def _material(items, ident, count, expected=None):
    item = items[_text(ident)]
    if item["itemType"] != "MATERIAL" or expected is not None and item["itemType"] != expected:
        raise ValueError("加工材料类型与实际物品定义不匹配")
    return Material(ident, item["itemType"], _int(count, 1))


@dataclass(frozen=True)
class Recipe:
    id: str
    formula_type: str
    buff_type: str
    output: Material
    costs: tuple[Material, ...]
    gold_cost: int
    ap_cost: int
    room_requirements: tuple[tuple[str, int, int], ...]
    stage_requirements: tuple[tuple[str, int], ...]
    secondary_rate: Fraction
    secondary: tuple[tuple[str, int, int], ...]


@dataclass(frozen=True, init=False)
class WorkshopCatalog:
    data_hash: str
    recipes: Mapping[str, Recipe]
    hash: str
    _definition: str

    def __init__(self, table, items, stages, *, data_hash):
        try:
            _text(data_hash)
            room = table["rooms"]["WORKSHOP"]
            phases = table["workshopData"]["phases"]
            if (
                room["id"] != "WORKSHOP"
                or type(room["maxCount"]) is not int
                or room["maxCount"] != 1
                or type(phases) is not list
                or not phases
                or len(phases) != len(room["phases"])
            ):
                raise ValueError("加工站唯一房间与设施阶段不匹配")
            for phase, facility in zip(phases, room["phases"], strict=True):
                value = phase["manpowerFactor"]
                if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 100:
                    raise ValueError("加工站设施心情系数不匹配")
                _int(facility["maxStationedNum"], 1, 128)
            if items["4001"]["itemType"] != "GOLD":
                raise ValueError("加工站缺少匹配龙门币定义")
            definitions = table["workshopFormulas"]
            if type(definitions) is not dict or not 1 <= len(definitions) <= 16384:
                raise ValueError("加工配方不是明确的有界目录")
            recipes = {}
            for ident, raw in definitions.items():
                if (
                    type(raw) is not dict
                    or set(raw) != KEYS
                    or _text(ident) != raw["formulaId"]
                    or raw["formulaType"] not in TYPES
                    or raw["buffType"] != TYPES[raw["formulaType"]]
                ):
                    raise ValueError("加工配方字段、标识或类型不匹配")
                _int(raw["rarity"], 0, 32)
                _int(raw["sortId"])
                output = _material(items, raw["itemId"], raw["count"])
                if type(raw["costs"]) is not list or not raw["costs"]:
                    raise ValueError("加工配方缺少明确原料")
                costs = []
                for value in raw["costs"]:
                    if (
                        type(value) is not dict
                        or set(value) != {"id", "type", "count"}
                        or value["type"] != "MATERIAL"
                    ):
                        raise ValueError("加工原料字段不匹配")
                    costs.append(_material(items, value["id"], value["count"], value["type"]))
                if len({value.item_id for value in costs}) != len(costs):
                    raise ValueError("加工原料重复")
                requirements = []
                if type(raw["requireRooms"]) is not list or not raw["requireRooms"]:
                    raise ValueError("加工配方缺少明确房间条件")
                for value in raw["requireRooms"]:
                    if type(value) is not dict or set(value) != {"roomId", "roomLevel", "roomCount"}:
                        raise ValueError("加工房间条件字段不匹配")
                    kind = _text(value["roomId"])
                    target = table["rooms"][kind]
                    count = _int(value["roomCount"], 1)
                    if target["maxCount"] != -1 and count > target["maxCount"]:
                        raise ValueError("加工条件超过房间容量")
                    requirements.append((kind, _int(value["roomLevel"], 1, len(target["phases"])), count))
                if len({r[0] for r in requirements}) != len(requirements) or "WORKSHOP" not in {
                    r[0] for r in requirements
                }:
                    raise ValueError("加工条件缺少加工站或存在重复房间")
                stage_conditions = []
                if type(raw["requireStages"]) is not list:
                    raise ValueError("加工关卡条件不是明确列表")
                for value in raw["requireStages"]:
                    if (
                        type(value) is not dict
                        or set(value) != {"stageId", "rank"}
                        or _text(value["stageId"]) not in stages
                    ):
                        raise ValueError("加工条件引用未知关卡")
                    stage_conditions.append((value["stageId"], _int(value["rank"], 1, 3)))
                if len({r[0] for r in stage_conditions}) != len(stage_conditions):
                    raise ValueError("加工关卡条件重复")
                rate = raw["extraOutcomeRate"]
                if type(rate) not in (int, float) or not math.isfinite(rate) or not 0 <= rate <= 1:
                    raise ValueError("加工副产物概率不匹配")
                secondary = []
                if type(raw["extraOutcomeGroup"]) is not list:
                    raise ValueError("加工副产物不是明确列表")
                for value in raw["extraOutcomeGroup"]:
                    if type(value) is not dict or set(value) != {"itemId", "itemCount", "weight"}:
                        raise ValueError("加工副产物字段不匹配")
                    item = _material(items, value["itemId"], value["itemCount"])
                    secondary.append((item.item_id, item.count, _int(value["weight"], 1)))
                if rate and not secondary or len({r[0] for r in secondary}) != len(secondary):
                    raise ValueError("加工副产物为空或重复")
                recipes[ident] = Recipe(
                    ident,
                    raw["formulaType"],
                    raw["buffType"],
                    output,
                    tuple(costs),
                    _int(raw["goldCost"]),
                    _int(raw["apCost"]),
                    tuple(requirements),
                    tuple(stage_conditions),
                    Fraction(str(rate)),
                    tuple(secondary),
                )
            definition = {
                "schema": SCHEMA,
                "data_hash": data_hash,
                "formulas": definitions,
                "phases": phases,
                "room_phases": room["phases"],
                "policy": POLICY,
            }
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            object.__setattr__(self, "data_hash", data_hash)
            object.__setattr__(self, "recipes", MappingProxyType(recipes))
            object.__setattr__(self, "hash", fingerprint(json.loads(encoded)))
            object.__setattr__(self, "_definition", encoded)
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError, ZeroDivisionError) as error:
            raise ValueError("加工站配方、房间或材料引用不完整") from error

    def recipe(self, ident):
        if type(ident) is not str or ident not in self.recipes:
            raise DomainError("BUILDING_WORKSHOP_FORMULA_UNKNOWN", "当前版本没有该加工配方", 404)
        return self.recipes[ident]

    def definition(self):
        return json.loads(self._definition)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if "workshopFormulas" not in table or table["workshopFormulas"] == {}:
        return None
    return WorkshopCatalog(table, data.items, data.stages, data_hash=data.manifest["hash"])
