"""Chapter notebook rewards, independent of battle first-completion drops.

The frozen EP11 PREDEFINED page has three views of one claim ID. Only its
NORMAL view carries a reward; those views must not become three payments.
"""

import re
from dataclasses import dataclass
from types import MappingProxyType

PERMIT_ID = "Logistics_Special_Permit"
PERMIT_ZONE = "main_12"
REACH_EXIT_MISSION = re.compile(
    r"以3评价通关关卡([A-Za-z0-9_-]+)，且reachExit事件的([A-Za-z0-9_;-]+)事件id组\(;区分\)数量发生至少([1-9][0-9]{0,5})次")


@dataclass(frozen=True)
class RecordMission:
    stage_id: str
    mission_id: str
    enemies: tuple[str, ...]
    target: int

    def wire(self):
        return {"stage_id": self.stage_id, "mission_id": self.mission_id, "stars": 3,
                "enemies": list(self.enemies), "target": self.target}


@dataclass(frozen=True)
class PermitWindow:
    starts_at: int
    ends_at: int


def _permit_window(override_drops, claims):
    # This filter is proved for the EP12 plugin, not every LIMITED_BUFF item.
    if not any(c.zone_id == PERMIT_ZONE and any(r.item_id == PERMIT_ID and r.item_type == "LIMITED_BUFF"
            for r in c.rewards) for c in claims.values()):
        return None
    if override_drops is None:
        return None  # Incomplete data keeps the affected reward unsupported.
    if type(override_drops) is not dict:
        raise ValueError("主线笔记本后勤许可证的限时目录非法")
    row = override_drops.get(PERMIT_ID)
    if row is None:
        return None
    if (type(row) is not dict or row.get("itemId") != PERMIT_ID or row.get("zoneRange") != PERMIT_ZONE
            or type(row.get("startTs")) is not int or type(row.get("endTs")) is not int
            or not 0 <= row["startTs"] <= row["endTs"] < 2**63):
        raise ValueError("主线笔记本后勤许可证的标识、章节或有效时间非法")
    return PermitWindow(row["startTs"], row["endTs"])


def identifier(value):
    return type(value) is str and 1 <= len(value) <= 96 and value.strip() == value


@dataclass(frozen=True)
class RecordReward:
    item_id: str
    item_type: str
    count: int

    def wire(self):
        return {"id": self.item_id, "type": self.item_type, "count": self.count}


@dataclass(frozen=True)
class RecordClaim:
    stage_id: str
    zone_id: str
    record_id: str
    opens_at: int
    rewards: tuple[RecordReward, ...]
    mission_id: str | None


def _rewards(value):
    if value is None:
        return ()
    if type(value) is not list or len(value) > 128:
        raise ValueError("主线笔记本奖励清单非法")
    result = []
    for row in value:
        if (type(row) is not dict or set(row) != {"id", "type", "count"}
                or not identifier(row["id"]) or not identifier(row["type"])
                or type(row["count"]) is not int or not 1 <= row["count"] <= 2_000_000_000):
            raise ValueError("主线笔记本奖励必须包含明确正整数数量及物品类型")
        result.append(RecordReward(row["id"], row["type"], row["count"]))
    return tuple(result)


