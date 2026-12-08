"""Validate full archived stage definitions without granting player access.

The frozen table uses stageList and a null legacy stages field. Opaque trail
and custom content is retained; its presence does not implement those modes.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.gamedata.conditions import required_stars
from terralocal.server.gamedata.stage_validity import StageValidity, timestamp
from terralocal.server.gamedata.table_identity import TableIdentity

_FIELDS = {"zoneToRetro", "stageValidInfo", "stages", "retroActList", "retroTrailList", "stageList",
           "ruleData", "customData", "initRetroCoin", "retroCoinPerWeek", "retroCoinMaxOfLevels",
           "retroUnlockCost", "retroDetail", "retroPreShowTime"}
_ACT_FIELDS = {"retroId", "type", "linkedActId", "startTime", "trailStartTime", "index", "name",
               "haveTrail", "customActId", "customActType", "trapDomainId"}
_STAGE_FLAGS = {"canPractice", "canBattleReplay", "isStoryOnly", "isPredefined", "isHardPredefined",
                "isSkillSelectablePredefined", "isStagePatch"}
_STAGE_AMOUNTS = {"apCost", "apFailReturn", "apProtectTimes", "goldGain", "expGain",
                  "loseGoldGain", "loseExpGain", "diamondOnceDrop", "passFavor", "completeFavor"}


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _ident(value):
    # IDs are exact opaque table keys. The frozen retro IDs include apostrophes.
    if (type(value) is not str or not 1 <= len(value) <= 256 or value.strip() != value
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("归档目录标识非法")
    return value


def _amount(value):
    if type(value) is not int or not 0 <= value <= 2**31 - 1:
        raise ValueError("归档目录数量必须为非负32位整数")
    return value


@dataclass(frozen=True)
class StageDefinition:
    stage_id: str
    source: str
    payload: bytes
    retro_id: str | None = None

    @property
    def data(self):
        return json.loads(self.payload)

    @property
    def sha256(self):
        return hashlib.sha256(self.payload).hexdigest()


@dataclass(frozen=True)
class RetroCoinRules:
    initial: int
    per_week: int
    unlock_cost: int
    caps: tuple[tuple[int, int], ...]

    def cap_for_level(self, level: int) -> int:
        # M192326 uses PlayerDataModel.status.level and selects the value at
        # the largest eligible key, regardless of dictionary order or values.
        _amount(level)
        matched, result = -1, 0
        for threshold, cap in self.caps:
            if matched < threshold <= level:
                matched, result = threshold, cap
        return result


@dataclass(frozen=True, init=False)
class RetroCatalog:
    base_table_hash: str
    stages: Mapping[str, StageDefinition]
    validity: Mapping[str, StageValidity | None]
    zones: Mapping[str, str]
    activities: Mapping[str, bytes]
    coin_rules: RetroCoinRules
    payload: bytes

    def __init__(self, table, stage_table, activity_table, *, base_identity: TableIdentity | None = None):
        if base_identity is not None and type(base_identity) is not TableIdentity:
            raise ValueError("原始关卡表需要明确的已验内容身份")
        if type(table) is not dict or set(table) != _FIELDS or table["stages"] is not None:
            raise ValueError("归档表需要已适配的完整stageList格式")
        for key in ("zoneToRetro", "stageValidInfo", "retroActList", "retroTrailList", "stageList",
                    "ruleData", "customData", "retroCoinMaxOfLevels"):
            if type(table[key]) is not dict:
                raise ValueError(f"归档表{key}必须为对象")
        base = stage_table.get("stages") if type(stage_table) is dict else None
        acts = activity_table.get("basicInfo") if type(activity_table) is dict else None
        if type(base) is not dict or type(acts) is not dict:
            raise ValueError("归档目录缺少匹配的关卡或活动表")
        if set(table["stageValidInfo"]) != set(table["stageList"]):
            raise ValueError("归档关卡与有效期引用不一致")
        if type(table["retroDetail"]) is not str or timestamp(table["retroPreShowTime"]) < 0:
            raise ValueError("归档说明或预览时间非法")
        activities = {}
        for ident, row in table["retroActList"].items():
            _ident(ident)
            if type(row) is not dict or set(row) != _ACT_FIELDS or row["retroId"] != ident:
                raise ValueError("归档活动字段或主键未适配")
            links = row["linkedActId"]
            if (type(links) is not list or not 1 <= len(links) <= 64
                    or any(type(link) is not str or link not in acts for link in links)
                    or len(set(links)) != len(links)):
                raise ValueError("归档关联活动引用非法")
            if (row["type"] not in ("BRANCHLINE", "SIDESTORY") or type(row["haveTrail"]) is not bool
                    or type(row["name"]) is not str or timestamp(row["startTime"]) < 0
                    or timestamp(row["trailStartTime"]) < -1):
                raise ValueError("归档活动类型、时间或展示字段非法")
            _amount(row["index"])
            _ident(row["customActType"])
            for field in ("customActId", "trapDomainId"):
                if row[field] is not None:
                    _ident(row[field])
            activities[ident] = _encoded(row)
        zones = {}
        for zone, ident in table["zoneToRetro"].items():
            _ident(zone)
            if type(ident) is not str or ident not in activities:
                raise ValueError("归档区域引用不存在的活动")
            zones[zone] = ident
        for ident, row in table["retroTrailList"].items():
            if ident not in activities or type(row) is not dict:
                raise ValueError("归档记录修复引用非法")
        stages, windows = {}, {}
        for ident, row in table["stageList"].items():
            _ident(ident)
            original = base.get(ident)
            if (type(row) is not dict or type(original) is not dict or row.get("stageId") != ident
                    or set(row) != set(original)):
                raise ValueError("归档关卡必须为匹配原表的完整定义")
            required = _STAGE_FLAGS | _STAGE_AMOUNTS | {"stageType", "difficulty", "diffGroup", "zoneId", "practiceTicketCost",
                                                        "mainStageId", "unlockCondition", "stageDropInfo"}
            if not required <= row.keys():
                raise ValueError("归档关卡缺少业务字段")
            if (row["stageType"] not in ("MAIN", "SUB", "ACTIVITY", "SPECIAL_STORY")
                    or row["difficulty"] not in ("NORMAL", "FOUR_STAR", "SIX_STAR") or row["diffGroup"] != "NONE"
                    or any(type(row[key]) is not bool for key in _STAGE_FLAGS)):
                raise ValueError("归档关卡类型、难度或标志未适配")
            for field in _STAGE_AMOUNTS:
                _amount(row[field])
            # 99 frozen training/special records carry -1 here. Preserve the
            # sentinel and canPractice independently; this catalog grants none.
            if type(row["practiceTicketCost"]) is not int or not -1 <= row["practiceTicketCost"] <= 2**31 - 1:
                raise ValueError("归档演习券费用字段未适配")
            if row["apFailReturn"] > row["apCost"]:
                raise ValueError("归档失败返还超过理智消耗")
            zone = row["zoneId"]
            if type(zone) is not str or zone not in zones:
                raise ValueError("归档关卡引用不存在的归档区域")
            if row["mainStageId"] is not None and (
                    type(row["mainStageId"]) is not str or row["mainStageId"] not in base):
                raise ValueError("归档关卡主关引用非法")
            conditions = row["unlockCondition"]
            if type(conditions) is not list or len(conditions) > 64 or type(row["stageDropInfo"]) is not dict:
                raise ValueError("归档关卡前置或掉落定义非法")
            for condition in conditions:
                if (type(condition) is not dict or set(condition) != {"stageId", "completeState"}
                        or type(condition["stageId"]) is not str or condition["stageId"] not in base):
                    raise ValueError("归档关卡前置引用非法")
                required_stars(condition["completeState"])
            stages[ident] = StageDefinition(ident, "retro_table", _encoded(row), zones[zone])
            windows[ident] = StageValidity.parse(table["stageValidInfo"][ident])
        caps = []
        for level, cap in table["retroCoinMaxOfLevels"].items():
            if (type(level) is not str or not level.isascii() or not level.isdecimal()
                    or str(int(level)) != level or not 0 <= int(level) <= 2**31 - 1):
                raise ValueError("归档币上限等级非法")
            caps.append((int(level), _amount(cap)))
        if not caps or 0 not in dict(caps):
            raise ValueError("归档币缺少初始等级上限")
        rules = RetroCoinRules(_amount(table["initRetroCoin"]), _amount(table["retroCoinPerWeek"]),
                               _amount(table["retroUnlockCost"]), tuple(sorted(caps)))
        base_hash = (base_identity.require("stage_table", stage_table) if base_identity is not None else
                     hashlib.sha256(_encoded(stage_table)).hexdigest())
        for name, value in (("base_table_hash", base_hash),
                            ("stages", MappingProxyType(stages)), ("validity", MappingProxyType(windows)),
                            ("zones", MappingProxyType(zones)), ("activities", MappingProxyType(activities)),
                            ("coin_rules", rules), ("payload", _encoded(table))):
            object.__setattr__(self, name, value)

    def activity(self, ident):
        return json.loads(self.activities[ident])

    def available_at(self, ident, at: int) -> bool:
        # M192705 compares startTime directly; unlike M30771 there is no
        # nonpositive-clock fallback. Previewing an archive does not open it.
        timestamp(at)
        _ident(ident)
        value = self.activities.get(ident)
        return value is not None and json.loads(value)["startTime"] <= at
