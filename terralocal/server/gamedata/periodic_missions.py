"""Version-bound daily/weekly definitions, calendars and point reward tiers.

Display targets do not establish event eligibility. In particular, support
friendship/mode conditions and base production need independent event evidence.
"""

import copy
from datetime import timedelta

from terralocal.server.domain.clock import CN_EPOCH, MAX_TIMESTAMP
from terralocal.server.gamedata.repository import fingerprint

KEYS = {"dailyMissionPeriodInfo", "periodicalRewards", "weeklyRewards"}
CATEGORIES = {"DAILY", "WEEKLY"}
SIMPLE = {"UpgradeChar": "0", "ReceiveSocialPoint": "1", "BuyShopItem": "1",
          "GainIntimacy": "0", "ManufactureItem": "1", "DeliveryOrder": "1",
          "RecoverCharBaseAp": "0", "VisitBuilding": "0"}


def integer(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("周期任务数值超出已支持范围")
    return value


def identifier(value):
    if type(value) is not str or not 1 <= len(value) <= 96 or value.strip() != value:
        raise ValueError("周期任务标识无效")
    return value


def count_target(template, params):
    if type(params) is not list or any(type(p) is not str for p in params):
        raise ValueError("周期任务参数必须是明确字符串数组")
    if template in SIMPLE and len(params) == 2 and params[0] == SIMPLE[template]:
        raw = params[1]
    elif (template in {"CompleteStageAnyType", "EnemyKillInAnyStage"} and len(params) == 3
          and params[0] == "0" and params[2] in {"2", "3"}):
        raw = params[1]
    elif template == "StageWithEnemyKill" and len(params) == 2 and params[0] in {"0", "3"}:
        raw = params[1]
    elif template == "StageWithAssistChar" and len(params) == 3 and params[:2] == ["1", "1"]:
        raw = params[2]
    elif template == "NormalGacha" and len(params) == 3 and params[:2] == ["0", "-1"]:
        raw = params[2]
    else:
        raise ValueError("周期任务模板或参数布局尚未适配")
    if not raw.isascii() or not raw.isdigit() or str(int(raw)) != raw:
        raise ValueError("周期任务目标不是规范整数")
    return integer(int(raw), 1)


def _window(start, end, *, permanent=False):
    if permanent and start == end == -1:
        return
    integer(start, 0, MAX_TIMESTAMP)
    integer(end, start, MAX_TIMESTAMP)


def _nonoverlapping(windows):
    previous = -1
    for start, end in sorted(windows):
        if start <= previous:
            raise ValueError("周期任务日期区间重叠")
        previous = end


class PeriodicCatalog:
    def __init__(self, data):
        original = data.table("mission_table")
        if not KEYS <= original.keys():
            raise ValueError("周期任务日历或奖励表不完整")
        self.data_hash = data.manifest["hash"]
        self.groups, self.rules, self.reward_groups = {}, {}, {}
        missions = original["missions"]
        for key, raw in original["missionGroups"].items():
            if raw.get("type") not in CATEGORIES:
                continue
            identifier(key)
            members = raw.get("missionIds")
            if (raw.get("id") != key or type(members) is not list or not 1 <= len(members) <= 256
                    or len(set(members)) != len(members) or raw.get("period") is not None
                    or raw.get("preMissionGroup") is not None or raw.get("rewards") not in (None, [])):
                raise ValueError("周期任务组结构不支持")
            _window(raw.get("startTs"), raw.get("endTs"), permanent=True)
            if raw["type"] == "WEEKLY" and raw["startTs"] == -1:
                raise ValueError("周任务组缺少明确开放时间")
            group = {"id": key, "category": raw["type"], "start": raw["startTs"],
                     "end": raw["endTs"], "mission_ids": members.copy()}
            self.groups[key] = group
            for ident in members:
                identifier(ident)
                row = missions.get(ident)
                if (type(row) is not dict or row.get("id") != ident or row.get("missionGroup") != key
                        or row.get("type") != raw["type"] or row.get("countEndTs") != -1
                        or row.get("unlockCondition") is not None or row.get("unlockParam") not in (None, [])
                        or row.get("rewards") not in (None, []) or ident in self.rules):
                    raise ValueError("周期任务定义或归属不一致")
                params, template = row.get("param"), row.get("template")
                goal = count_target(template, params)
                if row.get("templateType") != params[0]:
                    raise ValueError("周期任务模板子类型不一致")
                required = row.get("preMissionIds") or []
                if (type(required) is not list or len(set(required)) != len(required)
                        or any(p not in members or p == ident for p in required)):
                    raise ValueError("周期任务前置引用不在相同任务组")
                self.rules[ident] = {"id": ident, "category": raw["type"], "group_id": key,
                    "template": template, "params": params.copy(), "target": goal,
                    "point": integer(row.get("periodicalPoint"), 1, 1000), "predecessors": required.copy(),
                    "sort": integer(row.get("sortId"))}
            visiting, visited = set(), set()

            def visit(ident):
                if ident in visiting:
                    raise ValueError("周期任务前置存在循环")
                if ident in visited:
                    return
                visiting.add(ident)
                for predecessor in self.rules[ident]["predecessors"]:
                    visit(predecessor)
                visiting.remove(ident)
                visited.add(ident)

            for ident in members:
                visit(ident)
        periodic = {key for key, row in missions.items() if row.get("type") in CATEGORIES}
        if periodic != set(self.rules):
            raise ValueError("周期任务未全部绑定到明确任务组")
        for category, table_key in (("DAILY", "periodicalRewards"), ("WEEKLY", "weeklyRewards")):
            for ident, row in original[table_key].items():
                identifier(ident)
                group_id = identifier(row.get("groupId"))
                if row.get("id") != ident or row.get("type") != category:
                    raise ValueError("周期奖励标识或类别不一致")
                start, end = (-1, -1) if category == "DAILY" else (row.get("beginTime"), row.get("endTime"))
                _window(start, end, permanent=True)
                entries = row.get("rewards")
                if type(entries) is not list or not 1 <= len(entries) <= 32:
                    raise ValueError("周期奖励物品缺失或过多")
                for entry in entries:
                    if (type(entry) is not dict or set(entry) != {"id", "type", "count"}
                            or data.item(entry["id"])["itemType"] != entry["type"]):
                        raise ValueError("周期奖励物品引用或类型不匹配")
                    integer(entry["count"], 1)
                reward = {"id": ident, "category": category, "group_id": group_id,
                    "start": start, "end": end, "order": integer(row.get("sortIndex"), 1, 256),
                    "cost": integer(row.get("periodicalPointCost"), 1, 1000), "items": copy.deepcopy(entries)}
                self.reward_groups.setdefault(group_id, []).append(reward)
        weekly_reward_windows = []
        for values in self.reward_groups.values():
            values.sort(key=lambda r: r["order"])
            if [r["order"] for r in values] != list(range(1, len(values) + 1)):
                raise ValueError("周期奖励档位必须连续且唯一")
            if len({(r["category"], r["start"], r["end"]) for r in values}) != 1:
                raise ValueError("周期奖励组的日期或类别不一致")
            if values[0]["category"] == "WEEKLY":
                weekly_reward_windows.append((values[0]["start"], values[0]["end"]))
        _nonoverlapping(weekly_reward_windows)
        _nonoverlapping([(g["start"], g["end"]) for g in self.groups.values() if g["category"] == "WEEKLY"])
        self.daily = copy.deepcopy(original["dailyMissionPeriodInfo"])
        if type(self.daily) is not list or not 1 <= len(self.daily) <= 256:
            raise ValueError("日任务日历缺失")
        for span in self.daily:
            _window(span.get("startTime"), span.get("endTime"))
            periods = span.get("periodList")
            if type(periods) is not list or not periods:
                raise ValueError("日任务星期映射缺失")
            days = []
            for entry in periods:
                group, rewards = self.groups.get(entry.get("missionGroupId")), self.reward_groups.get(entry.get("rewardGroupId"))
                if group is None or group["category"] != "DAILY" or not rewards or rewards[0]["category"] != "DAILY":
                    raise ValueError("日任务日历引用不匹配")
                if type(entry.get("period")) is not list:
                    raise ValueError("日任务星期条件无效")
                days.extend(integer(day, 1, 7) for day in entry["period"])
            if sorted(days) != list(range(1, 8)):
                raise ValueError("日任务星期必须完整且互斥")
        _nonoverlapping([(r["startTime"], r["endTime"]) for r in self.daily])
        self.hash = fingerprint({"data_hash": self.data_hash, "groups": self.groups,
            "rules": self.rules, "rewards": self.reward_groups, "daily": self.daily})

    def selection(self, category, at):
        integer(at, 0, MAX_TIMESTAMP)
        if category == "DAILY":
            span = next((r for r in self.daily if r["startTime"] <= at <= r["endTime"]), None)
            if span is None:
                return None
            weekday = (CN_EPOCH + timedelta(seconds=at, hours=-4)).isoweekday()
            entry = next(r for r in span["periodList"] if weekday in r["period"])
            group, rewards = self.groups[entry["missionGroupId"]], self.reward_groups[entry["rewardGroupId"]]
        elif category == "WEEKLY":
            group = next((r for r in self.groups.values() if r["category"] == category and r["start"] <= at <= r["end"]), None)
            rewards = next((r for r in self.reward_groups.values() if r[0]["category"] == category
                            and r[0]["start"] <= at <= r[0]["end"]), None)
            if group is None or rewards is None:
                return None
        else:
            raise ValueError("此接口仅处理每日和每周任务")
        return copy.deepcopy({"category": category, "catalog_hash": self.hash, "group": group,
            "missions": [self.rules[key] for key in group["mission_ids"]], "rewards": rewards})


def catalog(data):
    if data is None or "mission_table" not in data.manifest["tables"]:
        return None
    table = data.table("mission_table")
    if not KEYS & table.keys():
        return None
    return PeriodicCatalog(data)
