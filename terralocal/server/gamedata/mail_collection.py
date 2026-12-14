"""Frozen archive definitions and explicit local presentation for proven campaigns."""

from copy import deepcopy

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.mail_campaigns import envelope
from terralocal.server.gamedata.repository import fingerprint

POLICY = "mail-collection-v1"
TYPES = {"NORMAL": 0, "BIRTHDAY": 1, "OPEN_SERVER": 2}
STAMPED_CAMPAIGNS = {"persona3-2026-daily"}
BLOCKED = {"AP_SUPPLY", "PLAYER_AVATAR", "HOME_BACKGROUND", "NAME_CARD_SKIN", "ITEM_PACK"}
FIELDS = {"id", "type", "sortId", "displayReceiveTs", "year", "dateDelta", "senderId", "title", "content", "rewardList"}


def reference(data, ident, kind):
    display = data.table("display_meta_table")
    if kind == "PLAYER_AVATAR":
        from terralocal.server.domain.mainline_records import _avatars

        return _avatars(data)[ident]
    if kind == "HOME_BACKGROUND":
        return next(r for r in display["homeBackgroundData"]["homeBgDataList"] if r["bgId"] == ident)
    if kind == "NAME_CARD_SKIN":
        return display["nameCardV2Data"]["skinData"][ident]
    row = data.item(ident)
    if row["itemType"] != kind:
        raise ValueError("收藏附件物品类型不匹配")
    return {"id": ident, "type": kind, "name": row.get("name", ident)}


def catalog(data):
    try:
        return _catalog(data)
    except (DomainError, KeyError, TypeError, AttributeError, StopIteration) as error:
        raise ValueError("收藏目录字段或引用不完整") from error


def _catalog(data):
    if data is None or "display_meta_table" not in data.manifest["tables"]:
        return None
    display = data.table("display_meta_table")
    if "mailArchiveData" not in display:
        return None
    archive = display["mailArchiveData"]
    if type(archive) is not dict or set(archive) != {"constData", "mailArchiveInfoDict"}:
        raise ValueError("收藏目录结构非法")
    const, rows = archive["constData"], archive["mailArchiveInfoDict"]
    if (type(const) is not dict or set(const) != {"funcOpenTs"} or type(const["funcOpenTs"]) is not int
            or not 0 <= const["funcOpenTs"] <= MAX_TIMESTAMP or type(rows) is not dict or len(rows) > 4096):
        raise ValueError("收藏开放时间或目录非法")
    result = {}
    for key, row in rows.items():
        if (type(key) is not str or not 1 <= len(key) <= 96 or type(row) is not dict or set(row) != FIELDS
                or row["id"] != key or row["type"] not in TYPES
                or any(type(row[k]) is not int for k in ("sortId", "displayReceiveTs", "year", "dateDelta"))
                or not 0 <= row["sortId"] <= 2_000_000_000 or not 0 <= row["displayReceiveTs"] <= MAX_TIMESTAMP
                or not 0 <= row["year"] <= 9999 or not -1 <= row["dateDelta"] <= 366
                or type(row["title"]) is not str or not 1 <= len(row["title"]) <= 256
                or type(row["content"]) is not str or len(row["content"]) > 65536
                or type(row["senderId"]) is not str or not 1 <= len(row["senderId"]) <= 64
                or type(row["rewardList"]) is not list or not 1 <= len(row["rewardList"]) <= 32):
            raise ValueError("收藏邮件身份、日期或正文非法")
        sender = display.get("mailSenderData", {}).get("senderDict", {}).get(row["senderId"])
        if sender is None:
            char = data.character(row["senderId"])
            sender = {"charId": row["senderId"], "name": char["name"]}
        refs, claimable = {}, True
        for item in row["rewardList"]:
            if (type(item) is not dict or set(item) != {"id", "type", "count"}
                    or type(item["id"]) is not str or not 1 <= len(item["id"]) <= 96
                    or type(item["type"]) is not str or type(item["count"]) is not int
                    or not 1 <= item["count"] <= 2_000_000_000 or item["id"] in refs):
                raise ValueError("收藏邮件附件非法")
            refs[item["id"]] = deepcopy(reference(data, item["id"], item["type"]))
            if item["type"] == "AP_SUPPLY":
                matched = data.mail_supply_sources.get(key)
                claimable &= matched is not None and matched["item_id"] == item["id"]
            else:
                claimable &= item["type"] not in BLOCKED and (item["type"] != "AP_ITEM" or item["id"] in data.instant_ap_items)
        binding = {"policy": POLICY, "opens": const["funcOpenTs"], "data": deepcopy(row),
                   "sender_reference": deepcopy(sender), "reward_references": refs}
        result[key] = {"data": deepcopy(row), "binding": binding, "hash": fingerprint(binding), "claimable": bool(claimable)}
    return {"opens": const["funcOpenTs"], "entries": result}


def static_campaign_archive(data, rule):
    if rule is None or "archive_id" not in rule:
        return None
    archive_id = rule["archive_id"]
    source = data.mail_supply_sources.get(archive_id)
    return archive_id if (source is not None and rule["source"] == "archive-"+archive_id
        and rule.get("supply_source_hash") == source["hash"]) else None


def campaign_definition(data, rule, slot):
    archive_id = static_campaign_archive(data, rule)
    if (rule["source"] not in STAMPED_CAMPAIGNS and archive_id is None
            or not 1 <= slot <= len(rule["slots"])):
        raise ValueError("此公告没有已核盖戳来源")
    catalog = data.mail_collections
    if catalog is None:
        raise ValueError("此数据未导入收藏目录")
    if archive_id is not None:
        return catalog["entries"][archive_id]
    message = envelope(rule, slot)
    ident = f"tl_{rule['source']}_d{slot:03}"
    if len(ident) > 96 or ident in catalog["entries"]:
        raise ValueError("本地盖戳标识与目录冲突")
    entry = {"id": ident, "type": "NORMAL", "sortId": 1_000_000+slot,
        "displayReceiveTs": message["created_at"], "year": 0, "dateDelta": -1,
        "senderId": message["sender"], "title": message["title"], "content": message["body"],
        "rewardList": deepcopy(message["rewards"])}
    binding = {"policy": POLICY, "opens": catalog["opens"], "data": entry,
        "presentation": "local-campaign-extra-data", "source": rule["source"], "slot": slot,
        "campaign_binding": deepcopy(rule["binding"])}
    return {"data": entry, "binding": binding, "hash": fingerprint(binding), "claimable": True}


def wire(entry):
    result = deepcopy(entry)
    result["type"] = TYPES[result["type"]]
    return result
