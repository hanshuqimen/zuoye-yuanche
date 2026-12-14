"""Explicit announcement facts joined to the selected item, sender and pool data."""

from copy import deepcopy
from datetime import datetime

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS

POLICY = "announcement-mail-delivery-v1"
SENDER = "rhodes_island"


def cst(value):
    return int(datetime.fromisoformat(value + "+08:00").timestamp())


SOURCES = (
    {"id": "persona3-2026-daily", "url": "https://ak.hypergryph.com/news/9681",
     "first": cst("2026-09-04T12:00:00"), "count": 10, "interval": 86400,
     "expires": cst("2026-09-18T00:00:00"), "cohort": "local-before-each-send",
     "title": "联动每日寻访凭证", "pool": "LINKAGE_77_0_1",
     "rewards": [("LINKAGE_TKT_GACHA_7701", "LINKAGE_TKT_GACHA", "一逢满月寻访凭证", 1)]},
    {"id": "newsletter-49-2025", "url": "https://ak.hypergryph.com/news/5144",
     "first": cst("2025-01-11T17:00:00"), "count": 1, "interval": 0,
     "expires": cst("2025-01-18T17:00:00"), "cohort": "announced-before-send",
     "title": "制作组通讯49奖励", "pool": None,
     "rewards": [("4003", "DIAMOND_SHD", "合成玉", 200), ("31083", "MATERIAL", "环烃聚质", 5)]},
    {"id": "newsletter-52-2025", "url": "https://ak.hypergryph.com/news/5131",
     "first": cst("2025-04-19T17:00:00"), "count": 1, "interval": 0,
     "expires": cst("2025-04-26T17:00:00"), "cohort": "announced-before-send",
     "title": "制作组通讯52奖励", "pool": None,
     "rewards": [("4003", "DIAMOND_SHD", "合成玉", 200), ("30023", "MATERIAL", "糖组", 5)]},
    {"id": "newsletter-55-2025", "url": "https://ak.hypergryph.com/news/0722",
     "first": cst("2025-07-19T17:00:00"), "count": 1, "interval": 0,
     "expires": cst("2025-07-26T17:00:00"), "cohort": "announced-before-send",
     "title": "制作组通讯55奖励", "pool": None,
     "rewards": [("4003", "DIAMOND_SHD", "合成玉", 200), ("30063", "MATERIAL", "全新装置", 5)]},
)


def catalog(data, *, sources=None):
    if data is None or not {"item_table", "display_meta_table"} <= set(data.manifest["tables"]):
        return {}
    display = data.table("display_meta_table")
    if "mailSenderData" not in display:
        return {}  # An optional client family has not been imported.
    sender = display["mailSenderData"].get("senderDict", {}).get(SENDER)
    if type(sender) is not dict or sender.get("senderId") != SENDER:
        raise ValueError("公告邮件缺少匹配的发件人目录")
    items, result = data.table("item_table")["items"], {}
    for source in SOURCES if sources is None else sources:
        if (type(source["id"]) is not str or not 1 <= len(source["id"]) <= 96 or source["id"] in result
                or type(source["count"]) is not int or not 1 <= source["count"] <= 366
                or any(type(source[k]) is not int for k in ("first", "interval", "expires"))
                or source["interval"] < 0 or source["count"] > 1 and source["interval"] <= 0
                or not 0 <= source["first"] <= source["first"] + (source["count"]-1) * source["interval"]
                       < source["expires"] <= MAX_TIMESTAMP
                or source["cohort"] not in {"announced-before-send", "local-before-each-send"}):
            raise ValueError("公告邮件日程或资格非法")
        if not all(ident in items for ident, *_ in source["rewards"]):
            continue
        rewards, references = [], {}
        for ident, kind, name, count in source["rewards"]:
            row = data.item(ident)
            if (row.get("name") != name or row["itemType"] != kind or type(count) is not int
                    or not 1 <= count <= 2_000_000_000 or ident in references
                    or kind not in {"DIAMOND_SHD", "MATERIAL", "GOLD"} | KINDS):
                raise ValueError("公告邮件奖励与实际物品不匹配")
            rewards.append({"id": ident, "type": kind, "count": count})
            references[ident] = {"name": name, "type": kind}
        pool, voucher = None, None
        if source["pool"] is not None:
            if "gacha_table" not in data.manifest["tables"]:
                raise ValueError("公告邮件专用券缺少卡池表")
            pool = next((p for p in data.table("gacha_table").get("gachaPoolClient", [])
                         if p["gachaPoolId"] == source["pool"]), None)
            if pool is None or len(rewards) != 1:
                raise ValueError("公告邮件缺少明确的专用卡池")
            voucher = data.timed_gacha_vouchers.get(rewards[0]["id"])
            if (voucher is None or voucher["pool"] != source["pool"] or voucher["draws"] != 1
                    or pool["gachaRuleType"] != "LINKAGE"
                    or not pool["openTime"] <= source["first"] < source["expires"] <= voucher["expires"] <= pool["endTime"]):
                raise ValueError("公告投递时间、邮件期限和专用券期限不匹配")
        elif any(r["type"] in KINDS for r in rewards):
            raise ValueError("公告专用券必须明确指定卡池")
        slots = [source["first"] + day * source["interval"] for day in range(source["count"])]
        binding = {"policy": POLICY, "source": source["id"], "url": source["url"],
            "slots": slots, "expires": source["expires"], "cohort": source["cohort"],
            "title": source["title"], "body": "本封邮件提供本期奖励，请在有效期内领取。",
            "sender": SENDER, "sender_data": deepcopy(sender), "rewards": rewards,
            "item_references": references, "pool": deepcopy(pool), "voucher": deepcopy(voucher)}
        result[source["id"]] = {**binding, "binding": binding, "hash": fingerprint(binding)}
    if sources is None:
        from terralocal.server.gamedata.mail_supply_sources import catalog as supply_catalog

        supply_rules = getattr(data, "mail_supply_sources", None)
        for archive_id, source in (supply_catalog(data) if supply_rules is None else supply_rules).items():
            archive = source["binding"]["archive"]
            ident = "archive-"+archive_id
            if ident in result or len(ident) > 96:
                raise ValueError("具体邮件来源与公告目录冲突")
            binding = {"policy": POLICY, "source": ident, "url": source["announcement"],
                "slots": [source["scheduled_at"]], "expires": source["mail_expires_at"],
                "cohort": "announced-fixed-cutoff", "cohort_before": source["cohort_before"],
                "title": archive["title"], "body": archive["content"], "sender": archive["senderId"],
                "sender_data": deepcopy(source["binding"]["sender_reference"]),
                "rewards": deepcopy(archive["rewardList"]),
                "item_references": {source["item_id"]: {"name": source["name"], "type": "AP_SUPPLY"}},
                "pool": None, "voucher": None, "archive_id": archive_id, "supply_source_hash": source["hash"]}
            result[ident] = {**binding, "binding": binding, "hash": fingerprint(binding)}
    return result


def envelope(rule, slot):
    return {"title": rule["title"] + (f"（{slot}/{len(rule['slots'])}）" if len(rule["slots"]) > 1 else ""),
            "body": rule["body"], "sender": rule["sender"], "rewards": deepcopy(rule["rewards"]),
            "created_at": rule["slots"][slot-1], "expires_at": rule["expires"]}
