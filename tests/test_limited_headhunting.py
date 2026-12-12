"""Owned LIMITED records, independent from official downloadable game files."""

import hashlib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from terralocal.server.domain import standard_headhunting
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.headhunting_rules import HeadHuntingRules
from tools.research.import_headhunting_rules import freeze_loaded

POOL = "LIMITED_QA"


def fixture_data():
    chars, items, roster = {}, {}, {}
    for rarity, count in ((2, 2), (3, 2), (4, 4), (5, 5)):
        ids = [f"char_limited_qa_{rarity}_{i}" for i in range(count)]
        roster[rarity] = ids
        for char in ids:
            chars[char] = {"rarity": f"TIER_{rarity + 1}", "potentialItemId": "token_" + char}
            items["token_" + char] = {"itemType": "MATERIAL"}
    items["coin_qa"] = {"itemType": "LMTGS_COIN"}
    items["EPGS_COIN"] = {"itemType": "EPGS_COIN"}
    definition = {"gachaPoolId": POOL, "gachaRuleType": "LIMITED", "openTime": 100,
        "endTime": 1000, "guarantee5Avail": 1, "guarantee5Count": 10, "LMTGSID": "coin_qa",
        "limitParam": {"version": 0, "freeCount": 300, "hasFreeChar": True, "limitedCharId": roster[5][0]}}
    table = {"gachaPoolClient": [definition], "freeGacha": [
        {"poolId": POOL, "openTime": 100, "endTime": 1000, "freeCount": 1}]}
    info = {"availCharInfo": {"perAvailList": [{"rarityRank": r, "charIdList": ids, "totalPercent": rate}
        for (r, ids), rate in zip(roster.items(), (.4, .5, .08, .02), strict=True)]},
        "upCharInfo": {"perCharList": [{"rarityRank": 5, "charIdList": roster[5][:2], "percent": .35, "count": 2},
            {"rarityRank": 4, "charIdList": roster[4][:1], "percent": .5, "count": 1}]},
        "limitedChar": roster[5][:1], "weightUpCharInfoList": [{"rarityRank": 5, "charId": roster[5][2], "weight": 500}],
        "gachaObjList": [{"gachaObject": "AVAIL_CHAR", "type": 0, "imageType": 0, "param": None}]}
    shop = {"ls": [{"gachaPoolId": POOL, "LMTGSId": "coin_qa", "startTime": 100, "endTime": 1100}]}
    data = SimpleNamespace(manifest={"hash": "a" * 64}, constants={"advancedGachaCrystalCost": 600, "LMTGSToEPGSRatio": 6}, shop=shop,
        table=lambda key: shop if key == "shop_client_table" else table, character=lambda key: chars[key], item=lambda key: items[key],
        rarity=lambda char: int(char["rarity"][-1]) - 1)
    detail = {"detailInfo": info, "gachaObjGroupType": 0, "hasRateUp": False}
    return data, table, chars, items, detail


def compile_rule(data, detail):
    model = HeadHuntingRules.model_validate({"schema_version": 1, "gamedata_hash": data.manifest["hash"],
        "source_url": "fixture://owned-limited-records", "source_sha256": "b" * 64,
        "pools": {POOL: {"rule_type": "LIMITED", "detail": detail}}})
    return model.validate_data(data)[POOL]


@pytest.mark.parametrize("version,extra,quota", [(0, False, 0), (0, False, 1), (0, True, 1), (1, True, 1)])
def test_concrete_metadata_binds_separate_pity_coin_free_window_and_extra(version, extra, quota):
    data, table, _, _, detail = fixture_data()
    table["gachaPoolClient"][0]["limitParam"].update(version=version, hasFreeChar=extra, freeCount=300 if extra else 0)
    table["freeGacha"][0]["freeCount"] = quota
    rule = compile_rule(data, detail)
    assert rule["group"] == "LIMITED_" + POOL
    assert rule["up_rates"] == {5: 7000, 4: 5000}
    assert rule["limited"] == {"version": version, "extra_count": 300 if extra else 0,
        "extra_char": "char_limited_qa_5_0", "extra_enabled": extra, "coin": "coin_qa",
        "weights": {"char_limited_qa_5_2": 500}, "free_start": 100, "free_end": 1000, "free_quota": quota,
        "coin_start": 100, "coin_end": 1100, "conversion_ratio": 6}


