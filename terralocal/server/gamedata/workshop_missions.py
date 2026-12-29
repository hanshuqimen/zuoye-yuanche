"""Concrete permanent synthesis targets, independent of generic item receipts."""

import copy
from types import MappingProxyType

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import _integer
from terralocal.server.gamedata.repository import fingerprint

TEMPLATES = {"WorkshopSynthesis", "WorkshopExBonus"}
POLICY = "permanent-workshop-mission-sources-v1"


def applies(definition):
    return definition.get("type") in {"GUIDE", "SUB"} and definition.get("template") in TEMPLATES


def rule(definition):
    template, params = definition.get("template"), definition.get("param")
    if (not applies(definition) or type(params) is not list or any(type(v) is not str for v in params)
            or definition.get("templateType") != "0" or not params or params[0] != "0"):
        raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "加工任务需要已匹配的永久任务参数", 501)
    if template == "WorkshopSynthesis" and len(params) == 3 and params[2]:
        return {"template": template, "target": _integer(params[1]), "item_id": params[2]}
    if template == "WorkshopExBonus" and len(params) == 2:
        return {"template": template, "target": _integer(params[1])}
    raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此加工任务参数布局尚未适配", 501)


class WorkshopMissionCatalog:
    def __init__(self, data):
        from terralocal.server.domain.missions import _definition, _group

        table, parsed, sources = data.table("mission_table"), {}, {}
        for ident, raw in table["missions"].items():
            if not applies(raw):
                continue
            try:
                definition = _definition(table, ident)
                group = _group(table, definition)
                result = rule(definition)
                if "item_id" in result:
                    data.item(result["item_id"])
                if definition.get("unlockCondition") == "StageCondition" and definition["unlockParam"][1] not in data.stages:
                    raise ValueError("加工任务引用未知开放关卡")
                prior = definition.get("preMissionIds") or []
                if (type(prior) is not list or len(set(prior)) != len(prior)
                        or any(type(key) is not str or key not in table["missions"] for key in prior)):
                    raise ValueError("加工任务前置引用无效")
                seen, cursor = set(), group["id"]
                while cursor is not None:
                    if cursor in seen or cursor not in table["missionGroups"]:
                        raise ValueError("加工任务组前置引用或环无效")
                    seen.add(cursor)
                    cursor = table["missionGroups"][cursor].get("preMissionGroup")
                parsed[ident] = result
                sources[ident] = {"mission": copy.deepcopy(definition), "group": copy.deepcopy(group)}
            except (DomainError, KeyError, TypeError) as error:
                raise ValueError("加工任务规则无法适配: " + ident) from error
        visiting, visited = set(), set()

        def visit(ident):
            if ident in visiting:
                raise ValueError("加工任务前置存在环")
            if ident in visited:
                return
            visiting.add(ident)
            prior = table["missions"][ident].get("preMissionIds") or []
            if type(prior) is not list or any(type(key) is not str or key not in table["missions"] for key in prior):
                raise ValueError("加工任务前置引用不存在")
            for key in prior:
                visit(key)
            visiting.remove(ident)
            visited.add(ident)

        for ident in parsed:
            visit(ident)
        self.rules = MappingProxyType({ident: MappingProxyType(value) for ident, value in parsed.items()})
        self.data_hash = data.manifest["hash"]
        self.hash = fingerprint({"policy": POLICY, "data_hash": self.data_hash, "sources": sources, "rules": parsed})


def catalog(data):
    return WorkshopMissionCatalog(data) if data is not None and "mission_table" in data.manifest["tables"] else None