class MainlineRecordCatalog:
    def __init__(self, zones, stages, override_drops=None):
        groups, reward_map = zones.get("zoneRecordGroupedData"), zones.get("zoneRecordRewardData")
        if type(groups) is not dict or not groups or type(reward_map) is not dict or groups.keys() != reward_map.keys():
            raise ValueError("主线笔记本分组或服务端领奖清单缺失")
        meta = zones.get("zoneMetaData")
        missions = meta.get("ZoneRecordMissionData") if type(meta) is dict else None
        if type(missions) is not dict:
            raise ValueError("主线笔记本附加任务目录缺失，不能假定没有任务")
        self.claims = {}
        self.view_count = self.record_count = 0
        for zone_id, group in groups.items():
            zone = zones.get("zones", {}).get(zone_id)
            addition = zones.get("mainlineAdditionInfo", {}).get(zone_id)
            if (not identifier(zone_id) or type(group) is not dict or group.get("zoneId") != zone_id
                    or type(zone) is not dict or zone.get("type") != "MAINLINE"
                    or type(addition) is not dict or addition.get("zoneId") != zone_id
                    or type(addition.get("zoneOpenTime")) is not int
                    or not -(2**63) <= addition["zoneOpenTime"] < 2**63):
                raise ValueError("主线笔记本缺少匹配章节及开放时间")
            records = group.get("records")
            if type(records) is not list or not records or len(records) > 256:
                raise ValueError("主线笔记本记录页非法")
            record_ids, zone_claims = set(), []
            for record in records:
                if (type(record) is not dict or not identifier(record.get("recordId"))
                        or record.get("zoneId") != zone_id or record["recordId"] in record_ids
                        or record.get("preRecordId") is not None and (
                            not identifier(record["preRecordId"]) or record["preRecordId"] not in record_ids)):
                    raise ValueError("主线笔记本记录页或前序引用非法")
                record_ids.add(record["recordId"])
                views = record.get("rewards")
                if type(views) is not list or not views or len(views) > 16:
                    raise ValueError("主线笔记本奖励展示行非法")
                by_stage = {}
                for view in views:
                    if (type(view) is not dict or not identifier(view.get("bindStageId"))
                            or view.get("stageDiff") not in {"EASY", "NORMAL", "TOUGH"}
                            or view.get("stageDiff1") not in {"EASY", "NORMAL", "TOUGH", "PREDEFINED", "HARD"}
                            or "recordReward" not in view):
                        raise ValueError("主线笔记本关卡或环境标识非法")
                    stage_id = view["bindStageId"]
                    stage = stages.get(stage_id)
                    if (type(stage) is not dict or stage.get("stageId") != stage_id
                            or stage.get("zoneId") != zone_id or stage.get("stageType") not in {"MAIN", "SUB"}
                            or stage.get("difficulty") != "NORMAL"):
                        raise ValueError("主线笔记本没有匹配的具体关卡定义")
                    if view["stageDiff1"] != "PREDEFINED" and stage.get("diffGroup") != view["stageDiff"]:
                        raise ValueError("主线笔记本展示环境与关卡环境不匹配")
                    by_stage.setdefault(stage_id, []).append((view, _rewards(view.get("recordReward"))))
                for stage_id, stage_views in by_stage.items():
                    if stage_id in self.claims:
                        raise ValueError("主线笔记本不同记录页重复绑定同一领奖关卡")
                    if len(stage_views) > 1:
                        # This exact shape is present in the frozen EP11 page.
                        if (len(stage_views) != 3
                                or {v[0]["stageDiff"] for v in stage_views} != {"EASY", "NORMAL", "TOUGH"}
                                or any(v[0]["stageDiff1"] != "PREDEFINED" for v in stage_views)
                                or any(v[1] for v in stage_views if v[0]["stageDiff"] != "NORMAL")):
                            raise ValueError("主线笔记本共用关卡展示行未适配")
                        rewards = next(v[1] for v in stage_views if v[0]["stageDiff"] == "NORMAL")
                    else:
                        rewards = stage_views[0][1]
                    if not rewards:
                        raise ValueError("主线笔记本领奖关卡缺少明确奖励，不能自动标记已领取")
                    mission = missions.get(stage_id)
                    if mission is not None and (type(mission) is not dict
                            or mission.get("recordStageId") != stage_id or not identifier(mission.get("missionId"))):
                        raise ValueError("主线笔记本附加任务引用非法")
                    self.claims[stage_id] = RecordClaim(stage_id, zone_id, record["recordId"],
                        addition["zoneOpenTime"], rewards, mission["missionId"] if mission is not None else None)
                    zone_claims.append(stage_id)
                self.view_count += len(views)
                self.record_count += 1
            expected = reward_map[zone_id]
            if (type(expected) is not list or any(not identifier(x) for x in expected)
                    or len(expected) != len(set(expected)) or expected != zone_claims):
                raise ValueError("主线笔记本展示行与去重领奖清单不一致")
        if set(missions) - self.claims.keys():
            raise ValueError("主线笔记本附加任务引用了未知领奖关卡")
        self.permit_window = _permit_window(override_drops, self.claims)
        supported_missions = {}
        for stage_id, row in missions.items():
            description = row.get("templateDesc")
            match = REACH_EXIT_MISSION.fullmatch(description) if type(description) is str else None
            if match is None:
                continue  # Other task grammars retain their explicit unsupported response.
            bound_stage, group, target = match.groups()
            enemies = tuple(sorted(group.split(";")))
            if (bound_stage != stage_id or stages[stage_id].get("diffGroup") != "TOUGH"
                    or any(not identifier(x) for x in enemies) or len(enemies) > 32
                    or len(enemies) != len(set(enemies)) or int(target) > 100_000):
                raise ValueError("主线笔记本出口事件任务与具体磨难关卡或目标不符")
            supported_missions[stage_id] = RecordMission(stage_id, row["missionId"], enemies, int(target))
        self.missions = MappingProxyType(supported_missions)
        self.claims = MappingProxyType(self.claims)
