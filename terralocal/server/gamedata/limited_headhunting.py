"""Explicit LIMITED metadata, distinct from standard-pool selection rules."""

from terralocal.server.domain.clock import MAX_TIMESTAMP


def _identifier(value):
    return type(value) is str and 1 <= len(value) <= 88 and value.strip() == value


def bind(data, definition, info, characters, up):
    """Bind only the two observed parameter versions and their explicit values."""
    pool_id, param = definition["gachaPoolId"], definition.get("limitParam")
    if (not _identifier(pool_id) or definition.get("gachaRuleType") != "LIMITED"
            or type(param) is not dict or set(param) != {"version", "freeCount", "hasFreeChar", "limitedCharId"}
            or type(param["version"]) is not int or param["version"] not in {0, 1}
            or type(param["freeCount"]) is not int or type(param["hasFreeChar"]) is not bool
            or (param["hasFreeChar"], param["freeCount"]) not in {(False, 0), (True, 300)}
            or param["version"] == 1 and not param["hasFreeChar"]
            or any(definition.get(key) is not None for key in ("dynMeta", "linkageParam", "linkageRuleId"))):
        raise ValueError("限定寻访缺少已核实的参数版本或额外干员规则")
    target = param["limitedCharId"]
    if (not _identifier(target) or info.get("limitedChar") != [target] or target not in up.get(5, ())
            or info.get("gachaObjGroups") not in (None, [])):
        raise ValueError("限定干员、当期提升名单或详情分组不一致")
    coin = definition.get("LMTGSID")
    if not _identifier(coin) or data.item(coin)["itemType"] != "LMTGS_COIN":
        raise ValueError("限定寻访没有绑定本期寻访数据契约")
    weighted = info.get("weightUpCharInfoList")
    if weighted is None:
        weighted = []
    if type(weighted) is not list or len(weighted) > 16:
        raise ValueError("限定寻访的历史限定权重清单非法")
    weights = {}
    for row in weighted:
        if (type(row) is not dict or set(row) != {"rarityRank", "charId", "weight"}
                or type(row["rarityRank"]) is not int or row["rarityRank"] != 5
                or type(row["charId"]) is not str or row["charId"] in weights
                or row["charId"] not in characters[5] or row["charId"] in up[5]
                or type(row["weight"]) is not int or row["weight"] != 500):
            raise ValueError("只支持与当期六星提升分离的明确五倍历史限定权重")
        weights[row["charId"]] = row["weight"]
    free = data.table("gacha_table").get("freeGacha")
    if type(free) is not list or any(type(row) is not dict for row in free):
        raise ValueError("限定寻访缺少每日免费窗口目录")
    matches = [row for row in free if row.get("poolId") == pool_id]
    if len(matches) != 1:
        raise ValueError("限定寻访需要唯一的具体免费窗口，不能默认每天一次")
    window = matches[0]
    if (set(window) != {"poolId", "openTime", "endTime", "freeCount"}
            or any(type(window.get(key)) is not int for key in ("openTime", "endTime", "freeCount"))
            or not 0 <= definition["openTime"] <= window["openTime"] <= window["endTime"]
            <= definition["endTime"] <= MAX_TIMESTAMP or window["freeCount"] not in {0, 1}):
        raise ValueError("限定寻访免费窗口、明确次数或开放时间非法")
    schedules = data.table("shop_client_table").get("ls")
    if type(schedules) is not list or any(type(row) is not dict for row in schedules):
        raise ValueError("限定契约缺少具体兑换期")
    matches = [row for row in schedules if row.get("gachaPoolId") == pool_id or row.get("LMTGSId") == coin]
    if len(matches) != 1:
        raise ValueError("限定契约需要唯一的本池兑换期")
    exchange = matches[0]
    if (exchange.get("gachaPoolId") != pool_id or exchange.get("LMTGSId") != coin
            or any(type(exchange.get(key)) is not int for key in ("startTime", "endTime"))
            or not 0 <= exchange["startTime"] <= definition["openTime"] <= definition["endTime"]
            <= exchange["endTime"] <= MAX_TIMESTAMP):
        raise ValueError("限定契约兑换期与本池不匹配")
    if data.item("EPGS_COIN")["itemType"] != "EPGS_COIN":
        raise ValueError("寻访参数模型定义不匹配")
    ratio = data.constants.get("LMTGSToEPGSRatio")
    if type(ratio) is not int or ratio != 6:
        raise ValueError("限定契约缺少匹配的参数模型转换比例")
    return {"version": param["version"], "extra_count": param["freeCount"], "extra_char": target,
            "extra_enabled": param["hasFreeChar"], "coin": coin, "weights": weights,
            "free_start": window["openTime"], "free_end": window["endTime"], "free_quota": window["freeCount"],
            "coin_start": exchange["startTime"], "coin_end": exchange["endTime"], "conversion_ratio": ratio}
