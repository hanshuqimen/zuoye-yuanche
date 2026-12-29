"""Frozen HasRoom counts/levels for permanent MAIN, SUB and GUIDE tasks."""

from types import MappingProxyType

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import _integer

ROOMS = {"DORMITORY", "WORKSHOP", "MEETING", "POWER", "CONTROL", "TRAINING", "MANUFACTURE", "TRADING", "HIRE"}


def applies(definition):
    return definition.get("type") in {"MAIN", "SUB", "GUIDE"} and definition.get("template") == "HasRoom"


def rule(definition):
    params = definition.get("param")
    if (not applies(definition) or type(params) is not list or len(params) != 4
            or any(type(value) is not str for value in params) or params[0] != "0"
            or definition.get("templateType") != "0" or params[3] not in ROOMS):
        raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "房间任务需要明确的数量、等级和设施种类", 501)
    return {"template": "HasRoom", "target": _integer(params[1]), "minimum_level": _integer(params[2], 1, 9), "room_id": params[3]}


class RoomMissionCatalog:
    def __init__(self, data):
        from terralocal.server.domain.missions import _definition, _group

        table, rules = data.table("mission_table"), {}
        for ident, definition in table["missions"].items():
            if not applies(definition):
                continue
            try:
                checked = _definition(table, ident)
                group = _group(table, checked)
                parsed = rule(checked)
                if checked.get("unlockCondition") == "StageCondition" and checked["unlockParam"][1] not in data.stages:
                    raise ValueError("房间任务引用未知开放关卡")
                prior = checked.get("preMissionIds") or []
                if (type(prior) is not list or len(set(prior)) != len(prior)
                        or any(type(key) is not str or key not in table["missions"] for key in prior)):
                    raise ValueError("房间任务前置引用无效")
                seen, cursor = set(), group["id"]
                while cursor is not None:
                    if cursor in seen or cursor not in table["missionGroups"]:
                        raise ValueError("房间任务组前置引用或环无效")
                    seen.add(cursor)
                    cursor = table["missionGroups"][cursor].get("preMissionGroup")
                rules[ident] = MappingProxyType(parsed)
            except (DomainError, KeyError, TypeError) as error:
                raise ValueError("房间任务参数无法适配: " + ident) from error
        visiting, visited = set(), set()

        def visit(ident):
            if ident in visiting:
                raise ValueError("房间任务前置存在环")
            if ident in visited:
                return
            visiting.add(ident)
            prior = table["missions"][ident].get("preMissionIds") or []
            if type(prior) is not list or any(type(key) is not str or key not in table["missions"] for key in prior):
                raise ValueError("房间任务前置引用不存在")
            for key in prior:
                visit(key)
            visiting.remove(ident)
            visited.add(ident)

        for ident in rules:
            visit(ident)
        self.rules = MappingProxyType(rules)
        self.data_hash = data.manifest["hash"]


def catalog(data):
    return RoomMissionCatalog(data) if data is not None and "mission_table" in data.manifest["tables"] else None
