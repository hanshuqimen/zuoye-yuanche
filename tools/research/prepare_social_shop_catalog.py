"""Prepare a new local credit catalog from recorded plain wiki and game tables.

No network, file hashes, activation or save mutation. Sources stay local.
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from terralocal.server.gamedata import GameData
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.social_shop import POLICY, Catalog


def freeze_loaded(data, profile, credit_text, source):
    if (source.get("article") != "采购中心" or source.get("revision") != 434045
            or source.get("page_id") != 11068 or source.get("revision_timestamp") != "2026-10-04T01:55:18Z"):
        raise ValueError("需要本阶段明确记录的采购中心来源")
    ordinary, character = re.split(r"===\s*干员兑换\s*===", credit_text, maxsplit=1)
    pairs = re.findall(r"\{\{道具图标\|([^|]+)\|(\d+)\|50px\}\}", ordinary)
    if len(pairs) != 50:
        raise ValueError("该来源应明确包含25组普通商品与价格")
    items = data.table("item_table")["items"]
    names = {}
    for key, item in items.items():
        names.setdefault(item["name"], []).append((key, item["itemType"]))
    pool = []
    for index in range(0, len(pairs), 2):
        (name, count), (currency, price) = pairs[index:index + 2]
        if currency != "信用" or len(names.get(name, [])) != 1:
            raise ValueError("信用商品的名称或币种不能唯一解析")
        ident, kind = names[name][0]
        rare = (95 if (name, int(count)) in {("龙门币", 1800), ("基础作战记录", 9)} else
                99 if (name, int(count)) in {("龙门币", 3600), ("初级作战记录", 9)} else 0)
        pool.append({"key": "P_" + ident + "_" + count,
            "item": {"id": ident, "type": kind, "count": int(count)},
            "price": int(price), "rare_discount": rare})
    char_names = re.findall(r"\{\{招聘合同\|([^|]+)\|50px\}\}", character)
    prices, collecting = [], False
    for line in character.splitlines():
        if re.fullmatch(r"!\s*售价\s*", line):
            collecting = True
        elif line.startswith("|-"):
            collecting = False
        elif collecting:
            match = re.fullmatch(r"\|(?:colspan=(\d+)\|)?\{\{道具图标\|信用\|(\d+)\|50px\}\}", line)
            if match:
                prices.extend([int(match[2])] * int(match[1] or "1"))
    if len(char_names) != 18 or len(prices) != 18:
        raise ValueError("信用合同名称和价格未覆盖18档")
    groups, offset = [], 0
    original = data.table("shop_client_table")["creditUnlockGroup"]
    for key, group in sorted(original.items(), key=lambda r: (r[1]["startDateTime"], int(r[1]["index"]))):
        contracts = []
        for row in group["charDict"]:
            if offset >= len(char_names) or data.character(row["charId"])["name"] != char_names[offset]:
                raise ValueError("信用合同来源与当前游戏表顺序不一致")
            contracts.append({"key": "C_" + group["index"] + "_" + str(row["sortId"]),
                "order": row["sortId"], "character_id": row["charId"],
                "unlock_spend": row["unlockNum"], "price": prices[offset]})
            offset += 1
        groups.append({"id": key, "index": int(group["index"]), "starts_at": group["startDateTime"], "contracts": contracts})
    if offset != 18:
        raise ValueError("当前游戏表的信用合同档数不匹配来源")
    value = Catalog.model_validate({"schema_version": 1, "policy": POLICY,
        "gamedata_hash": data.manifest["hash"], "client_profile": profile,
        "provenance": ["https://prts.wiki/index.php?title=采购中心&oldid=434045",
            "GameData shop_client_table.creditUnlockGroup: " + data.manifest["version"],
            "Daily choice/IDs/discount probabilities are local policy, not official distribution"],
        "valid_from": int(datetime.fromisoformat(source["revision_timestamp"].replace("Z", "+00:00")).timestamp()),
        "pool": pool, "groups": groups})
    value.validate_data(data, profile)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("accepted_reference", type=Path)
    parser.add_argument("credit_section", type=Path)
    parser.add_argument("source_metadata", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--client-profile", required=True)
    args = parser.parse_args()
    manifest = json.loads((args.cache / "manifest.json").read_text("utf8"))
    accepted = AcceptedDataSnapshot(args.cache, args.accepted_reference, expected_hash=manifest["hash"])
    data = GameData(args.cache, expected_hash=manifest["hash"], accepted_snapshot=accepted)
    data.verify()
    value = freeze_loaded(data, args.client_profile, args.credit_section.read_text("utf8"),
                          json.loads(args.source_metadata.read_text("utf8")))
    with args.output.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(value.model_dump(), stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"prepared": str(args.output), "ordinary": len(value.pool),
        "contracts": sum(len(g.contracts) for g in value.groups), "activated": False,
        "file_sha_computed": False, "download_verification": False}))


if __name__ == "__main__":
    main()
