"""Frozen module mission parameters, separate from battle-mode qualification.

Targets come from each declared template's count parameter. Specified-stage
templates describe one qualifying clear; their first parameter is a required
star rank, not three repetitions. Parsing does not implement every evaluator.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.gamedata.identifiers import is_skill_identifier
from terralocal.server.gamedata.modules import ModuleCatalog

# Each tuple names the ordered parameters in the frozen source. Compound
# restrictions and event keys remain literal until their evaluator is bound.
_FIELDS = {
    "EquipmentEventTotal": ("owner", "event", "target"),
    "EquipmentDeployTotal": ("target", "deployed", "owner"),
    "EquipmentDamageTotal": ("owner", "target", "damage_kind"),
    "EquipmentCharKilled": ("actors", "target", "owner"),
    "EquipmentDeployStage": ("target", "threshold", "deployed", "owner"),
    "EquipmentSkillCast": ("actor", "skill", "target", "owner"),
    "EquipmentSkillCastBattle": ("target", "skill", "threshold", "owner"),
    "EquipmentBattleCharKilled": ("target", "killed_actors", "kills"),
    "EquipmentDeployCharOrder": ("target", "deploy_order", "owner"),
    "EquipmentElementBurst": ("owner", "target", "element_kind"),
    "EquipmentEventBattleMore": ("target", "owner", "event", "threshold"),
    "EquipmentBattleCharDamage": ("target", "owner", "threshold"),
    "EquipmentSquadStarStage": ("target", "owner", "rarity_limit"),
    "EquipmentDamageTotalWithToken": ("actors", "target", "owner"),
    "EquipmentDamageTypeTotal": ("owner", "target", "damage_kind"),
    "EquipmentDeployCharAndKillCnt": ("target", "threshold", "deployed", "owner", "kills"),
    "EquipmentSquadProStage": ("target", "owner", "profession_limit"),
    "EquipmentSquadProEx": ("stars", "stage", "owner", "professions"),
    "EquipmentEventStageMore": ("stars", "stage", "owner", "event", "threshold"),
    "EquipmentSquadPro": ("stars", "stage", "owner", "profession_limit"),
    "EquipmentDamageStage": ("stars", "stage", "owner", "threshold", "damage_kind"),
    "EquipmentCharKilledStage": ("stars", "stage", "actors", "kills", "owner"),
    "EquipmentSkillCastStage": ("stars", "stage", "skill", "threshold", "owner"),
    "EquipmentSquadNum": ("stars", "stage", "owner", "other_members"),
    "EquipmentSquadNoAnyDead": ("stars", "stage", "owner"),
    "EquipmentSquadPos": ("stars", "stage", "owner", "position_limit"),
    "EquipmentElementBurstStage": ("stars", "stage", "owner", "threshold", "element_kind"),
    "EquipmentSquadStar": ("stars", "stage", "owner", "rarity_limit"),
    "EquipmentEventStageKill": ("stars", "stage", "owner", "kills", "event", "threshold"),
    "EquipmentStageDeployCntAndSpec": ("stars", "stage", "owner", "other_deployed"),
    "EquipmentDamageTypeStage": ("stars", "stage", "owner", "threshold", "damage_kind"),
    "EquipmentDeployOneNoEvac": ("stars", "stage", "owner", "deploy_order"),
}
_NUMBERS = frozenset({"target", "threshold", "kills", "deploy_order", "stars",
                      "other_members", "other_deployed", "damage_kind", "element_kind"})
_ZERO_ALLOWED = frozenset({"other_members", "other_deployed", "damage_kind", "element_kind"})
_LITERALS = frozenset({"event", "profession_limit", "position_limit", "rarity_limit"})
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,160}")
_COUNT = re.compile(r"(?:0|[1-9][0-9]{0,9})")


def _ident(value):
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError("模组任务标识无效")
    return value


def _value(role, value):
    if type(value) is not str:
        raise ValueError("模组任务参数必须是字符串")
    if role in _NUMBERS:
        if (_COUNT.fullmatch(value) is None or not (0 if role in _ZERO_ALLOWED else 1)
                <= int(value) <= 2**31 - 1):
            raise ValueError("模组任务数值参数无效")
        result = int(value)
        if role == "stars" and result not in (2, 3):
            raise ValueError("模组任务通关星级未适配")
        return result
    if role in _LITERALS:
        if not 1 <= len(value) <= 512 or any(ord(c) < 32 for c in value):
            raise ValueError("模组任务事件或复合条件无效")
        return value
    if role in {"actors", "deployed", "professions", "skill", "killed_actors"}:
        parts = value.split("," if role == "killed_actors" else ";")
        if not 1 <= len(parts) <= 64 or len(set(parts)) != len(parts):
            raise ValueError("模组任务选择器重复或超出范围")
        if role == "skill":
            if any(not is_skill_identifier(item) for item in parts):
                raise ValueError("模组任务技能标识无效")
            return tuple(parts)
        return tuple(_ident(item) for item in parts)
    return _ident(value)


@dataclass(frozen=True)
class ModuleMissionDefinition:
    id: str
    module_id: str
    template: str
    owner_id: str
    target: int
    parameters: tuple[str, ...]
    values: Mapping[str, object]
    description: str
    sort: int
    jump_stage_id: str | None


@dataclass(frozen=True, init=False)
class ModuleMissionCatalog:
    missions: Mapping[str, ModuleMissionDefinition]
    by_module: Mapping[str, tuple[str, ...]]

    def __init__(self, table, modules: ModuleCatalog, stages, skills):
        if not isinstance(table, dict) or not isinstance(table.get("missionList"), dict):
            raise ValueError("模组任务目录缺失")
        parsed = {}
        for ident, row in table["missionList"].items():
            _ident(ident)
            if not isinstance(row, dict) or row.get("uniEquipMissionId") != ident:
                raise ValueError("模组任务定义与标识不一致")
            module_id = _ident(row.get("uniEquipId"))
            if module_id not in modules.modules:
                raise ValueError("模组任务引用不存在的模组")
            template = row.get("template")
            if type(template) is not str or template not in _FIELDS:
                raise ValueError("模组任务模板尚未适配")
            parameters, roles = row.get("paramList"), _FIELDS[template]
            if type(parameters) is not list or len(parameters) != len(roles):
                raise ValueError("模组任务参数数量无效")
            values = {role: _value(role, value) for role, value in zip(roles, parameters, strict=True)}
            module = modules.modules[module_id]
            owner = module.template_id or module.char_id
            if "owner" in values and values["owner"] != owner:
                raise ValueError("模组任务要求的干员或模板与模组不符")
            jump = row.get("jumpStageId")
            if jump is not None and _ident(jump) not in stages:
                raise ValueError("模组任务跳转关卡不存在")
            if "stage" in values and (values["stage"] not in stages or jump != values["stage"]):
                raise ValueError("模组任务关卡引用或跳转不一致")
            if "skill" in values and any(key not in skills for key in values["skill"]):
                raise ValueError("模组任务技能不存在")
            description, sort = row.get("desc"), row.get("uniEquipMissionSort")
            if (type(description) is not str or not 1 <= len(description) <= 4096
                    or type(sort) is not int or not 0 <= sort <= 1024):
                raise ValueError("模组任务描述或顺序无效")
            parsed[ident] = ModuleMissionDefinition(
                ident, module_id, template, owner, values.get("target", 1), tuple(parameters),
                MappingProxyType(values), description, sort, jump)
        indexed = set()
        by_module = {}
        for ident, module in modules.modules.items():
            refs = module.mission_ids
            if len(set(refs)) != len(refs) or module.has_unlock_missions != bool(refs):
                raise ValueError("模组任务引用重复或声明不一致")
            for key in refs:
                if key not in parsed or parsed[key].module_id != ident:
                    raise ValueError("模组任务不属于引用它的模组")
                indexed.add(key)
            by_module[ident] = refs
        if indexed != parsed.keys():
            raise ValueError("模组任务没有完整的所属模组引用")
        object.__setattr__(self, "missions", MappingProxyType(parsed))
        object.__setattr__(self, "by_module", MappingProxyType(by_module))
