"""Bind the three observed collaboration rules to a concrete pool definition."""


def bind(definition, info, up):
    rule_id, param = definition.get("linkageRuleId"), definition.get("linkageParam")
    loop = rule_id == "LINKAGE_LOOP6_NEW5"
    if (rule_id not in {"LINKAGE_R6_01", "LINKAGE_MH_01", "LINKAGE_LOOP6_NEW5"}
            or type(param) is not dict
            or type(definition.get("guarantee5Avail")) is not int or definition["guarantee5Avail"] != 1
            or type(definition.get("guarantee5Count")) is not int or definition["guarantee5Count"] != 10
            or any(definition.get(key) is not None for key in ("dynMeta", "limitParam", "LMTGSID"))
            or info.get("gachaObjGroups") not in (None, [])
            or set(up) != {4, 5} or len(up[5]) != 1
            or len(up[4]) not in ({1, 2} if loop else {1} if rule_id == "LINKAGE_MH_01" else {2})):
        raise ValueError("联动寻访规则、提升名单或附加参数不匹配")
    target = up[5][0]
    count_key = "loopTarget6Count" if loop else "guaranteeTarget6Count"
    keys = {count_key, "guaranteeTarget6Char"} if loop else {count_key}
    if (set(param) != keys or type(param.get(count_key)) is not int or param[count_key] != 120
            or loop and param["guaranteeTarget6Char"] != target):
        raise ValueError("联动寻访缺少已核实的120次规则或目标干员")
    return {"rule_id": rule_id, "ceiling": 120, "loop": loop, "target": target,
            "featured_five": list(up[4]), "paired_five": len(up[4]) == 2,
            "first_five_after": 50 if loop else None}