@pytest.mark.parametrize("damage", ["version", "version-one-disabled", "extra-count", "extra-bool", "unknown-key",
    "wrong-target", "missing-limited", "other-mode", "wrong-coin", "unknown-coin", "weight-up",
    "weight-duplicate", "weight-rarity", "weight-number", "weight-bool", "weight-unknown",
    "free-missing", "free-duplicate", "free-outside", "free-number", "free-bool", "free-time-bool"])
def test_invalid_rule_cannot_be_accepted_as_a_standard_pool(damage):
    data, table, _, items, detail = fixture_data()
    definition, info = table["gachaPoolClient"][0], detail["detailInfo"]
    param, weight, free = definition["limitParam"], info["weightUpCharInfoList"][0], table["freeGacha"][0]
    if damage == "version":
        param["version"] = 2
    elif damage == "version-one-disabled":
        param.update(version=1, hasFreeChar=False, freeCount=0)
    elif damage == "extra-count":
        param["freeCount"] = 299
    elif damage == "extra-bool":
        param["hasFreeChar"] = 1
    elif damage == "unknown-key":
        param["unknown"] = 1
    elif damage == "wrong-target":
        param["limitedCharId"] = "char_limited_qa_5_1"
    elif damage == "missing-limited":
        info["limitedChar"] = []
    elif damage == "other-mode":
        definition["linkageParam"] = {"guaranteeTarget6Count": 120}
    elif damage == "wrong-coin":
        items["coin_qa"]["itemType"] = "GOLD"
    elif damage == "unknown-coin":
        definition["LMTGSID"] = "unknown"
    elif damage == "weight-up":
        weight["charId"] = "char_limited_qa_5_0"
    elif damage == "weight-duplicate":
        info["weightUpCharInfoList"].append(dict(weight))
    elif damage == "weight-rarity":
        weight["rarityRank"] = 4
    elif damage == "weight-number":
        weight["weight"] = 400
    elif damage == "weight-bool":
        weight["weight"] = True
    elif damage == "weight-unknown":
        weight["charId"] = "missing"
    elif damage == "free-missing":
        table["freeGacha"] = []
    elif damage == "free-duplicate":
        table["freeGacha"].append(dict(free))
    elif damage == "free-outside":
        free["endTime"] = 1001
    elif damage == "free-number":
        free["freeCount"] = 2
    elif damage == "free-bool":
        free["freeCount"] = True
    else:
        free["openTime"] = True
    with pytest.raises(ValueError):
        compile_rule(data, detail)


def test_optional_four_star_and_absent_historical_weight_are_explicit():
    data, _, _, _, detail = fixture_data()
    info = detail["detailInfo"]
    info["weightUpCharInfoList"] = None
    info["upCharInfo"]["perCharList"].append({"rarityRank": 3,
        "charIdList": ["char_limited_qa_3_0"], "percent": .2, "count": 1})
    rule = compile_rule(data, detail)
    assert rule["limited"]["weights"] == {}
    assert rule["up_rates"][3] == 2000


def test_loaded_compilation_has_no_file_or_download_checks_and_owns_its_input(monkeypatch):
    data, _, _, _, detail = fixture_data()
    rows = [{"gachaPoolId": POOL, "gachaPoolDetail": {**detail,
        "playerDataDelta": {"modified": {}, "deleted": {}}, "unused": "not persisted"}}]

    def forbidden(*args, **kwargs):
        raise AssertionError("Loaded compilation must not access files or checksum downloads")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(hashlib, "file_digest", forbidden)
    rules = freeze_loaded(rows, data, [POOL], source_identity="b" * 64, source_url="fixture://owned")
    assert set(rules.pools[POOL].detail) == {"detailInfo", "gachaObjGroupType", "hasRateUp"}
    detail["detailInfo"]["limitedChar"].clear()
    assert rules.pools[POOL].detail["detailInfo"]["limitedChar"] == ["char_limited_qa_5_0"]


