"""Specific archived gift sources; compiling them does not deliver or grant mail."""

from copy import deepcopy
from datetime import datetime

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

POLICY = "archived-mail-supply-source-v1"


def cst(value):
    return int(datetime.fromisoformat(value+"+08:00").timestamp())


def source(archive, item, name, at, cutoff, end, announcement, article):
    return {"archive_id": archive, "item_id": item, "name": name, "ap": 100,
        "scheduled_at": cst(at), "cohort_before": cst(cutoff), "mail_expires_at": cst(at)+7*86400,
        "supply_expires_at": cst(end)-1, "announcement": announcement, "expiry_article": article}


SOURCES = (
    source("mail_newyear_2025_1", "ap_supply_lt_100_2025_1", "熔炉炒饭", "2025-01-28T20:00:00", "2025-01-29T00:00:00", "2025-02-10T04:00:00", "https://ak.hypergryph.com/news/3078", "https://prts.wiki/w/熔炉炒饭"),
    source("mail_newyear_2025_2", "ap_supply_lt_100_2025_2", "皇家莲花饼", "2025-01-28T21:00:00", "2025-01-29T00:00:00", "2025-02-10T04:00:00", "https://ak.hypergryph.com/news/3078", "https://prts.wiki/w/皇家莲花饼"),
    source("mail_newyear_2025_3", "ap_supply_lt_100_2025_3", "萨卢佐醇酿", "2025-01-28T22:00:00", "2025-01-29T00:00:00", "2025-02-10T04:00:00", "https://ak.hypergryph.com/news/3078", "https://prts.wiki/w/萨卢佐醇酿"),
    source("mail_newyear_2025_4", "ap_supply_lt_100_2025_4", "特制蜜三刀", "2025-01-28T23:00:00", "2025-01-29T00:00:00", "2025-02-10T04:00:00", "https://ak.hypergryph.com/news/3078", "https://prts.wiki/w/特制蜜三刀"),
    source("mail_newyear_2025_5", "ap_supply_lt_100_2025_5", "“罗德岛”", "2025-01-29T00:00:00", "2025-01-29T00:00:00", "2025-02-10T04:00:00", "https://ak.hypergryph.com/news/3078", "https://prts.wiki/w/“罗德岛”"),
    source("mail_newyear_2026_2", "ap_supply_lt_100_2026_1", "彩蛋糖豆捞", "2026-02-16T20:00:00", "2026-02-17T00:00:00", "2026-03-02T04:00:00", "https://ak.hypergryph.com/news/4942", "https://prts.wiki/w/彩蛋糖豆捞"),
    source("mail_newyear_2026_3", "ap_supply_lt_100_2026_2", "八味草花露", "2026-02-16T21:00:00", "2026-02-17T00:00:00", "2026-03-02T04:00:00", "https://ak.hypergryph.com/news/4942", "https://prts.wiki/w/八味草花露"),
    source("mail_newyear_2026_4", "ap_supply_lt_100_2026_3", "冷链雪鳞", "2026-02-16T22:00:00", "2026-02-17T00:00:00", "2026-03-02T04:00:00", "https://ak.hypergryph.com/news/4942", "https://prts.wiki/w/冷链雪鳞"),
    source("mail_newyear_2026_5", "ap_supply_lt_100_2026_4", "黑白糯芋糕", "2026-02-16T23:00:00", "2026-02-17T00:00:00", "2026-03-02T04:00:00", "https://ak.hypergryph.com/news/4942", "https://prts.wiki/w/黑白糯芋糕"),
    source("mail_newyear_2026_6", "ap_supply_lt_100_2026_5", "手工宁神茶包", "2026-02-17T00:00:00", "2026-02-17T00:00:00", "2026-03-02T04:00:00", "https://ak.hypergryph.com/news/4942", "https://prts.wiki/w/手工宁神茶包"),
)
FIELDS = {"archive_id", "item_id", "name", "ap", "scheduled_at", "cohort_before", "mail_expires_at",
          "supply_expires_at", "announcement", "expiry_article"}


