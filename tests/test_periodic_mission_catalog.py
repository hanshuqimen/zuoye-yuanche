"""Authored calendars and definitions; no client or official table fixture."""

import copy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from terralocal.server.gamedata.periodic_missions import PeriodicCatalog, catalog, count_target


def epoch(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


@pytest.fixture
def source():
    missions, groups, rewards, weekly = {}, {}, {}, {}
    for name, category, template, params in (("weekday", "DAILY", "BuyShopItem", ["1", "1"]),
        ("weekend", "DAILY", "ReceiveSocialPoint", ["1", "1"]),
        ("week", "WEEKLY", "StageWithAssistChar", ["1", "1", "5"])):
        ids = [name + "_1", name + "_2"]
        groups[name] = {"id": name, "type": category, "missionIds": ids, "period": None,
            "preMissionGroup": None, "rewards": None, "startTs": 0 if category == "WEEKLY" else -1,
            "endTs": 4_000_000_000 if category == "WEEKLY" else -1}
        for index, ident in enumerate(ids):
            actual = params.copy()
            actual[-1] = str(int(actual[-1]) + index)
            missions[ident] = {"id": ident, "type": category, "missionGroup": name,
                "template": template, "templateType": actual[0], "param": actual,
                "preMissionIds": [ids[0]] if index else None, "unlockCondition": None, "unlockParam": None,
                "rewards": None, "periodicalPoint": index + 1, "countEndTs": -1, "sortId": index}
            reward = {"id": ident + "_reward", "groupId": name + "_rewards", "type": category,
                "sortIndex": index + 1, "periodicalPointCost": index + 1,
                "rewards": [{"id": "gold", "type": "GOLD", "count": 100 * (index + 1)}]}
            if category == "WEEKLY":
                reward.update(beginTime=0, endTime=4_000_000_000)
            (weekly if category == "WEEKLY" else rewards)[reward["id"]] = reward
    table = {"missions": missions, "missionGroups": groups, "periodicalRewards": rewards,
        "weeklyRewards": weekly, "dailyMissionPeriodInfo": [{"startTime": 0, "endTime": 4_000_000_000,
            "tagState": None, "periodList": [
                {"missionGroupId": "weekday", "rewardGroupId": "weekday_rewards", "period": [1, 2, 3, 4, 5]},
                {"missionGroupId": "weekend", "rewardGroupId": "weekend_rewards", "period": [6, 7]}]}]}
    data = SimpleNamespace(manifest={"hash": "0" * 64, "tables": {"mission_table": "1" * 64}},
                           table=lambda key: table, item=lambda key: {"itemType": "GOLD"})
    return data, table


@pytest.mark.parametrize("template,params,expected", [
    ("CompleteStageAnyType", ["0", "75", "2"], 75),
    ("EnemyKillInAnyStage", ["0", "5000", "2"], 5000),
    ("StageWithEnemyKill", ["3", "5"], 5),
    ("StageWithAssistChar", ["1", "1", "5"], 5),
    ("UpgradeChar", ["0", "5"], 5),
    ("ReceiveSocialPoint", ["1", "5"], 5),
    ("BuyShopItem", ["1", "20"], 20),
    ("NormalGacha", ["0", "-1", "20"], 20),
    ("GainIntimacy", ["0", "100"], 100),
    ("ManufactureItem", ["1", "20"], 20),
    ("DeliveryOrder", ["1", "80"], 80),
    ("RecoverCharBaseAp", ["0", "80"], 80),
    ("VisitBuilding", ["0", "5"], 5)])
def test_template_specific_targets_do_not_treat_subtype_as_count(template, params, expected):
    assert count_target(template, params) == expected


@pytest.mark.parametrize("template,params", [("StageWithAssistChar", ["0", "1", "5"]),
    ("CompleteStageAnyType", ["0", "2", "4"]), ("NormalGacha", ["0", "5"]),
    ("ReceiveSocialPoint", ["1", "05"]), ("UpgradeChar", ["0", "-1"]),
    ("Unknown", ["0", "1"]), ("BuyShopItem", ["1", 1])])
def test_unknown_layouts_and_nonnumeric_targets_are_refused(template, params):
    with pytest.raises(ValueError):
        count_target(template, params)


def test_cn_four_am_weekend_and_monday_calendar_switches(source):
    data, _ = source
    compiled = PeriodicCatalog(data)
    # Friday UTC20 is Saturday CN04; Sunday UTC20 is Monday CN04.
    saturday = epoch("2026-12-18T20:00:00")
    monday = epoch("2026-12-20T20:00:00")
    assert compiled.selection("DAILY", saturday - 1)["group"]["id"] == "weekday"
    assert compiled.selection("DAILY", saturday)["group"]["id"] == "weekend"
    assert compiled.selection("DAILY", monday - 1)["group"]["id"] == "weekend"
    assert compiled.selection("DAILY", monday)["group"]["id"] == "weekday"
    assert compiled.selection("WEEKLY", monday)["missions"][0]["target"] == 5
    assert compiled.selection("DAILY", saturday)["missions"][1]["predecessors"] == ["weekend_1"]


def test_selection_is_a_frozen_definition_not_a_mutable_table_view(source):
    data, raw = source
    compiled = PeriodicCatalog(data)
    expected = compiled.selection("DAILY", epoch("2026-12-19T00:00:00"))
    candidate = copy.deepcopy(expected)
    candidate["rewards"][0]["items"][0]["count"] = 99999
    raw["missions"]["weekend_1"]["periodicalPoint"] = 99
    assert compiled.selection("DAILY", epoch("2026-12-19T00:00:00")) == expected
    assert expected["rewards"][0]["cost"] == 1 and expected["missions"][0]["point"] == 1


@pytest.mark.parametrize("change", ["overlap", "duplicate-weekday", "missing-weekday", "bad-reference",
    "cycle", "foreign-predecessor", "reward-order", "reward-type", "partial-tables", "template-subtype"])
def test_invalid_calendars_refs_cycles_and_reward_tiers_are_explicit(source, change):
    data, raw = source
    if change == "overlap":
        raw["dailyMissionPeriodInfo"].append(copy.deepcopy(raw["dailyMissionPeriodInfo"][0]))
    elif change == "duplicate-weekday":
        raw["dailyMissionPeriodInfo"][0]["periodList"][0]["period"].append(6)
    elif change == "missing-weekday":
        raw["dailyMissionPeriodInfo"][0]["periodList"][1]["period"].pop()
    elif change == "bad-reference":
        raw["dailyMissionPeriodInfo"][0]["periodList"][0]["missionGroupId"] = "not-defined"
    elif change == "cycle":
        raw["missions"]["weekday_1"]["preMissionIds"] = ["weekday_2"]
    elif change == "foreign-predecessor":
        raw["missions"]["weekday_1"]["preMissionIds"] = ["weekend_1"]
    elif change == "reward-order":
        raw["periodicalRewards"]["weekday_2_reward"]["sortIndex"] = 1
    elif change == "reward-type":
        raw["weeklyRewards"]["week_1_reward"]["rewards"][0]["type"] = "MATERIAL"
    elif change == "partial-tables":
        del raw["weeklyRewards"]
    else:
        raw["missions"]["weekday_1"]["templateType"] = "0"
    with pytest.raises(ValueError):
        PeriodicCatalog(data)


def test_optional_absence_and_closed_calendar_do_not_invent_a_default_pool(source):
    data, raw = source
    for key in ("dailyMissionPeriodInfo", "periodicalRewards", "weeklyRewards"):
        del raw[key]
    assert catalog(data) is None
    with pytest.raises(ValueError):
        PeriodicCatalog(data)


def test_closed_dates_and_unknown_categories_are_not_silently_activated(source):
    data, _ = source
    compiled = PeriodicCatalog(data)
    assert compiled.selection("DAILY", 4_000_000_001) is None
    assert compiled.selection("WEEKLY", 4_000_000_001) is None
    for category, at in (("GUIDE", 1), ("DAILY", -1), ("DAILY", True)):
        with pytest.raises(ValueError):
            compiled.selection(category, at)
