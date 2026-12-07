"""Exact zero-cost story triggers with current complete stage definitions."""

from terralocal.server.domain.errors import DomainError

POLICY = "mainline-story-stage-v1"
RETRO_POLICY = "retro-story-stage-v1"


def story_stage(data, story: dict, *, at: int) -> dict | None:
    trigger = story.get("trigger") or {}
    stage = data.stages.get(trigger.get("key"))
    if trigger.get("type") != "BEFORE_BATTLE" or trigger.get("useRegex") is not False or stage is None:
        return None
    if not stage.get("isStoryOnly"):
        archive = data.retro.stages.get(stage["stageId"]) if "retro_table" in data.manifest["tables"] else None
        if archive is None or not archive.data["isStoryOnly"]:
            return None
    selected = data.select_stage(stage["stageId"], at)
    if selected is None:
        raise DomainError("STORY_STAGE_NOT_OPEN", "此剧情关当前不在开放时间内", 409)
    stage = selected.data
    if not stage.get("isStoryOnly"):
        return None
    if (stage.get("stageType") != "MAIN" and
            (selected.source != "retro_table" or stage.get("stageType") not in {"ACTIVITY", "SPECIAL_STORY"})):
        raise DomainError("STORY_STAGE_UNSUPPORTED", "此剧情关的活动入口尚未完成适配", 501)
    ticket_id, ticket_cost = stage.get("etItemId"), stage.get("etCost", 0)
    if (ticket_id is not None and type(ticket_id) is not str
            or type(ticket_cost) is not int or not -(2**31) <= ticket_cost <= 2**31 - 1):
        raise DomainError("GAMEDATA_INVALID", "剧情关的票券字段类型非法", 503)
    # M190429 enables the ET branch only for a nonempty etItemId; M190417
    # then reads etCost. Normal MAIN rows retain an unused -1 here.
    if ticket_id:
        if ticket_cost != 0:
            raise DomainError("STORY_STAGE_UNSUPPORTED", "此剧情关需要额外票券结算", 501)
        try:
            data.item(ticket_id)
        except DomainError as error:
            raise DomainError("GAMEDATA_INVALID", "剧情关的票券物品引用非法", 503) from error
    if (stage.get("difficulty") != "NORMAL" or stage.get("diffGroup") not in {"NONE", "ALL"}
            or stage.get("isPredefined") or stage.get("isHardPredefined") or stage.get("isStagePatch")
            or stage.get("levelId") is not None
            or any(stage.get(key, 0) != 0 for key in (
                "apCost", "apFailReturn", "apProtectTimes", "goldGain", "expGain",
                "loseGoldGain", "loseExpGain", "passFavor", "completeFavor"))):
        raise DomainError("STORY_STAGE_UNSUPPORTED", "此剧情关的环境或结算规则尚未完成适配", 501)
    if stage.get("diffGroup") == "ALL":
        groups = data.table("stage_table").get("storyStageShowGroup", {}).get(stage["stageId"])
        if not isinstance(groups, dict) or not groups or any(
                key not in {"EASY", "NORMAL", "TOUGH"} or not isinstance(value, dict)
                or value.get("stageId") != stage["stageId"]
                or value.get("diffGroup") != key
                or value.get("accordingStageId") is not None and value["accordingStageId"] not in data.stages
                for key, value in groups.items()):
            raise DomainError("GAMEDATA_INVALID", "共享剧情关的环境引用无效", 503)
    drop = stage.get("stageDropInfo") or {}
    if any(drop.get(key) for key in (
            "firstPassRewards", "firstCompleteRewards", "passRewards", "completeRewards")):
        raise DomainError("STORY_STAGE_UNSUPPORTED", "此剧情关包含额外奖励规则", 501)
    for reward in drop.get("displayDetailRewards") or []:
        if (reward.get("id") != "4002" or reward.get("type") != "DIAMOND"
                or reward.get("dropType") != "COMPLETE" or reward.get("occPercent") != "ALWAYS"):
            raise DomainError("STORY_STAGE_UNSUPPORTED", "此剧情关包含额外掉落规则", 501)
    diamonds = stage.get("diamondOnceDrop", 0)
    if type(diamonds) is not int or not 0 <= diamonds <= 100_000:
        raise DomainError("GAMEDATA_INVALID", "剧情关首次源石数量无效", 503)
    if diamonds and (data.item("4002")["itemType"] != "DIAMOND"
                     or any(r.get("id") == "4002" for r in story.get("completedRewards") or [])):
        raise DomainError("GAMEDATA_INVALID", "剧情关首次源石定义冲突", 503)
    return stage
