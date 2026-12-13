"""Owned activity data: references, duplicate rewards and choice topology."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from terralocal.server.gamedata.activity_checkin import catalog


def day(index, items, *, dynamic=False):
    return {
        "order": index + 1,
        "itemList": items,
        "isDynItem": dynamic,
        "color": 0,
        "keyItem": 0,
        "showItemOrder": 0,
    }


def fixture_data():
    items = {"coin": {"itemType": "GOLD"}, "ap": {"itemType": "AP_SUPPLY"}, "furniture": {"itemType": "FURN"}}
    body = {
        "checkInList": {
            "0": day(0, [{"id": "coin", "type": "GOLD", "count": 1}]),
            "1": day(1, [{"id": "ap", "type": "AP_SUPPLY", "count": 2}]),
        },
        "apSupplyOutOfDateDict": {"ap": 400000},
        "dynCheckInData": None,
        "extraCheckinList": None,
    }
    table = {
        "activity": {"CHECKIN_ONLY": {"qa": body}},
        "basicInfo": {
            "qa": {
                "id": "qa",
                "type": "CHECKIN_ONLY",
                "startTime": 100,
                "endTime": 300000,
                "rewardEndTime": 300000,
            }
        },
    }
    tables = {
        "activity_table": table,
        "item_table": {"apSupplies": {"ap": {"id": "ap", "hasTs": True, "ap": 120}}},
    }
    data = SimpleNamespace(
        manifest={"tables": {k: 1 for k in tables}},
        table=tables.__getitem__,
        item=items.__getitem__,
        timed_gacha_vouchers={},
    )
    return data, table, body, tables


def dynamic(body):
    body["checkInList"]["1"] = day(1, [], dynamic=True)
    options = {
        key: {
            "isStart": key == "start",
            "optionCompleteDesc": None,
            "optionDesc": None,
            "showImageId1": None,
            "showImageId2": None,
        }
        for key in ("start", "middle", "left", "right")
    }

    def branch(node, depth, children):
        return {
            "preOption": node,
            "showDay": depth,
            "optionList": children,
            "questionDesc": "QA",
            "spOrderCompleteDesc": "",
            "spOrderDesc": "",
            "spOrderIconId": "",
        }

    body["dynCheckInData"] = {
        "initOption": "start",
        "constData": {},
        "dynOptionDict": options,
        "dynCheckInDict": {
            "start": branch("start", 0, ["middle"]),
            "middle": branch("middle", 1, ["left", "right"]),
        },
        "dynItemDict": {
            "left": [{"id": "coin", "type": "GOLD", "count": 2}],
            "right": [{"id": "furniture", "type": "FURN", "count": 1}],
        },
    }


def test_actual_duplicate_source_rows_are_preserved_with_detached_binding():
    data, table, body, _ = fixture_data()
    body["checkInList"]["0"]["itemList"] *= 2
    value = catalog(data)["qa"]
    original = deepcopy(value)
    assert len(value["days"]["0"]["itemList"]) == 2
    assert value["ap_values"] == {"ap": 120}
    table["basicInfo"]["qa"]["startTime"] += 1
    body["checkInList"]["0"]["itemList"][0]["count"] += 1
    assert value == original and catalog(data)["qa"]["hash"] != original["hash"]


@pytest.mark.parametrize(
    "damage",
    [
        "start-bool",
        "type",
        "end",
        "gap",
        "order",
        "count-bool",
        "negative",
        "unknown-kind",
        "wrong-kind",
        "ap-missing-expiry",
        "ap-no-definition",
        "ap-permanent",
        "ap-expiry-before-end",
        "ap-amount-bool",
        "empty-static",
        "dynamic-without-graph",
        "extra-date",
        "extra-count",
        "unknown-field",
    ],
)
def test_invalid_catalog_cannot_publish_claimable_days(damage):
    data, table, body, tables = fixture_data()
    first = body["checkInList"]["0"]
    if damage == "start-bool":
        table["basicInfo"]["qa"]["startTime"] = True
    elif damage == "type":
        table["basicInfo"]["qa"]["type"] = "LOGIN_ONLY"
    elif damage == "end":
        table["basicInfo"]["qa"]["rewardEndTime"] += 1
    elif damage == "gap":
        body["checkInList"]["3"] = body["checkInList"].pop("1")
    elif damage == "order":
        first["order"] = 2
    elif damage == "count-bool":
        first["itemList"][0]["count"] = True
    elif damage == "negative":
        first["itemList"][0]["count"] = -1
    elif damage == "unknown-kind":
        first["itemList"][0]["type"] = "UNMATCHED"
    elif damage == "wrong-kind":
        first["itemList"][0]["type"] = "DIAMOND"
    elif damage == "ap-missing-expiry":
        body["apSupplyOutOfDateDict"] = {}
    elif damage == "ap-no-definition":
        tables["item_table"]["apSupplies"] = {}
    elif damage == "ap-permanent":
        tables["item_table"]["apSupplies"]["ap"]["hasTs"] = False
    elif damage == "ap-expiry-before-end":
        body["apSupplyOutOfDateDict"]["ap"] = 200
    elif damage == "ap-amount-bool":
        tables["item_table"]["apSupplies"]["ap"]["ap"] = True
    elif damage == "empty-static":
        first["itemList"] = []
    elif damage == "dynamic-without-graph":
        first.update(isDynItem=True, itemList=[])
    elif damage.startswith("extra"):
        body["extraCheckinList"] = [
            {
                "order": 1,
                "relativeData": 1,
                "absolutData": 100,
                "adTip": "",
                "blessing": "",
                "itemList": [{"id": "coin", "type": "GOLD", "count": 2}],
            }
        ]
        body["extraCheckinList"][0]["absolutData" if damage == "extra-date" else "relativeData"] = 0
    else:
        body["future_rule"] = {}
    with pytest.raises(ValueError):
        catalog(data)


@pytest.mark.parametrize(
    "damage",
    [None, "cycle", "unreachable", "wrong-day", "missing-leaf", "not-dynamic", "bad-start", "stray-dynamic"],
)
def test_choice_graph_cannot_grant_unreachable_or_early_leaf(damage):
    data, _, body, _ = fixture_data()
    dynamic(body)
    d = body["dynCheckInData"]
    if damage == "cycle":
        d["dynCheckInDict"]["middle"]["optionList"] = ["start"]
    elif damage == "unreachable":
        d["dynOptionDict"]["extra"] = deepcopy(d["dynOptionDict"]["left"])
    elif damage == "wrong-day":
        d["dynCheckInDict"]["middle"]["showDay"] = 0
    elif damage == "missing-leaf":
        del d["dynItemDict"]["left"]
    elif damage == "not-dynamic":
        body["checkInList"]["1"]["isDynItem"] = False
    elif damage == "bad-start":
        d["dynOptionDict"]["left"]["isStart"] = True
    elif damage == "stray-dynamic":
        body["checkInList"]["0"].update(isDynItem=True, itemList=[])
    if damage is None:
        assert catalog(data)["qa"]["dynamic"] == d
    else:
        with pytest.raises(ValueError):
            catalog(data)


def test_optional_family_absence_never_creates_a_calendar_reward():
    data, table, _, _ = fixture_data()
    del table["activity"]["CHECKIN_ONLY"]
    assert catalog(data) == catalog(None) == {}
