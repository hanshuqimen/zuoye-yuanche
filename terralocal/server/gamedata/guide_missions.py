"""Explicit frozen GUIDE target layouts; targets do not prove natural sources.

Count/threshold distinctions are checked against the concrete V077 parameters
and descriptions. SquadFormation is an explicit boolean all-profession predicate;
its original-client progress-list granularity still needs native verification.
"""
import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import _integer, any_stage_rule, upgrade_char_rule
from terralocal.server.gamedata.repository import fingerprint

FLAGS = {"EditBusinessCard", "SetBuildingAssist", "AccelerateOrder", "CompleteBreakReward"}
COUNTERS = {"ChangeSquadName", "TakeOverReplay", "CompleteCampaign", "GainIntimacy", "WorkshopExBonus",
            "BoostNormalGacha", "VisitBuilding", "SendClue", "StartInfoShare", "ReceiveSocialPoint", "GainTeamChar"}
ROOMS = {"DORMITORY", "WORKSHOP", "MEETING", "POWER", "CONTROL", "TRAINING", "MANUFACTURE", "TRADING", "HIRE"}
PROFESSIONS = {"PIONEER", "SNIPER", "MEDIC", "TANK", "CASTER", "WARRIOR", "SUPPORT", "SPECIAL"}


def rule(definition):
    template, params = definition.get("template"), definition.get("param")
    if type(params) is not list or not params or any(type(p) is not str for p in params):
        raise DomainError("MISSION_DEFINITION_INVALID", "见习任务参数不是明确字符串数组", 503)
    if definition.get("templateType", params[0]) != params[0]:
        raise DomainError("MISSION_DEFINITION_INVALID", "见习任务子类型与参数不一致", 503)
    result = {"template": template, "params": params.copy(), "kind": "event"}
    if template == "UpgradeChar":
        parsed = upgrade_char_rule(definition)
        result.update(target=parsed["target"], kind="event" if parsed["mode"] == 0 else "state")
    elif template == "CompleteAnyStage":
        any_stage_rule(definition)
        result["target"] = 1
    elif template == "CompleteMainStage" and len(params) == 3 and params[0] == params[2] == "1":
        result["target"] = 1
    elif template == "CompleteStageAnyType" and len(params) == 3 and params[0] == "0" and params[2] in {"2", "3"}:
        result["target"] = _integer(params[1])
    elif template == "CompleteStage" and (
            len(params) == 3 and (params[0] == "0" or params[:2] in (["2", "1"], ["2", "2"], ["2", "3"]))
            or len(params) == 2 and params[0] in {"3", "4"}):
        result["target"] = _integer(params[-1])
    elif template in FLAGS and params == ["0"]:
        result["target"] = 1
    elif template in COUNTERS and len(params) == 2 and params[0] == "0":
        result["target"] = _integer(params[1])
        if template == "GainTeamChar":
            result["kind"] = "state-pending-source"
    elif template in {"UpgradeSkill", "UpgradeSpecialization"} and len(params) == 2 and params[0] in {"0", "1"}:
        result.update(target=_integer(params[1]), kind="event" if params[0] == "0" else "state")
    elif template == "UpgradePlayer" and len(params) == 2 and params[0] == "0":
        result.update(target=_integer(params[1], 1, 1_000_000), kind="state")
    elif template == "SetAssistCharList" and len(params) == 2 and params[0] == "1":
        result.update(target=_integer(params[1], 1, 3), kind="state-pending-source")
    elif template == "CharIntimacy" and len(params) == 3 and params[0] == "0":
        _integer(params[2], 1, 200)
        result.update(target=_integer(params[1]), kind="state-pending-source")
    elif template in {"ManufactureItem", "DeliveryOrder", "WorkshopSynthesis"} and len(params) == 3 and params[0] == "0" and params[2]:
        result.update(target=_integer(params[1]), item_id=params[2])
    elif template == "StageWithReplay" and params == ["0", "1", "1"]:
        result["target"] = 1  # Only this concrete GUIDE layout is evidenced.
    elif template == "NormalGacha" and len(params) == 3 and params[:2] == ["0", "-1"]:
        result["target"] = _integer(params[2])
    elif template == "BuyShopItem" and len(params) == 2 and params[0] in {"0", "1"}:
        result["target"] = _integer(params[1])
    elif template == "HasRoom" and len(params) == 4 and params[0] == "0" and params[3] in ROOMS:
        _integer(params[2], 1, 9)
        result.update(target=_integer(params[1]), kind="state-pending-source")
    elif template in {"EvolveChar", "BoostPotential"} and len(params) == 3 and params[0] == "1":
        _integer(params[2], 1, 2 if template == "EvolveChar" else 6)
        result.update(target=_integer(params[1]), kind="state")
    elif template == "DiyComfort" and len(params) in {2, 3}:
        if params[0] == "1" and len(params) == 2:
            result.update(target=_integer(params[1]), kind="state-pending-source")
        elif params[0] == "0" and len(params) == 3:
            _integer(params[2])
            result.update(target=_integer(params[1]), kind="state-pending-source")
        else:
            raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此宿舍氛围任务布局尚未适配", 501)
    elif template == "SquadFormation" and len(params) == 3 and params[0] == "0":
        roles = params[1].split("#")
        if not roles or len(set(roles)) != len(roles) or not set(roles) <= PROFESSIONS:
            raise DomainError("MISSION_DEFINITION_INVALID", "见习编队职业条件无效", 503)
        result.update(target=1, kind="boolean-all-professions", professions=roles, count_per_profession=_integer(params[2], 1, 12))
    else:
        raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此见习任务模板或参数布局尚未适配", 501)
    return result