def test_bound_pool_still_requires_its_concrete_opening_window():
    data, _, _, _, detail = fixture_data()
    rule = compile_rule(data, detail)
    data.headhunting = SimpleNamespace(pools={POOL: rule}, normal={POOL: {}}, newcomer={}, default_newcomer=None)
    ctx = SimpleNamespace(data=data, now=500, rows=lambda entity: [])
    assert standard_headhunting.require_pool(ctx, POOL) == rule
    ctx.now = 1001
    with pytest.raises(DomainError, match="结束"):
        standard_headhunting.require_pool(ctx, POOL)


@pytest.mark.parametrize("damage",["missing","duplicate","wrong-coin","wrong-pool","short-end","late-start",
    "bool-time","ratio","model"])
def test_contract_schedule_and_model_are_bound_before_any_draw(damage):
    data,_,_,items,detail=fixture_data()
    row=data.shop["ls"][0]
    if damage=="missing":
        data.shop["ls"]=[]
    elif damage=="duplicate":
        data.shop["ls"].append(dict(row))
    elif damage=="wrong-coin":
        row["LMTGSId"]="other"
    elif damage=="wrong-pool":
        row["gachaPoolId"]="other"
    elif damage=="short-end":
        row["endTime"]=999
    elif damage=="late-start":
        row["startTime"]=101
    elif damage=="bool-time":
        row["endTime"]=True
    elif damage=="ratio":
        data.constants["LMTGSToEPGSRatio"]=True
    else:
        items["EPGS_COIN"]["itemType"]="MATERIAL"
    with pytest.raises(ValueError):
        compile_rule(data,detail)


def test_existing_standard_pool_is_not_rebound_to_limited_pity():
    data, table, _, _, detail = fixture_data()
    standard = {**deepcopy(table["gachaPoolClient"][0]), "gachaPoolId": "DOUBLE_QA", "gachaRuleType": "DOUBLE"}
    standard.pop("limitParam")
    standard.pop("LMTGSID")
    table["gachaPoolClient"].append(standard)
    normal_detail = deepcopy(detail)
    info = normal_detail["detailInfo"]
    info["limitedChar"] = None
    info["weightUpCharInfoList"] = None
    info["upCharInfo"]["perCharList"] = [
        {"rarityRank": 5, "charIdList": ["char_limited_qa_5_0", "char_limited_qa_5_1"], "percent": .25, "count": 2},
        {"rarityRank": 4, "charIdList": [f"char_limited_qa_4_{i}" for i in range(3)], "percent": 1/6, "count": 3}]
    rows = [{"gachaPoolId": POOL, "gachaPoolDetail": detail},
            {"gachaPoolId": "DOUBLE_QA", "gachaPoolDetail": normal_detail}]
    old = freeze_loaded(rows, data, ["DOUBLE_QA"], source_identity="b" * 64).validate_data(data)
    new = freeze_loaded(rows, data, [POOL, "DOUBLE_QA"], source_identity="b" * 64).validate_data(data)
    assert new["DOUBLE_QA"] == old["DOUBLE_QA"] and new["DOUBLE_QA"]["group"] == "STANDARD"


@pytest.mark.parametrize("damage", ["duplicate", "missing-detail", "detail-fields", "missing-pool", "empty-selection"])
def test_loaded_source_reports_incomplete_selected_records_without_mutating_input(damage):
    data, _, _, _, detail = fixture_data()
    rows, selected = [{"gachaPoolId": POOL, "gachaPoolDetail": detail}], [POOL]
    if damage == "duplicate":
        rows *= 2
    elif damage == "missing-detail":
        rows[0].pop("gachaPoolDetail")
    elif damage == "detail-fields":
        rows[0]["gachaPoolDetail"] = {"detailInfo": {}}
    elif damage == "missing-pool":
        selected = ["MISSING_QA"]
    else:
        selected = []
    before = deepcopy(rows)
    with pytest.raises(ValueError):
        freeze_loaded(rows, data, selected, source_identity="b" * 64)
    assert rows == before
