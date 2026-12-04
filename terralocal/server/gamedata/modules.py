"""Frozen module declarations, not an unlock or battle eligibility policy.

Costs and favor requirements have separate declared level maps. Missing maps
remain unavailable; signed presentation times and template indexes are retained.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


class ModuleRuleUnavailable(ValueError):
    """The source does not declare the requested module cost or favor rule."""


def _key(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or value.strip() != value:
        raise ValueError("模组标识无效")
    return value


def _integer(value, minimum=0, maximum=2**31 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("模组数值超出范围")
    return value


def _boolean(value):
    if type(value) is not bool:
        raise ValueError("模组布尔字段无效")
    return value


def _phase(value):
    if not isinstance(value, str) or value not in {"PHASE_0", "PHASE_1", "PHASE_2"}:
        raise ValueError("模组精英阶段无效")
    return int(value[-1])


def _level(value):
    if type(value) is not int or value not in (1, 2, 3):
        raise ValueError("模组等级无效")
    return value


def _level_map(value, parse):
    if value is None:
        return None
    if not isinstance(value, dict) or any(type(key) is not str or key not in {"1", "2", "3"} for key in value):
        raise ValueError("模组逐级规则无效")
    return MappingProxyType({int(key): parse(row) for key, row in value.items()})


@dataclass(frozen=True)
class ModuleCost:
    item_id: str
    count: int
    item_type: str


def _costs(value, items):
    if not isinstance(value, list):
        raise ValueError("模组费用必须是明确的材料列表")
    result = []
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("模组费用结构无效")
        ident = _key(row.get("id"))
        if (ident not in items or not isinstance(items[ident], dict)
                or not isinstance(row.get("type"), str) or row.get("type") != items[ident].get("itemType")):
            raise ValueError("模组费用引用不存在的物品或物品类型不符")
        result.append(ModuleCost(ident, _integer(row.get("count"), 1), row["type"]))
    return tuple(result)


@dataclass(frozen=True)
class ModuleDefinition:
    id: str
    char_id: str
    template_id: str | None
    category: str
    special: bool
    has_unlock_missions: bool
    mission_ids: tuple[str, ...]
    costs: Mapping[int, tuple[ModuleCost, ...]] | None
    favors: Mapping[int, int] | None
    show_phase: int
    show_level: int
    unlock_phase: int
    unlock_level: int
    get_time: int
    show_end: int

    def cost_for(self, level):
        _level(level)
        if self.costs is None or level not in self.costs:
            raise ModuleRuleUnavailable("模组来源没有声明此等级的费用")
        return self.costs[level]

    def favor_for(self, level):
        _level(level)
        if self.favors is None or level not in self.favors:
            raise ModuleRuleUnavailable("模组来源没有声明此等级的信赖要求")
        return self.favors[level]


@dataclass(frozen=True, init=False)
class ModuleCatalog:
    modules: Mapping[str, ModuleDefinition]
    by_character: Mapping[str, tuple[str, ...]]

    def __init__(self, table, characters, items, *, template_owners=None):
        if not isinstance(table, dict) or any(
                not isinstance(table.get(key), dict) for key in ("equipDict", "charEquip", "missionList")):
            raise ValueError("模组目录、干员索引或任务表缺失")
        definitions, indexes, missions = table["equipDict"], table["charEquip"], table["missionList"]
        parsed, by_character, indexed = {}, {}, set()
        for ident, row in definitions.items():
            ident = _key(ident)
            if not isinstance(row, dict) or row.get("uniEquipId") != ident:
                raise ValueError("模组定义与目录标识不一致")
            char_id = _key(row.get("charId"))
            if char_id not in characters:
                raise ValueError("模组引用不存在的干员")
            template = row.get("tmplId")
            if template is not None:
                _key(template)
                if template_owners is not None and template_owners.get(template) != char_id:
                    raise ValueError("模组引用的角色形态不存在或不属于该干员")
            if not isinstance(row.get("type"), str) or row["type"] not in {"INITIAL", "ADVANCED"}:
                raise ValueError("模组类型尚未适配")
            mission_ids = row.get("missionList")
            if not isinstance(mission_ids, list):
                raise ValueError("模组任务引用列表缺失")
            for mission_id in mission_ids:
                _key(mission_id)
                mission = missions.get(mission_id)
                if (not isinstance(mission, dict) or mission.get("uniEquipMissionId") != mission_id
                        or mission.get("uniEquipId") != ident):
                    raise ValueError("模组任务引用不属于此模组")
            for field in ("itemCost", "unlockFavors", "tmplId"):
                if field not in row:
                    raise ValueError("模组声明缺少必要字段")
            parsed[ident] = ModuleDefinition(
                id=ident, char_id=char_id, template_id=template, category=row["type"],
                special=_boolean(row.get("isSpecialEquip")),
                has_unlock_missions=_boolean(row.get("hasUnlockMission")),
                mission_ids=tuple(mission_ids),
                costs=_level_map(row["itemCost"], lambda value: _costs(value, items)),
                favors=_level_map(row["unlockFavors"], _integer),
                show_phase=_phase(row.get("showEvolvePhase")), show_level=_integer(row.get("showLevel"), 0, 100),
                unlock_phase=_phase(row.get("unlockEvolvePhase")),
                unlock_level=_integer(row.get("unlockLevel"), 0, 100),
                get_time=_integer(row.get("uniEquipGetTime"), -(2**63), 2**63 - 1),
                show_end=_integer(row.get("uniEquipShowEnd"), -(2**63), 2**63 - 1))
        declared_owners = set(characters) | {row.template_id for row in parsed.values() if row.template_id is not None}
        for char_id, values in indexes.items():
            _key(char_id)
            if char_id not in declared_owners or not isinstance(values, list):
                raise ValueError("模组干员索引无效")
            for ident in values:
                _key(ident)
                if ident not in parsed or ident in indexed:
                    raise ValueError("模组干员索引引用不存在或重复的模组")
                definition = parsed[ident]
                if char_id != (definition.template_id if definition.template_id is not None else definition.char_id):
                    raise ValueError("模组索引与声明的干员或模板不一致")
                indexed.add(ident)
            # Frozen template keys need not be character_table primary keys.
            # This validates the declared index, not patch unlock eligibility.
            by_character[char_id] = tuple(values)
        if indexed != parsed.keys():
            raise ValueError("模组没有完整的干员索引")
        for ident, row in missions.items():
            _key(ident)
            if (not isinstance(row, dict) or row.get("uniEquipMissionId") != ident
                    or _key(row.get("uniEquipId")) not in parsed):
                raise ValueError("模组任务目录引用无效")
        object.__setattr__(self, "modules", MappingProxyType(parsed))
        object.__setattr__(self, "by_character", MappingProxyType(by_character))
