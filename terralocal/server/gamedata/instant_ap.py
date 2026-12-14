"""Explicit community restoration facts joined to matching imported AP_ITEM rows."""

from terralocal.server.gamedata.repository import fingerprint

POLICY = "instant-ap-community-v1"
SOURCES = (
    ("ap_item_CaH_200", "双人汉堡餐", 200),
    ("ap_item_SEC_60", "咸蛋黄味巧克力", 60),
    ("ap_item_amiya", "阿米娅的烧烤味饼干", 100),
    ("ap_item_blackd", "讯使的烧烤味饼干", 100),
    ("ap_item_closure", "可露希尔的烧烤味饼干", 100),
    ("ap_item_doberm", "杜宾的烧烤味饼干", 100),
    ("ap_item_jesica", "杰西卡的烧烤味饼干", 100),
    ("ap_item_slchan", "崖心的烧烤味饼干", 100),
    ("ap_item_texas", "德克萨斯的烧烤味饼干", 100),
)


def catalog(data):
    if data is None or "item_table" not in data.manifest["tables"]:
        return {}
    items, result = data.table("item_table")["items"], {}
    for ident, name, ap in SOURCES:
        row = items.get(ident)
        if row is None:
            continue
        if (row.get("itemId") != ident or row.get("itemType") != "AP_ITEM" or row.get("name") != name
                or type(row.get("usage")) is not str or "得到后会直接使用" not in row["usage"]
                or type(ap) is not int or not 1 <= ap <= 2_000_000_000):
            raise ValueError("即时理智道具与明确物品/数值依据不匹配")
        binding = {"policy": POLICY, "id": ident, "name": name, "type": "AP_ITEM", "ap": ap,
            "amount_basis": "community-reference", "source": "https://prts.wiki/w/"+name,
            "usage": row["usage"]}
        result[ident] = {**binding, "binding": binding, "hash": fingerprint(binding)}
    return result
