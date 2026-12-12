"""Bounded voucher rows from the selected gacha table, without inferred pool IDs."""

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.gamedata.repository import fingerprint

KINDS = {"LIMITED_TKT_GACHA_10", "EXCLUSIVE_TKT_GACHA", "EXCLUSIVE_TKT_GACHA_10",
         "LINKAGE_TKT_GACHA", "LINKAGE_TKT_GACHA_10"}


def catalog(data):
    if data is None or "gacha_table" not in data.manifest["tables"]:
        return {}
    table = data.table("gacha_table")
    pools = {r["gachaPoolId"]: r for r in table.get("gachaPoolClient", [])}
    result = {}
    for key, family in (("limitTenGachaItem", "LIMITED"), ("normalGachaItem", "EXCLUSIVE"),
                        ("linkageGachaItem", "LINKAGE")):
        rows = table.get(key, [])
        if type(rows) is not list or len(rows) > 1024:
            raise ValueError("限时寻访券目录非法")
        for row in rows:
            expected = {"itemId", "endTime"} if family == "LIMITED" else {"itemId", "endTime", "gachaPoolId", "isTen"}
            if (type(row) is not dict or set(row) != expected or type(row.get("itemId")) is not str
                    or not 1 <= len(row["itemId"]) <= 96 or row["itemId"].strip() != row["itemId"]
                    or row["itemId"] in result or type(row.get("endTime")) is not int
                    or not 0 <= row["endTime"] <= MAX_TIMESTAMP):
                raise ValueError("限时寻访券身份、到期时间或来源行非法")
            if family == "LIMITED":
                ten, pool_id = True, None
                kind = "LIMITED_TKT_GACHA_10"
            else:
                ten, pool_id = row["isTen"], row["gachaPoolId"]
                pool = pools.get(pool_id) if type(pool_id) is str else None
                if (type(ten) is not bool or pool is None
                        or type(pool.get("openTime")) is not int or type(pool.get("endTime")) is not int
                        or not pool["openTime"] <= row["endTime"] <= pool["endTime"]
                        or (pool.get("gachaRuleType") == "LINKAGE") != (family == "LINKAGE")):
                    raise ValueError("专用寻访券与明确卡池、次数或开放时间不符")
                kind = family + ("_TKT_GACHA_10" if ten else "_TKT_GACHA")
            if data.item(row["itemId"])["itemType"] != kind:
                raise ValueError("限时寻访券类型与目录不符")
            rule = {"id": row["itemId"], "kind": kind, "family": family, "pool": pool_id,
                    "draws": 10 if ten else 1, "expires": row["endTime"]}
            result[row["itemId"]] = {**rule, "hash": fingerprint(rule)}
    return result
