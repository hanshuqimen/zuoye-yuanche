"""Compile explicit named exchange offers from already loaded source observations.

This compiler neither downloads data nor computes file identities. Contract SKU
IDs are local opaque identifiers; selected native consumers forward them without
parsing. Prices, capacity and every eligible character must be supplied explicitly.
"""

from terralocal.server.gamedata.gacha_exchange import ExchangeCatalog


def compile_loaded(data, profile, *, limited, epgs, catalog_id, provenance):
    cycles = []
    for capture in limited:
        if (type(capture) is not dict or set(capture) != {"poolId", "poolName", "source", "availCount", "offers"}
                or not isinstance(capture["offers"], list) or not capture["offers"]):
            raise ValueError("限定交换所来源必须提供完整的明确商品清单")
        pool_id = capture["poolId"]
        definitions = [p for p in data.table("gacha_table")["gachaPoolClient"] if p["gachaPoolId"] == pool_id]
        pool = data.headhunting.pools.get(pool_id)
        if (len(definitions) != 1 or definitions[0].get("gachaPoolName") != capture["poolName"]
                or pool is None or pool["rule_type"] != "LIMITED"):
            raise ValueError("限定交换所来源与实际池名称或类型不匹配")
        cfg, offers = pool["limited"], []
        for number, row in enumerate(capture["offers"], 1):
            if type(row) is not dict or set(row) != {"name", "price"}:
                raise ValueError("限定交换所来源缺少具体干员名或单价")
            matched = [key for key, value in data.characters.items()
                       if key.startswith("char_") and value.get("name") == row["name"]
                       and value.get("rarity") in {"TIER_5", "TIER_6"} and not value.get("isNotObtainable")]
            if len(matched) != 1:
                raise ValueError(f"限定交换所干员名称在本版中缺失或有歧义：{row['name']}")
            char = matched[0]
            offers.append({"goodId": "tl_" + pool_id + "_" + char,
                           "startTime": cfg["coin_start"], "endTime": cfg["coin_end"],
                           "availCount": capture["availCount"], "item": {"id": char, "type": "CHAR", "count": 1},
                           "price": row["price"], "sortId": number})
        cycles.append({"shop": "LMTGS", "period": pool_id, "poolId": pool_id, "currencyId": cfg["coin"],
                       "startTime": cfg["coin_start"], "endTime": cfg["coin_end"],
                       "provenance": capture["source"] + "; local opaque SKU/order; historical newFlag empty",
                       "newFlag": [], "goodList": offers})
    if epgs is not None:
        if (type(epgs) is not dict or set(epgs) != {"source", "goodList"}
                or type(epgs["goodList"]) is not list or not epgs["goodList"]):
            raise ValueError("参数模型来源必须提供明确商品清单")
        offers = []
        allowed = {"goodId", "goodType", "startTime", "endTime", "availCount", "item", "price", "sortId"}
        for row in epgs["goodList"]:
            if (type(row) is not dict or set(row) - allowed or row.get("goodType", "NORMAL") != "NORMAL"
                    or not {"goodId", "startTime", "availCount", "item", "price", "sortId"} <= set(row)):
                raise ValueError("参数模型来源含未支持字段或缺少实际商品参数")
            offers.append({key: value for key, value in row.items() if key != "goodType"})
        cycles.append({"shop": "EPGS", "period": "permanent", "currencyId": "EPGS_COIN",
                       "startTime": min(row["startTime"] for row in offers),
                       "provenance": epgs["source"] + "; historical newFlag empty",
                       "newFlag": [], "goodList": offers})
    result = ExchangeCatalog.model_validate({"schema_version": 1, "gamedata_hash": data.manifest["hash"],
        "client_profile": profile, "catalog_id": catalog_id, "provenance": provenance, "cycles": cycles})
    result.validate_data(data, profile)
    return result
