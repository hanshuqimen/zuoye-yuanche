"""Owned season and LOCAL training references; no official tables or assets."""

import copy
from types import SimpleNamespace

from terralocal.server.gamedata.autochess import TRAINING_EFFECTS, AutoChessCatalog


def tables():
    basic, seasons, versions = {}, {}, {}
    for index, start in ((1, 100), (2, 300)):
        ident = "season_" + str(index)
        basic[ident] = {
            "id": ident,
            "type": "AUTOCHESS_SEASON",
            "startTime": start,
            "endTime": start + 100,
            "rewardEndTime": start + 120,
        }
        modes = {}
        for key, kind, difficulty, prerequisite in (
            ("training", "LOCAL", "TRAINING", None),
            ("solo", "SINGLE", "FUNNY", "training"),
            ("multi", "MULTI", "FUNNY", "training"),
            ("advanced", "SINGLE", "HARD", "solo;multi"),
        ):
            modes[key] = {
                "modeId": key,
                "modeType": kind,
                "modeDifficulty": difficulty,
                "startTime": start,
                "preposedMode": prerequisite,
                "unlockText": None
                if prerequisite is None
                else "Authored prerequisite display, not a threshold rule",
                "effectDescList": list(TRAINING_EFFECTS) if kind == "LOCAL" else [],
            }
        seasons[ident] = {
            "modeDataDict": modes,
            "constData": {
                "trainingModeId": "training",
                "trStageId": "terrain",
                "trstageBandId": "band",
                "trstageBossId": "boss",
                "maxDeckChessCnt": 10,
                "maxBattleChessCnt": 8,
            },
            "stageDatasDict": {
                "terrain": {"stageId": "terrain", "mode": ["training", "solo", "multi"], "weight": 50}
            },
            "bandDataListDict": {
                "band": {
                    "bandId": "band",
                    "modeTypeList": ["LOCAL", "SINGLE", "MULTI"],
                    "effectId": "effect",
                    "totalHp": 45,
                }
            },
            "bossInfoDict": {"boss": {"bossId": "boss"}},
            "effectInfoDataDict": {"effect": {}},
            "battleDataDict": {
                "training": {
                    "1": [{"levelId": "Activities/AUTHORED/level_a", "bossId": None, "isSpPrepare": False}],
                    "2": [{"levelId": "Activities/AUTHORED/level_b", "bossId": None, "isSpPrepare": False}],
                    "3": [{"levelId": "Activities/AUTHORED/level_b", "bossId": None, "isSpPrepare": True}],
                    "4": [{"levelId": "Activities/AUTHORED/level_c", "bossId": "boss", "isSpPrepare": False}],
                }
            },
            "trainingNpcList": [
                {
                    "npcId": "npc",
                    "bandId": "band",
                    "charId": "char_npc",
                    "medalCount": 120,
                    "nameCardSkinId": "authored_card",
                }
            ],
        }
        for part, offset in ((1, 0), (2, 50)):
            versions[f"lookup_{index}_{part}"] = {
                "activityId": ident,
                "startTime": start + offset,
                "versionId": None,
            }
    basic["old_variant"] = {"id": "old_variant", "type": "AUTOCHESS_VERIFY1"}
    activity = {
        "basicInfo": basic,
        "activity": {"AUTOCHESS_SEASON": seasons},
        "autoChessData": {"versionInfoDict": versions},
    }
    return {"activity_table": activity, "character_table": {"char_npc": {"isNotObtainable": True}}}


def data(values=None):
    values = copy.deepcopy(tables() if values is None else values)
    return SimpleNamespace(
        manifest={"hash": "authored-autochess-source", "tables": values},
        table=values.__getitem__,
        characters=values["character_table"],
    )


def catalog(values=None):
    values = tables() if values is None else values
    return AutoChessCatalog(
        values["activity_table"], values["character_table"], data_hash="authored-autochess-source"
    )
