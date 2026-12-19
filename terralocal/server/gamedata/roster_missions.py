"""Explicit permanent roster predicates from the matching mission parameters."""
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import _integer, upgrade_char_rule

PROFESSIONS = {"PIONEER", "SNIPER", "MEDIC", "TANK", "CASTER", "WARRIOR", "SUPPORT", "SPECIAL"}
ALWAYS = {"HasChar", "EvolveChar", "BoostPotential", "UpgradePlayer", "CharIntimacy", "SetAssistCharList"}


def applies(definition):
    template, params = definition.get("template"), definition.get("param")
    return template in ALWAYS or (template in {"UpgradeChar", "UpgradeSkill", "UpgradeSpecialization"}
                                   and type(params) is list and params[:1] == ["1"])


def rule(definition):
    template, params = definition.get("template"), definition.get("param")
    if (type(params) is not list or not params or any(type(v) is not str for v in params)
            or definition.get("templateType", params[0]) != params[0]):
        raise DomainError("MISSION_DEFINITION_INVALID", "干员状态任务参数或子类型无效", 503)
    result = {"template": template, "params": params.copy(), "kind": "state"}
    if template == "HasChar" and len(params) == 6 and params[0] in {"0", "1"}:
        result.update(target=_integer(params[1]), phase=_integer(params[2], 0, 2), level=_integer(params[3], 1, 90))
        if params[0] == "0" and params[5] == "ALL":
            result.update(rarity=_integer(params[4], 1, 6), profession=None)
        elif params[0] == "1" and params[4] == "-1" and params[5] in PROFESSIONS:
            result.update(rarity=None, profession=params[5])
        else:
            raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此拥有干员任务的筛选组合尚未适配", 501)
    elif template == "UpgradeChar" and params[0] == "1":
        result.update(upgrade_char_rule(definition))
    elif template in {"EvolveChar", "BoostPotential"} and len(params) == 3 and params[0] == "1":
        result.update(target=_integer(params[1]), threshold=_integer(params[2], 1, 2 if template == "EvolveChar" else 6))
    elif template in {"UpgradeSkill", "UpgradeSpecialization"} and len(params) == 2 and params[0] == "1":
        result["target"] = _integer(params[1], 1, 7 if template == "UpgradeSkill" else 3)
    elif template == "UpgradePlayer" and len(params) == 2 and params[0] == "0":
        result["target"] = _integer(params[1], 1, 1_000_000)
    elif template == "CharIntimacy" and len(params) == 3 and params[0] == "0":
        result.update(target=_integer(params[1]), percent=_integer(params[2], 1, 200))
    elif template == "SetAssistCharList" and len(params) == 2 and params[0] == "1":
        result["target"] = _integer(params[1], 1, 3)
    else:
        raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此干员状态任务模板或参数布局尚未适配", 501)
    return result


class RosterCatalog:
    def __init__(self, data):
        from terralocal.server.domain.missions import _definition, _group

        table = data.table("mission_table")
        self.rules = {}
        for key, raw in table["missions"].items():
            if raw.get("type") != "SUB" or not applies(raw):
                continue
            try:
                checked = _definition(table, key)
                group = _group(table, checked)
                parsed = rule(checked)
            except DomainError as error:
                raise ValueError("干员支线任务规则无法适配: " + key) from error
            if checked.get("unlockCondition") == "StageCondition" and checked["unlockParam"][1] not in data.stages:
                raise ValueError("干员支线任务引用未知开放关卡")
            required = checked.get("preMissionIds") or []
            if (type(required) is not list or any(type(i) is not str or i not in table["missions"] for i in required)
                    or len(set(required)) != len(required)):
                raise ValueError("干员支线任务前置引用无效")
            seen, cursor = set(), group["id"]
            while cursor is not None:
                if cursor in seen or cursor not in table.get("missionGroups", {}):
                    raise ValueError("干员支线组前置引用或环无效")
                seen.add(cursor)
                cursor = table["missionGroups"][cursor].get("preMissionGroup")
            self.rules[key] = parsed
        visiting, visited = set(), set()

        def visit(key):
            if key in visiting:
                raise ValueError("干员任务前置存在环")
            if key in visited:
                return
            visiting.add(key)
            for prior in table["missions"][key].get("preMissionIds") or []:
                if prior not in table["missions"]:
                    raise ValueError("干员任务前置引用不存在")
                visit(prior)
            visiting.remove(key)
            visited.add(key)

        for key in self.rules:
            visit(key)


def catalog(data):
    return RosterCatalog(data) if data is not None and "mission_table" in data.manifest["tables"] else None