def catalog(data, *, sources=None):
    if data is None or not {"item_table", "display_meta_table"} <= set(data.manifest["tables"]):
        return {}
    display = data.table("display_meta_table")
    if "mailArchiveData" not in display:
        return {}
    try:
        return _catalog(data, display, SOURCES if sources is None else sources)
    except (DomainError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("邮件理智药缺少匹配的明确来源") from error


def _catalog(data, display, sources):
    archives = display["mailArchiveData"]["mailArchiveInfoDict"]
    if type(archives) is not dict:
        raise ValueError("邮件理智药目录非法")
    result, seen_archives = {}, set()
    for fact in sources:
        if (type(fact) is not dict or set(fact) != FIELDS
                or any(type(fact[k]) is not str or not 1 <= len(fact[k]) <= 512
                       for k in ("archive_id", "item_id", "name", "announcement", "expiry_article"))
                or any(type(fact[k]) is not int for k in ("ap", "scheduled_at", "cohort_before", "mail_expires_at", "supply_expires_at"))
                or not 1 <= fact["ap"] <= 2_000_000_000
                or not 0 <= fact["scheduled_at"] <= fact["cohort_before"] < fact["mail_expires_at"]
                       <= fact["supply_expires_at"] <= MAX_TIMESTAMP
                or fact["mail_expires_at"]-fact["scheduled_at"] != 7*86400
                or fact["archive_id"] in seen_archives
                or any(len(fact[k]) > 96 or any(c.isspace() for c in fact[k]) for k in ("archive_id", "item_id"))):
            raise ValueError("邮件理智药具体来源或期限非法")
        seen_archives.add(fact["archive_id"])
        row = archives.get(fact["archive_id"])
        if row is None:
            continue
        item = data.item(fact["item_id"])
        feature = data.table("item_table")["apSupplies"][fact["item_id"]]
        if (item.get("name") != fact["name"] or item.get("itemType") != "AP_SUPPLY"
                or type(feature) is not dict or set(feature) != {"id", "ap", "hasTs"}
                or feature["id"] != fact["item_id"] or type(feature["ap"]) is not int
                or feature["ap"] != fact["ap"] or feature["hasTs"] is not True
                or type(row) is not dict or set(row) != {"id", "type", "sortId", "displayReceiveTs", "year", "dateDelta",
                    "senderId", "title", "content", "rewardList"}
                or row.get("id") != fact["archive_id"] or row.get("type") != "NORMAL"
                or type(row["sortId"]) is not int or not 0 <= row["sortId"] <= 2_000_000_000
                or type(row["year"]) is not int or row["year"] != 0
                or type(row["dateDelta"]) is not int or row["dateDelta"] != -1
                or type(row.get("displayReceiveTs")) is not int or row["displayReceiveTs"] != fact["scheduled_at"]
                or type(row.get("title")) is not str or not 1 <= len(row["title"]) <= 256
                or type(row.get("content")) is not str or len(row["content"]) > 65536
                or type(row.get("senderId")) is not str or not 1 <= len(row["senderId"]) <= 64
                or not same_json_value(row.get("rewardList"), [{"id": fact["item_id"], "type": "AP_SUPPLY", "count": 1}])):
            raise ValueError("邮件理智药与具体导入数据不匹配")
        sender = display.get("mailSenderData", {}).get("senderDict", {}).get(row["senderId"])
        if sender is None:
            sender = {"charId": row["senderId"], "name": data.character(row["senderId"])["name"]}
        elif type(sender) is not dict or sender.get("senderId") != row["senderId"]:
            raise ValueError("邮件理智药发件人身份不匹配")
        binding = {"policy": POLICY, "gamedata_hash": data.manifest["hash"], "source": deepcopy(fact),
            "archive": deepcopy(row), "sender_reference": deepcopy(sender), "ap_feature": deepcopy(feature),
            "schedule_basis": "matched-display-times-with-announced-window-not-server-capture",
            "expiry_basis": "individually-checked-community-minute-precision",
            "expiry_second_policy": "end-of-announced-minute-inclusive"}
        result[fact["archive_id"]] = {**deepcopy(fact), "binding": binding, "hash": fingerprint(binding)}
    return result
