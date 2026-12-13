"""Version-bound cumulative activity check-ins, including their choice graph."""

from copy import deepcopy

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.activity_login import identifier
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS

POLICY = "activity-checkin-reward-v1"
STACKABLE = {"GOLD", "DIAMOND", "DIAMOND_SHD", "MATERIAL", "CARD_EXP", "TKT_RECRUIT",
             "TKT_INST_FIN", "TKT_GACHA", "CLASSIC_TKT_GACHA", "ACTIVITY_ITEM", "ITEM_PACK",
             "VOUCHER_ELITE_II_4", "VOUCHER_SKILL_SPECIALLEVELMAX_4", "VOUCHER_SKILL_SPECIALLEVELMAX_5",
             "VOUCHER_MGACHA"}
SUPPORTED = STACKABLE | KINDS | {"CHAR", "CHAR_SKIN", "PLAYER_AVATAR", "FURN", "AP_SUPPLY"}
KNOWN = SUPPORTED | {"HOME_BACKGROUND", "NAME_CARD_SKIN"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def catalog(data):
    try:
        return _catalog(data)
    except (DomainError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"累计签到字段或引用不完整：{error}") from error


def _catalog(data):
    if data is None or "activity_table" not in data.manifest["tables"]:
        return {}
    table = data.table("activity_table")
    groups = table.get("activity")
    if type(groups) is not dict or "CHECKIN_ONLY" not in groups:
        return {}
    definitions, basic = groups["CHECKIN_ONLY"], table.get("basicInfo")
    require(type(definitions) is dict and len(definitions) <= 1024 and type(basic) is dict, "累计签到目录非法")
    avatars, result = None, {}
    for key, body in definitions.items():
        info = basic.get(key)
        require(identifier(key) and type(info) is dict and info.get("id") == key
                and info.get("type") == "CHECKIN_ONLY"
                and all(type(info.get(k)) is int for k in ("startTime", "endTime", "rewardEndTime"))
                and 0 <= info["startTime"] < info["endTime"] == info["rewardEndTime"] <= MAX_TIMESTAMP,
                "累计签到身份或开放窗口非法")
        require(type(body) is dict and set(body) == {"checkInList", "dynCheckInData", "extraCheckinList", "apSupplyOutOfDateDict"},
                "累计签到附加字段未经匹配")
        expiry, avatar_starts, ap_values = body["apSupplyOutOfDateDict"], {}, {}
        require(type(expiry) is dict and len(expiry) <= 64, "签到理智药期限非法")
        for item, end in expiry.items():
            ap = data.table("item_table").get("apSupplies", {}).get(item)
            require(identifier(item) and type(end) is int and info["endTime"] <= end <= MAX_TIMESTAMP
                    and data.item(item)["itemType"] == "AP_SUPPLY" and type(ap) is dict
                    and ap.get("id") == item and ap.get("hasTs") is True
                    and type(ap.get("ap")) is int and 1 <= ap["ap"] <= 2_000_000_000,
                    "签到理智药缺少具体有效期或恢复量")
            ap_values[item] = ap["ap"]

        def rewards(entries, *, empty=False):
            nonlocal avatars
            require(type(entries) is list and (0 if empty else 1) <= len(entries) <= 32, "签到奖励列表非法")
            totals = {}
            for item in entries:
                require(type(item) is dict and set(item) == {"id", "type", "count"}
                        and identifier(item["id"])
                        and type(item["type"]) is str and item["type"] in KNOWN
                        and type(item["count"]) is int and 1 <= item["count"] <= 2_000_000_000,
                        "签到奖励物品或数量非法")
                totals[item["id"]] = totals.get(item["id"], 0) + item["count"]
                require(totals[item["id"]] <= 2_000_000_000, "签到同类物品总数超出范围")
                if item["type"] == "PLAYER_AVATAR":
                    if avatars is None:
                        from terralocal.server.domain.mainline_records import _avatars

                        avatars = _avatars(data)
                    avatar = avatars.get(item["id"])
                    require(avatar is not None and item["count"] == 1, "签到头像缺少具体目录")
                    avatar_starts[item["id"]] = avatar["avatarStartTs"]
                elif item["type"] in {"HOME_BACKGROUND", "NAME_CARD_SKIN"}:
                    display = data.table("display_meta_table")
                    if item["type"] == "HOME_BACKGROUND":
                        refs = {v["bgId"] for v in display["homeBackgroundData"]["homeBgDataList"]}
                    else:
                        refs = display["nameCardV2Data"]["skinData"]
                    require(item["id"] in refs, "签到特殊外观缺少具体目录")
                else:
                    require(data.item(item["id"])["itemType"] == item["type"], "签到物品引用类型不同")
                if item["type"] in {"CHAR", "CHAR_SKIN", "HOME_BACKGROUND", "NAME_CARD_SKIN"}:
                    require(item["count"] == 1, "签到独立拥有对象数量必须为一")
                if item["type"] == "CHAR_SKIN":
                    from terralocal.server.domain.skins import definition as skin_definition

                    require(skin_definition(data, item["id"])["isBuySkin"], "签到奖励不能发放默认服装")
                if item["type"] == "CHAR":
                    require(not data.character(item["id"]).get("isNotObtainable"), "签到奖励角色不可获取")
                if item["type"] == "AP_SUPPLY":
                    require(item["id"] in expiry, "签到理智药没有明确期限")
                if item["type"] in KINDS:
                    voucher = data.timed_gacha_vouchers.get(item["id"])
                    require(voucher is not None and voucher["expires"] >= info["endTime"], "签到寻访券期限不匹配")

        normal = body["checkInList"]
        require(type(normal) is dict and 1 <= len(normal) <= 64
                and set(normal) == {str(i) for i in range(len(normal))}, "累计签到序号必须连续")
        for index in range(len(normal)):
            day = normal[str(index)]
            require(type(day) is dict and set(day) == {"order", "itemList", "isDynItem", "color", "keyItem", "showItemOrder"}
                    and type(day["order"]) is int and day["order"] == index + 1
                    and type(day["isDynItem"]) is bool
                    and all(type(day[k]) is int and 0 <= day[k] <= 64 for k in ("color", "keyItem", "showItemOrder")),
                    "签到每日定义非法")
            rewards(day["itemList"], empty=day["isDynItem"])
            require(not day["isDynItem"] or day["itemList"] == [], "动态奖励不能混入未匹配的固定物品")
        dynamic = body["dynCheckInData"]
        if dynamic is None:
            require(not any(v["isDynItem"] for v in normal.values()), "动态签到缺少选项图")
        else:
            require(type(dynamic) is dict and set(dynamic) == {"constData", "dynCheckInDict", "dynItemDict", "dynOptionDict", "initOption"},
                    "动态签到结构非法")
            graph, options, gifts = dynamic["dynCheckInDict"], dynamic["dynOptionDict"], dynamic["dynItemDict"]
            require(all(type(v) is dict and 1 <= len(v) <= 128 for v in (graph, options, gifts))
                    and identifier(dynamic["initOption"]) and dynamic["initOption"] in graph
                    and type(dynamic["constData"]) is dict, "动态签到起点非法")
            reached, leaf_days, frontier = set(), set(), [(dynamic["initOption"], 0)]
            while frontier:
                node, depth = frontier.pop()
                require(node not in reached and node in options, "动态选项重复、成环或缺少定义")
                reached.add(node)
                option = options[node]
                require(type(option) is dict and set(option) == {"isStart", "optionCompleteDesc", "optionDesc", "showImageId1", "showImageId2"}
                        and type(option["isStart"]) is bool and option["isStart"] == (node == dynamic["initOption"])
                        and all(v is None or type(v) is str for k,v in option.items() if k != "isStart"), "动态选项显示字段非法")
                if node in graph:
                    branch = graph[node]
                    require(type(branch) is dict and set(branch) == {"optionList", "preOption", "questionDesc", "showDay", "spOrderCompleteDesc", "spOrderDesc", "spOrderIconId"}
                            and branch["preOption"] == node and type(branch["showDay"]) is int
                            and branch["showDay"] == depth < len(normal)
                            and type(branch["optionList"]) is list and 1 <= len(branch["optionList"]) <= 16
                            and len(set(branch["optionList"])) == len(branch["optionList"])
                            and all(identifier(v) for v in branch["optionList"]), "动态签到分支非法")
                    require(node not in gifts, "动态中间选项不能提前发最终奖励")
                    frontier.extend((child, depth + 1) for child in branch["optionList"])
                else:
                    require(node in gifts and depth > 0 and normal[str(depth - 1)]["isDynItem"], "动态末端没有匹配每日奖励")
                    leaf_days.add(depth - 1)
                    rewards(gifts[node])
            require(reached == set(options) and set(graph) | set(gifts) == reached, "动态签到存在不可达选项")
            require(leaf_days == {int(k) for k,v in normal.items() if v["isDynItem"]}, "动态奖励日没有匹配的选择末端")
        extra = body["extraCheckinList"]
        require(extra is None or type(extra) is list and 1 <= len(extra) <= 32, "额外签到列表非法")
        for index, day in enumerate(extra or []):
            require(type(day) is dict and set(day) == {"order", "blessing", "absolutData", "adTip", "relativeData", "itemList"}
                    and type(day["order"]) is int and day["order"] == index + 1
                    and type(day["relativeData"]) is int and 1 <= day["relativeData"] <= len(normal)
                    and type(day["absolutData"]) is int and info["startTime"] <= day["absolutData"] < info["endTime"]
                    and type(day["blessing"]) is str and type(day["adTip"]) is str,
                    "额外签到日期或累计天数非法")
            if index:
                require(day["absolutData"] >= extra[index-1]["absolutData"]
                        and day["relativeData"] > extra[index-1]["relativeData"], "额外签到门槛必须有序")
            rewards(day["itemList"])
        binding = {"policy": POLICY, "basic": deepcopy(info), "rewards_data": deepcopy(body), "ap_values": ap_values}
        result[key] = {"start": info["startTime"], "end": info["endTime"], "days": deepcopy(normal),
            "dynamic": deepcopy(dynamic), "extra": deepcopy(extra or []), "ap_expiry": deepcopy(expiry),
            "ap_values": ap_values, "avatar_starts": avatar_starts, "binding": binding, "hash": fingerprint(binding)}
    return result
