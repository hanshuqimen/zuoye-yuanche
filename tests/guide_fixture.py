"""Authored permanent task chains; no official table content or natural-play claims."""
import copy


def add_guide_tables(tables):
    definitions, groups = {}, {}

    def add(ident, category, template, params, group, *, prior=None, gate=None):
        definitions[ident] = {"id": ident, "type": category, "template": template, "templateType": params[0],
            "param": params, "missionGroup": group, "periodicalPoint": 0, "preMissionIds": prior,
            "unlockCondition": "StageCondition" if gate else None, "unlockParam": ["2", gate] if gate else None,
            "countEndTs": -1, "rewards": [{"id": "4001", "type": "GOLD", "count": 3}]}

    def group(ident, category, members, *, prior=None, rewards=None):
        groups[ident] = {"id": ident, "type": category, "missionIds": members, "preMissionGroup": prior,
                        "rewards": rewards, "period": None, "startTs": -1, "endTs": -1}

    root = {"g_upgrade": ("UpgradeChar", ["0", "1"]), "g_skill": ("UpgradeSkill", ["0", "1"]),
            "g_player": ("UpgradePlayer", ["0", "2"]), "g_name": ("ChangeSquadName", ["0", "1"]),
            "g_formation": ("SquadFormation", ["0", "PIONEER#MEDIC", "1"]),
            "g_recruit": ("NormalGacha", ["0", "-1", "1"])}
    for key, (template, params) in root.items():
        add(key, "GUIDE", template, params, "guide_root")
    group("guide_root", "GUIDE", list(root), rewards=[{"id": "char_guide", "type": "CHAR", "count": 1}])
    add("g_next_clear", "GUIDE", "CompleteStage", ["0", "test_1", "1"], "guide_next", gate="test_2")
    add("g_next_rank", "GUIDE", "UpgradeSkill", ["1", "2"], "guide_next", gate="test_2")
    group("guide_next", "GUIDE", ["g_next_clear", "g_next_rank"], prior="guide_root",
          rewards=[{"id": "book", "type": "MATERIAL", "count": 2}])
    for ident, stage, previous in (("main_first", "test_1", None), ("main_next", "test_2", "main_first")):
        add(ident, "MAIN", "CompleteMainStage", ["1", stage, "1"], ident)
        group(ident, "MAIN", [ident], prior=previous)
    add("sub_after_main", "SUB", "UpgradeChar", ["1", "1", "0", "2"], "sub_group", prior=["main_first"])
    group("sub_group", "SUB", ["sub_after_main"])
    add("retro_saved", "RETRO", "CompleteAnyStage", ["0", "test_2", "2"], "retro_group")
    group("retro_group", "RETRO", ["retro_saved"])
    for stage in tables["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", zoneId="chapter_1")
    tables["zone_table"] = {"zones": {}, "mainlineAdditionInfo": {
        "chapter_1": {"endStageId": "test_2", "preposedZoneId": None, "zoneOpenTime": -1}}}
    tables["mission_table"] = {"missions": definitions, "missionGroups": groups,
        "guideMissionGroupInfo": {ident: {"groupId": ident, "sortId": i}
                                  for i, ident in enumerate(("guide_root", "guide_next"), 1)}}
    tables["character_table"]["char_synthetic"]["profession"] = "PIONEER"
    for ident, profession in (("char_guide", "PIONEER"), ("char_medic", "MEDIC")):
        tables["character_table"][ident] = copy.deepcopy(tables["character_table"]["char_synthetic"])
        tables["character_table"][ident].update(name=ident, profession=profession, rarity="TIER_5")
        tables["charword_table"]["voiceLangDict"][ident] = copy.deepcopy(tables["charword_table"]["voiceLangDict"]["char_synthetic"])
        tables["charword_table"]["charDefaultTypeDict"][ident] = "JP"
    tables["item_table"]["items"]["char_guide"] = {"itemId": "char_guide", "itemType": "CHAR", "name": "Authored reward"}
