"""Own authored periodic table shared by isolated transaction fixtures."""


def mission_table():
    missions, groups, daily_rewards, weekly_rewards = {}, {}, {}, {}
    templates = [("clear", "CompleteStageAnyType", ["0", "1", "2"]),
        ("clear_more", "CompleteStageAnyType", ["0", "2", "2"]),
        ("kills", "EnemyKillInAnyStage", ["0", "100", "2"]),
        ("support", "StageWithAssistChar", ["1", "1", "1"]),
        ("upgrade", "UpgradeChar", ["0", "1"]), ("buy", "BuyShopItem", ["1", "1"]),
        ("credit", "ReceiveSocialPoint", ["1", "1"]), ("recruit", "NormalGacha", ["0", "-1", "1"]),
        ("base", "ManufactureItem", ["1", "1"])]
    for name, category in (("weekday", "DAILY"), ("weekend", "DAILY"), ("week", "WEEKLY")):
        ids = [name + "_" + label for label, _, _ in templates]
        groups[name] = {"id": name, "type": category, "missionIds": ids, "period": None,
            "preMissionGroup": None, "rewards": None, "startTs": 0 if category == "WEEKLY" else -1,
            "endTs": 4_000_000_000 if category == "WEEKLY" else -1}
        for index, (label, template, params) in enumerate(templates):
            value = params.copy()
            if category == "WEEKLY" and template == "StageWithAssistChar":
                value[-1] = "5"
            ident = name + "_" + label
            missions[ident] = {"id": ident, "type": category, "missionGroup": name,
                "template": template, "templateType": value[0], "param": value, "sortId": index,
                "preMissionIds": [name + "_clear"] if label == "clear_more" else None,
                "unlockCondition": None, "unlockParam": None, "rewards": None,
                "periodicalPoint": 1, "countEndTs": -1}
        reward = {"id": name + "_reward", "groupId": name + "_rewards", "type": category,
            "sortIndex": 1, "periodicalPointCost": 1,
            "rewards": [{"id": "4001", "type": "GOLD", "count": 500}]}
        if category == "WEEKLY":
            reward.update(beginTime=0, endTime=4_000_000_000)
        (weekly_rewards if category == "WEEKLY" else daily_rewards)[reward["id"]] = reward
    return {"missions": missions, "missionGroups": groups, "periodicalRewards": daily_rewards,
        "weeklyRewards": weekly_rewards, "dailyMissionPeriodInfo": [{"startTime": 0, "endTime": 4_000_000_000,
        "tagState": None, "periodList": [
            {"missionGroupId": "weekday", "rewardGroupId": "weekday_rewards", "period": [1, 2, 3, 4, 5]},
            {"missionGroupId": "weekend", "rewardGroupId": "weekend_rewards", "period": [6, 7]}]}]}


def reward_mission_table():
    table = mission_table()
    for name, category, key in (("weekday", "DAILY", "periodicalRewards"),
                                ("weekend", "DAILY", "periodicalRewards"),
                                ("week", "WEEKLY", "weeklyRewards")):
        original = table[key][name + "_reward"]
        second = {**original, "id": name + "_second", "sortIndex": 2, "periodicalPointCost": 2,
            "rewards": [{"id": "material", "type": "MATERIAL", "count": 2}]}
        if category == "WEEKLY":
            second["rewards"].append({"id": "ap_supply_test", "type": "AP_SUPPLY", "count": 2})
        table[key][second["id"]] = second
    return table