class GuideCatalog:
    def __init__(self, data):
        table = data.table("mission_table")
        self.data_hash = data.manifest["hash"]
        self.groups = {k: copy.deepcopy(v) for k, v in table["missionGroups"].items() if v.get("type") == "GUIDE"}
        info = table["guideMissionGroupInfo"]
        if type(info) is not dict or set(info) != set(self.groups) or len(info) > 64:
            raise ValueError("见习任务组目录与展示信息不匹配")
        self.rules, self.gates = {}, {}
        for ident, group in self.groups.items():
            if (group.get("id") != ident or group.get("period") is not None or group.get("startTs") != -1
                    or group.get("endTs") != -1 or type(group.get("missionIds")) is not list
                    or not group["missionIds"] or len(set(group["missionIds"])) != len(group["missionIds"])
                    or info[ident].get("groupId") != ident or type(info[ident].get("sortId")) is not int
                    or info[ident]["sortId"] < 1
                    or group.get("preMissionGroup") is not None and group["preMissionGroup"] not in self.groups):
                raise ValueError("见习任务组身份、前置或时间规则不支持")
            gates = set()
            for mission_id in group["missionIds"]:
                definition = table["missions"].get(mission_id)
                if (type(definition) is not dict or definition.get("id") != mission_id or definition.get("type") != "GUIDE"
                        or definition.get("missionGroup") != ident or definition.get("periodicalPoint") != 0
                        or definition.get("countEndTs") != -1):
                    raise ValueError("见习任务与组引用不匹配")
                try:
                    parsed = rule(definition)
                except DomainError as error:
                    raise ValueError("见习目标布局缺少明确适配: " + mission_id) from error
                if parsed.get("item_id"):
                    data.item(parsed["item_id"])
                if parsed["template"] == "CompleteAnyStage":
                    any_stage_rule(definition, data)
                if (parsed["template"] == "CompleteMainStage" or parsed["template"] == "CompleteStage" and parsed["params"][0] == "0"):
                    if parsed["params"][1] not in data.stages:
                        raise ValueError("见习任务目标关卡不在当前数据中")
                required = definition.get("preMissionIds") or []
                if (type(required) is not list or len(set(required)) != len(required)
                        or any(p not in group["missionIds"] or p == mission_id for p in required)):
                    raise ValueError("见习任务前置超出当前已适配组")
                condition, params = definition.get("unlockCondition"), definition.get("unlockParam")
                if condition is None and params in (None, []):
                    gates.add(None)
                elif (condition == "StageCondition" and type(params) is list and len(params) == 2
                      and params[0] in {"2", "3"} and params[1] in data.stages):
                    gates.add((params[1], 1 if params[0] == "2" else 3))
                else:
                    raise ValueError("见习阶段开放条件尚未适配")
                self.rules[mission_id] = parsed
            if len(gates) != 1:
                raise ValueError("同一见习组包含不同阶段门槛，需独立适配")
            self.gates[ident] = next(iter(gates))
            from terralocal.server.domain.mission_groups import definition as reward_definition

            reward_definition(data, ident)
            visiting, visited = set(), set()

            def visit(mission_id):
                if mission_id in visiting:
                    raise ValueError("见习任务前置存在环")
                if mission_id in visited:
                    return
                visiting.add(mission_id)
                for prior in table["missions"][mission_id].get("preMissionIds") or []:
                    visit(prior)
                visiting.remove(mission_id)
                visited.add(mission_id)

            for mission_id in group["missionIds"]:
                visit(mission_id)
        if len({info[g]["sortId"] for g in self.groups}) != len(self.groups):
            raise ValueError("见习任务组排序重复")
        for ident in self.groups:
            seen, cursor = set(), ident
            while cursor is not None:
                if cursor in seen:
                    raise ValueError("见习任务组前置存在环")
                seen.add(cursor)
                cursor = self.groups[cursor].get("preMissionGroup")
        self.hash = fingerprint({"data_hash": self.data_hash, "groups": self.groups, "rules": self.rules, "gates": self.gates})


def catalog(data):
    if data is None or "mission_table" not in data.manifest["tables"] or "guideMissionGroupInfo" not in data.table("mission_table"):
        return None
    return GuideCatalog(data)
