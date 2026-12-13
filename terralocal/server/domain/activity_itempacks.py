"""Versioned fixed activity bundles; legacy raw-pack claims remain unchanged."""

from copy import deepcopy

from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.repository import fingerprint

POLICY = "activity-checkin-fixed-pack-v2"
KINDS = {"MATERIAL", "GOLD", "DIAMOND", "DIAMOND_SHD", "CARD_EXP", "TKT_RECRUIT", "TKT_INST_FIN"}


def bindings(data, rewards):
    result = {}
    for item in rewards:
        if item["type"] != "ITEM_PACK":
            continue
        key = item["id"]
        if key in result:
            continue
        row = data.table("item_table").get("itemPackInfos", {}).get(key)
        if (type(row) is not dict or set(row) != {"packId", "content"} or row["packId"] != key
                or type(row["content"]) is not list or not 1 <= len(row["content"]) <= 128):
            raise DomainError("ACTIVITY_PACK_DEFINITION", "签到固定补给缺少完整内容来源", 503)
        for entry in row["content"]:
            if (type(entry) is not dict or set(entry) != {"id", "type", "count"}
                    or type(entry["id"]) is not str or type(entry["type"]) is not str
                    or type(entry["count"]) is not int or not 1 <= entry["count"] <= 2_000_000_000
                    or data.table("item_table")["items"].get(entry["id"], {}).get("itemType") != entry["type"]):
                raise DomainError("ACTIVITY_PACK_DEFINITION", "签到固定补给物品引用或数量非法", 503)
            if entry["type"] not in KINDS:
                raise NotImplementedFeature("此签到补给的非固定普通物品内容")
        result[key] = deepcopy(row)
    return result


def claim_hash(definition, packs):
    return fingerprint({"policy": POLICY, "catalog": definition["binding"], "packs": packs})


def grant(ctx, claim, item):
    row = claim.definition["packs"][item["id"]]
    granted = ctx.rewards(row["content"], multiplier=item["count"])
    ctx.emit("ActivityFixedPackExpanded", activity_id=claim.activity_id, claim_key=claim.claim_key,
             pack_id=item["id"], count=item["count"], policy=POLICY)
    return granted
