"""A pinned player-squad encounter with an explicit first-OP-only reward table."""

from terralocal.server.gamedata.battle_rules import available
from terralocal.server.gamedata.repository import fingerprint

_FLAGS = ("canPractice", "canBattleReplay", "canMultipleBattle", "isPredefined", "isHardPredefined",
          "isSkillSelectablePredefined", "isStagePatch", "isStoryOnly")
_ZERO = ("apCost", "apFailReturn", "apProtectTimes", "expGain", "goldGain", "loseExpGain", "loseGoldGain",
         "passFavor", "completeFavor")
_DROP_INFO = {"completeRewards": None, "firstCompleteRewards": None, "firstPassRewards": None, "passRewards": None,
              "displayRewards": [{"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE"}],
              "displayDetailRewards": [{"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE", "occPercent": "ALWAYS"}]}


def rule(data, stage):
    if (not available(data) or stage.get("stageType") != "MAIN" or stage.get("difficulty") != "NORMAL"
            or stage.get("diffGroup") != "ALL" or stage.get("appearanceStyle") != "MAIN_NORMAL"
            or not isinstance(stage.get("stageId"), str) or stage.get("mainStageId") != stage["stageId"]
            or any(stage.get(key) is not False for key in _FLAGS)
            or any(type(stage.get(key)) is not int or stage[key] != 0 for key in _ZERO)
            or type(stage.get("diamondOnceDrop")) is not int or stage["diamondOnceDrop"] != 1
            or not isinstance(stage.get("levelId"), str) or not stage["levelId"]
            or stage.get("etItemId") not in (None, "") or stage.get("stageDropInfo") != _DROP_INFO):
        return None
    return {"kind": "table-zero-cost-v1", "gamedata_hash": data.manifest["hash"],
            "stage_source": "stage_table", "stage_hash": fingerprint(stage), "level_id": stage["levelId"],
            "rewards": [], "first_pass_rewards": [], "first_complete_rewards": [],
            "basis": "Pinned zero-cost/zero-gain definition declares only first-complete OP; diamondOnceDrop grants it"}
