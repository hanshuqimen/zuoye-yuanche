"""Owned archive fixtures exercise explicit source and expiry joins."""
from copy import deepcopy

import pytest

from terralocal.server.gamedata.mail_supply_sources import SOURCES, catalog


class Data:
    def __init__(self):
        self.manifest = {"hash": "a"*64, "tables": {"item_table": "owned", "display_meta_table": "owned"}}
        self.tables = {"item_table": {"items": {}, "apSupplies": {}}, "display_meta_table": {
            "mailArchiveData": {"mailArchiveInfoDict": {}}, "mailSenderData": {
                "senderDict": {"owned": {"senderId": "owned", "senderName": "Owned sender"}}}}}
        for fact in SOURCES:
            self.tables["item_table"]["items"][fact["item_id"]] = {"name": fact["name"], "itemType": "AP_SUPPLY"}
            self.tables["item_table"]["apSupplies"][fact["item_id"]] = {"id": fact["item_id"], "ap": 100, "hasTs": True}
            self.archives[fact["archive_id"]] = {"id": fact["archive_id"], "type": "NORMAL", "sortId": 1,
                "displayReceiveTs": fact["scheduled_at"], "year": 0, "dateDelta": -1, "senderId": "owned",
                "title": "Owned QA gift", "content": "Owned text, not original mail content.",
                "rewardList": [{"id": fact["item_id"], "type": "AP_SUPPLY", "count": 1}]}

    @property
    def archives(self):
        return self.tables["display_meta_table"]["mailArchiveData"]["mailArchiveInfoDict"]

    def table(self, name):
        return self.tables[name]

    def item(self, name):
        return self.tables["item_table"]["items"][name]

    def character(self, name):
        raise KeyError(name)


@pytest.mark.parametrize("fact", SOURCES, ids=lambda r: r["archive_id"])
def test_specific_sources_bind_archive_item_sender_and_separate_deadlines(fact):
    data = Data()
    compiled = catalog(data)[fact["archive_id"]]
    assert compiled["scheduled_at"] < compiled["mail_expires_at"] < compiled["supply_expires_at"]
    assert compiled["scheduled_at"] <= compiled["cohort_before"]
    assert compiled["binding"]["archive"] == data.archives[fact["archive_id"]]
    assert compiled["binding"]["ap_feature"] == data.table("item_table")["apSupplies"][fact["item_id"]]
    old = deepcopy(compiled)
    data.archives[fact["archive_id"]]["content"] += " changed"
    assert compiled == old
    assert catalog(data)[fact["archive_id"]]["hash"] != old["hash"]


@pytest.mark.parametrize("damage", ["name", "type", "ap", "hasTs", "display-time", "boolean-count",
    "wrong-reward", "extra-archive-field", "sender", "missing-feature", "date-kind"])
def test_source_reference_corruption_is_rejected(damage):
    data = Data()
    fact = SOURCES[0]
    row = data.archives[fact["archive_id"]]
    item = data.item(fact["item_id"])
    feature = data.table("item_table")["apSupplies"][fact["item_id"]]
    if damage == "name":
        item["name"] = "Other name"
    elif damage == "type":
        item["itemType"] = "AP_ITEM"
    elif damage == "ap":
        feature["ap"] = 120
    elif damage == "hasTs":
        feature["hasTs"] = False
    elif damage == "display-time":
        row["displayReceiveTs"] += 1
    elif damage == "boolean-count":
        row["rewardList"][0]["count"] = True
    elif damage == "wrong-reward":
        row["rewardList"][0]["id"] = SOURCES[1]["item_id"]
    elif damage == "extra-archive-field":
        row["unknown"] = 0
    elif damage == "sender":
        row["senderId"] = "Unknown sender"
    elif damage == "missing-feature":
        data.table("item_table")["apSupplies"].pop(fact["item_id"])
    else:
        row["type"] = "BIRTHDAY"
    with pytest.raises(ValueError):
        catalog(data)


@pytest.mark.parametrize("damage", ["extra", "time-bool", "mail-lifetime", "cohort", "supply-expiry", "identity", "duplicate"])
def test_invalid_source_facts_are_not_silently_enabled(damage):
    data, fact = Data(), deepcopy(SOURCES[0])
    if damage == "extra":
        fact["unknown"] = 1
    elif damage == "time-bool":
        fact["scheduled_at"] = True
    elif damage == "mail-lifetime":
        fact["mail_expires_at"] += 1
    elif damage == "cohort":
        fact["cohort_before"] = fact["mail_expires_at"]
    elif damage == "supply-expiry":
        fact["supply_expires_at"] = fact["mail_expires_at"]-1
    elif damage == "identity":
        fact["archive_id"] = " "+fact["archive_id"]
    with pytest.raises(ValueError):
        catalog(data, sources=[fact, fact] if damage == "duplicate" else [fact])


def test_same_item_can_have_two_explicit_sources_and_different_deadlines():
    data, first = Data(), deepcopy(SOURCES[0])
    second = {**deepcopy(first), "archive_id": "owned_other_source", "supply_expires_at": first["supply_expires_at"]+86400}
    data.archives[second["archive_id"]] = {**deepcopy(data.archives[first["archive_id"]]), "id": second["archive_id"]}
    result = catalog(data, sources=[first, second])
    assert len(result) == 2 and {r["item_id"] for r in result.values()} == {first["item_id"]}
    assert len({r["supply_expires_at"] for r in result.values()}) == 2
    assert len({r["hash"] for r in result.values()}) == 2


@pytest.mark.parametrize("missing", ["data", "table", "family", "entries"])
def test_missing_optional_source_family_produces_no_delivery_rules(missing):
    data = Data()
    if missing == "data":
        data = None
    elif missing == "table":
        data.manifest["tables"].pop("display_meta_table")
    elif missing == "family":
        data.table("display_meta_table").pop("mailArchiveData")
    else:
        data.archives.clear()
    assert catalog(data) == {}
