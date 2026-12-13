"""Concrete one-time login rewards from the selected activity and item tables."""

from copy import deepcopy

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS

POLICY = "activity-login-reward-v1"
SUPPORTED = {"GOLD", "DIAMOND_SHD", "TKT_RECRUIT", "FURN", "PLAYER_AVATAR"} | KINDS


def identifier(value):
    return type(value) is str and 1 <= len(value) <= 96 and value.strip() == value


def catalog(data):
    try:
        return _catalog(data)
    except (DomainError, KeyError, TypeError) as error:
        raise ValueError(f"登录奖励字段或引用不完整：{error}") from error


def _catalog(data):
    if data is None or "activity_table" not in data.manifest["tables"]:
        return {}
    table = data.table("activity_table")
    groups = table.get("activity")
    if type(groups) is not dict or "LOGIN_ONLY" not in groups:
        return {}  # This optional family was not imported; no rewards are invented.
    definitions, basic = groups["LOGIN_ONLY"], table.get("basicInfo")
    if type(definitions) is not dict or len(definitions) > 1024 or type(basic) is not dict:
        raise ValueError("一次性登录奖励目录非法")
    result, avatars = {}, None
    for key, row in definitions.items():
        info = basic.get(key)
        if (not identifier(key) or type(info) is not dict or info.get("id") != key
                or info.get("type") != "LOGIN_ONLY"
                or any(type(info.get(k)) is not int for k in ("startTime", "endTime", "rewardEndTime"))
                or not 0 <= info["startTime"] < info["endTime"] == info["rewardEndTime"] <= MAX_TIMESTAMP
                or type(row) is not dict or set(row) != {"itemList", "description", "apSupplyOutOfDateDict"}
                or type(row["description"]) is not str or len(row["description"]) > 8192
                or row["apSupplyOutOfDateDict"] != {} or type(row["itemList"]) is not list
                or not 1 <= len(row["itemList"]) <= 32):
            raise ValueError("登录奖励身份、开放窗口或尚未支持的附加规则不匹配")
        seen, avatar_starts = set(), {}
        for item in row["itemList"]:
            if (type(item) is not dict or set(item) != {"id", "type", "count"}
                    or not identifier(item["id"]) or item["id"] in seen or type(item["type"]) is not str
                    or item["type"] not in SUPPORTED or type(item["count"]) is not int
                    or not 1 <= item["count"] <= 2_000_000_000):
                raise ValueError("登录奖励物品、类型或数量非法")
            seen.add(item["id"])
            if item["type"] == "PLAYER_AVATAR":
                if avatars is None:
                    from terralocal.server.domain.mainline_records import _avatars

                    avatars = _avatars(data)
                avatar = avatars.get(item["id"])
                if avatar is None or item["count"] != 1:
                    raise ValueError("登录奖励头像缺少匹配的头像目录")
                avatar_starts[item["id"]] = avatar["avatarStartTs"]
            elif data.item(item["id"])["itemType"] != item["type"]:
                raise ValueError("登录奖励物品引用类型不同")
            if item["type"] in KINDS:
                voucher = data.timed_gacha_vouchers.get(item["id"])
                if voucher is None or voucher["expires"] < info["endTime"]:
                    raise ValueError("登录奖励寻访券缺少有效期来源")
        binding = {"policy": POLICY, "basic": deepcopy(info), "rewards_data": deepcopy(row)}
        result[key] = {"start": info["startTime"], "end": info["endTime"],
            "rewards": deepcopy(row["itemList"]), "avatar_starts": avatar_starts,
            "binding": binding, "hash": fingerprint(binding)}
    return result
