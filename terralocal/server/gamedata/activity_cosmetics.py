"""Concrete home/name-card display references, separate from inventory items."""

from copy import deepcopy

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.activity_login import identifier
from terralocal.server.gamedata.repository import fingerprint

POLICY = "activity-cosmetic-source-v1"
KINDS = {"HOME_BACKGROUND", "NAME_CARD_SKIN"}


def catalog(data):
    if data is None or "display_meta_table" not in data.manifest["tables"]:
        return {"backgrounds": {}, "default_background": None, "cards": {}, "default_card": None, "namecard": None}
    table = data.table("display_meta_table")
    home = table.get("homeBackgroundData", {})
    if (type(home) is not dict or type(home.get("homeBgDataList", [])) is not list
            or any(type(v) is not dict or not identifier(v.get("bgId")) for v in home.get("homeBgDataList", []))):
        raise ValueError("背景目录或引用非法")
    keys = [v["bgId"] for v in home.get("homeBgDataList", [])]
    if len(keys) != len(set(keys)) or home.get("defaultBackgroundId") not in keys:
        raise ValueError("默认背景缺失或目录重复")
    result = {"backgrounds": {v["bgId"]: deepcopy(v) for v in home.get("homeBgDataList", [])},
        "default_background": home.get("defaultBackgroundId"), "cards": {}, "default_card": None, "namecard": None}
    if "nameCardV2Data" not in table:
        return result
    card = table["nameCardV2Data"]
    try:
        const, skins = card["consts"], card["skinData"]
        if (type(card) is not dict or type(const) is not dict or type(skins) is not dict
                or not identifier(const.get("defaultNameCardSkinId")) or const["defaultNameCardSkinId"] not in skins
                or type(const.get("removableModuleMaxCount")) is not int or not 1 <= const["removableModuleMaxCount"] <= 64
                or type(card["removableModuleData"]) is not dict or type(card["fixedModuleData"]) is not dict):
            raise ValueError("名片默认主题或模块目录非法")
        for key,row in card["removableModuleData"].items():
            if not identifier(key) or type(row) is not dict or row.get("id") != key or row.get("type") != "REMOVABLE":
                raise ValueError("名片模块引用非法")
    except (KeyError, TypeError) as error:
        raise ValueError("名片目录字段缺失") from error
    result.update(cards=deepcopy(skins), default_card=const["defaultNameCardSkinId"], namecard=deepcopy(card))
    definition(result, "NAME_CARD_SKIN", result["default_card"])
    result["card_hash"] = fingerprint({"policy": POLICY, "namecard": card})
    return result


def definition(catalog, kind, item):
    if kind not in KINDS:
        raise DomainError("UNKNOWN_ACTIVITY_COSMETIC", "此外观类型缺少匹配的显示目录", 503)
    row = catalog["backgrounds" if kind == "HOME_BACKGROUND" else "cards"].get(item)
    if type(row) is not dict:
        raise DomainError("UNKNOWN_ACTIVITY_COSMETIC", "此外观缺少匹配的显示目录", 503)
    if kind == "HOME_BACKGROUND":
        if (row.get("bgId") != item or type(row.get("bgStartTime")) is not int
                or not 0 <= row["bgStartTime"] <= MAX_TIMESTAMP):
            raise DomainError("INVALID_ACTIVITY_COSMETIC", "活动背景开放时间非法", 503)
        if row.get("bgType") != "BASE" or row.get("isMultiForm") is not False:
            raise NotImplementedFeature("活动背景的特殊或多形态拥有规则")
    else:
        if (row.get("id") != item or type(row.get("skinStartTime")) is not int
                or not 0 <= row["skinStartTime"] <= MAX_TIMESTAMP
                or any(type(row.get(k)) is not bool for k in ("canChangeTmpl", "defaultShowDetail", "isTimeLimit", "isSpTheme"))
                or type(row.get("skinTmplCnt")) is not int or not 1 <= row["skinTmplCnt"] <= 64
                or type(row.get("unlockConditionCnt")) is not int or not 0 <= row["unlockConditionCnt"] <= 64
                or type(row.get("fixedModuleList")) is not list
                or any(type(v) is not str for v in row["fixedModuleList"])
                or len(set(row["fixedModuleList"])) != len(row["fixedModuleList"])
                or any(v not in catalog["namecard"]["fixedModuleData"] for v in row["fixedModuleList"])):
            raise DomainError("INVALID_ACTIVITY_COSMETIC", "活动名片主题、模板或模块字段非法", 503)
        if row.get("type") != "BASE" or row["isSpTheme"]:
            raise NotImplementedFeature("活动名片的特殊动态主题拥有规则")
        periods = row.get("timeLimitInfoList")
        if type(periods) is not dict or bool(periods) != row["isTimeLimit"]:
            raise DomainError("INVALID_ACTIVITY_COSMETIC", "名片获取时间段不完整", 503)
        for key, period in periods.items():
            if (not identifier(key) or type(period) is not dict or set(period) != {"id", "limitId", "availStartTime", "availEndTime"}
                    or period["id"] != item or period["limitId"] != key
                    or type(period["availStartTime"]) is not int or type(period["availEndTime"]) is not int
                    or not 0 <= period["availStartTime"] < period["availEndTime"] <= MAX_TIMESTAMP):
                raise DomainError("INVALID_ACTIVITY_COSMETIC", "名片获取时间段引用非法", 503)
    return row


def binding(data, kind, item):
    row = definition(data.activity_cosmetics, kind, item)
    return {"policy": POLICY, "kind": kind, "definition": deepcopy(row)}


def available_at(row, kind, at):
    if kind == "HOME_BACKGROUND":
        return at >= row["bgStartTime"]
    return at >= row["skinStartTime"] and (not row["isTimeLimit"] or any(
        p["availStartTime"] <= at < p["availEndTime"] for p in row["timeLimitInfoList"].values()))
