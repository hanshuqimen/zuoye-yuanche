"""Versioned LOCAL result facts, independent of rank and of the common codec.

The default training business path carries !gameWin as isGiveUp. A true flag
establishes no victory, without distinguishing natural failure from quitting.
Native UI/hotfix consumption is an independent acceptance gate.
"""

from terralocal.server.domain.autochess_native_context import PROFILE

SCHEMA = "cn-2.7.71-autochess-local-result-v1"
EVENT_SCHEMA = "autochess-local-training-finish-v2"


def validate(value, row):
    if (
        type(value) is not dict
        or set(value) != {"schema", "profile", "battle_id", "stage_id", "give_up", "complete_state", "cause"}
        or value["schema"] != SCHEMA
        or value["profile"] != PROFILE
        or value["battle_id"] != row.id
        or value["stage_id"] != row.stage_id
        or type(value["give_up"]) is not bool
        or type(value["complete_state"]) is not int
        or value["complete_state"] not in {1, 2, 3}
        or value["cause"] is not None
        or row.native_context is None
    ):
        raise ValueError("卫戍训练完成事实或未知原因不匹配")
    return "FAILED" if value["give_up"] else "CLEAR"


def capture(facts, row):
    result = {
        "schema": SCHEMA,
        "profile": PROFILE,
        "battle_id": facts.battleId,
        "stage_id": facts.stageId,
        "give_up": facts.giveUp,
        "complete_state": facts.completeState,
        "cause": None,
    }
    validate(result, row)
    return result
