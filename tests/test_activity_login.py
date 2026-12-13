"""Owned login-activity catalog fixtures; no downloaded files or file hashes."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from terralocal.server.gamedata.activity_login import catalog


def fixture_data():
    activity={"activity":{"LOGIN_ONLY":{"qa_login":{"description":"Owned QA","apSupplyOutOfDateDict":{},
        "itemList":[{"id":"qa_ticket","type":"LINKAGE_TKT_GACHA_10","count":1},
                    {"id":"qa_avatar","type":"PLAYER_AVATAR","count":1},
                    {"id":"4001","type":"GOLD","count":10}]}}},
        "basicInfo":{"qa_login":{"id":"qa_login","type":"LOGIN_ONLY","startTime":100,"endTime":200,"rewardEndTime":200}}}
    display={"playerAvatarData":{"avatarList":[{"avatarId":"qa_avatar","avatarStartTs":100}]}}
    tables={"activity_table":activity,"display_meta_table":display}
    items={"qa_ticket":{"itemType":"LINKAGE_TKT_GACHA_10"},"4001":{"itemType":"GOLD"}}
    data=SimpleNamespace(manifest={"tables":{k:1 for k in tables}},table=tables.__getitem__,item=items.__getitem__,
        timed_gacha_vouchers={"qa_ticket":{"expires":200}})
    return data,activity,display,items


def test_catalog_preserves_exact_rewards_window_and_full_binding():
    data,activity,_,_=fixture_data()
    result=catalog(data)
    rule=result["qa_login"]
    assert (rule["start"],rule["end"])==(100,200)
    assert rule["rewards"]==activity["activity"]["LOGIN_ONLY"]["qa_login"]["itemList"]
    assert rule["avatar_starts"]=={"qa_avatar":100}
    assert rule["binding"]["basic"]==activity["basicInfo"]["qa_login"]
    original=deepcopy(rule)
    activity["activity"]["LOGIN_ONLY"]["qa_login"]["itemList"][2]["count"]=11
    assert result["qa_login"]==original
    assert catalog(data)["qa_login"]["hash"]!=original["hash"]


@pytest.mark.parametrize("damage",["missing-basic","other-type","wrong-id","bool-start","bad-window","grace-window",
    "unknown-body-key","timed-ap","empty-rewards","duplicate","bool-count","negative","unsupported-kind",
    "wrong-item-kind","unknown-item","missing-avatar","avatar-count","avatar-time","missing-voucher","voucher-expired"])
def test_invalid_or_unobserved_catalog_cannot_enable_a_reward(damage):
    data,activity,display,items=fixture_data()
    body=activity["activity"]["LOGIN_ONLY"]["qa_login"]
    basic=activity["basicInfo"]["qa_login"]
    if damage=="missing-basic":
        activity["basicInfo"]={}
    elif damage=="other-type":
        basic["type"]="CHECKIN_ONLY"
    elif damage=="wrong-id":
        basic["id"]="qa_other"
    elif damage=="bool-start":
        basic["startTime"]=True
    elif damage=="bad-window":
        basic["startTime"]=200
    elif damage=="grace-window":
        basic["rewardEndTime"]=201
    elif damage=="unknown-body-key":
        body["choice"]="unobserved"
    elif damage=="timed-ap":
        body["apSupplyOutOfDateDict"]={"qa_ap":200}
    elif damage=="empty-rewards":
        body["itemList"]=[]
    elif damage=="duplicate":
        body["itemList"].append(deepcopy(body["itemList"][0]))
    elif damage=="bool-count":
        body["itemList"][0]["count"]=True
    elif damage=="negative":
        body["itemList"][0]["count"]=-1
    elif damage=="unsupported-kind":
        body["itemList"][0]["type"]="UNOBSERVED"
    elif damage=="wrong-item-kind":
        items["4001"]["itemType"]="MATERIAL"
    elif damage=="unknown-item":
        del items["4001"]
    elif damage=="missing-avatar":
        display["playerAvatarData"]["avatarList"]=[]
    elif damage=="avatar-count":
        body["itemList"][1]["count"]=2
    elif damage=="avatar-time":
        display["playerAvatarData"]["avatarList"][0]["avatarStartTs"]="100"
    elif damage=="missing-voucher":
        data.timed_gacha_vouchers={}
    else:
        data.timed_gacha_vouchers["qa_ticket"]["expires"]=199
    with pytest.raises(ValueError):
        catalog(data)


def test_absent_family_never_fabricates_an_event():
    data,activity,_,_=fixture_data()
    del activity["activity"]["LOGIN_ONLY"]
    assert catalog(data)=={}
    assert catalog(None)=={}
