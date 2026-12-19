"""Authored roster/source conditions, kept separate from GUIDE grant fixtures."""
import copy


def add_roster_tasks(tables):
    table = tables["mission_table"]

    def add(ident, template, params, *, category="SUB", prior=None, gate=None):
        group = "roster_" + ident
        table["missions"][ident] = {"id": ident, "type": category, "template": template, "templateType": params[0],
            "param": params, "missionGroup": "guide_root" if category == "GUIDE" else group,
            "periodicalPoint": 0, "countEndTs": -1, "preMissionIds": prior,
            "unlockCondition": "StageCondition" if gate else None, "unlockParam": ["2", gate] if gate else None,
            "rewards": [{"id": "4001", "type": "GOLD", "count": 3}]}
        if category == "GUIDE":
            table["missionGroups"]["guide_root"]["missionIds"].append(ident)
        else:
            table["missionGroups"][group] = {"id": group, "type": category, "missionIds": [ident],
                "preMissionGroup": None, "rewards": None, "period": None, "startTs": -1, "endTs": -1}

    add("s_rarity", "HasChar", ["0", "1", "0", "2", "3", "ALL"], gate="test_1")
    add("s_profession", "HasChar", ["1", "1", "0", "2", "-1", "MEDIC"])
    add("s_evolve", "EvolveChar", ["1", "1", "1"], prior=["s_rarity"])
    add("s_potential", "BoostPotential", ["1", "1", "2"])
    add("s_mastery", "UpgradeSpecialization", ["1", "2"])
    add("s_skill", "UpgradeSkill", ["1", "2"])
    add("s_level", "UpgradePlayer", ["0", "2"])
    add("s_trust", "CharIntimacy", ["0", "2", "25"])
    add("s_locked", "HasChar", ["1", "1", "0", "2", "-1", "MEDIC"], gate="test_2")
    for ident, template, params in (("g_support", "SetAssistCharList", ["1", "2"]),
        ("g_trust", "CharIntimacy", ["0", "1", "50"]), ("g_mastery", "UpgradeSpecialization", ["1", "2"]),
        ("g_mastery_count", "UpgradeSpecialization", ["0", "1"])):
        add(ident, template, params, category="GUIDE")
    tables["character_table"]["char_three"] = copy.deepcopy(tables["character_table"]["char_synthetic"])
    tables["character_table"]["char_three"].update(name="Authored three star", rarity="TIER_3")
    tables["charword_table"]["voiceLangDict"]["char_three"] = copy.deepcopy(tables["charword_table"]["voiceLangDict"]["char_synthetic"])
    tables["charword_table"]["charDefaultTypeDict"]["char_three"] = "JP"
    for char in tables["character_table"].values():
        char["skills"][0]["levelUpCostCond"] = [{"unlockCond": {"phase": "PHASE_1", "level": 1},
            "lvlUpCost": [{"id": "book", "count": 1}], "lvlUpTime": 5} for _ in range(3)]
    tables["favor_table"] = {"maxFavor": 100, "favorFrames": [
        {"level": point, "data": {"favorPoint": point, "percent": percent, "battlePhase": phase}}
        for point, percent, phase in ((0, 0, 0), (10, 25, 5), (30, 50, 25), (100, 200, 100))]}
    tables["gamedata_const"].update(friendAssistRarityLimit=[4, -1, -1], maxSquadAssistDisplayNum=9,
                                   charAssistRefreshTime=[{"Hour": 4, "Minute": 0}])
