"""Explicit pry participation, frozen lower-stage rules, and retry-safe progress."""

import re

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata import difficulty_groups
from terralocal.server.gamedata.drops import Reward, require_stage_binding
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "cn-v077-explicit-pry-v1"
_FIELDS = {"policy", "gamedata_hash", "stage_id", "normal_id", "pry", "states", "lower", "hash"}
_LOWER_FIELDS = {"stage_id", "definition", "definition_sha256", "stage_source", "rule_hash",
                 "previous_stars", "previous_clears", "previous_first_claimed"}


def _progress(ctx, stage_id):
    return ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))


def reward_rule(data, definition, rules):
    stage_id = definition["stageId"]
    rule = rules.get(stage_id)
    if rule is None:
        raise DomainError("DROP_RULE_MISSING", f"兼容环境{stage_id}缺少明确数量的奖励规则，未创建战斗", 503)
    if rule.get("kind") != "versioned-drops-v2":
        raise DomainError("DIFFICULTY_RULE_UNBOUND", "兼容环境需要完整关卡来源绑定的奖励规则", 503)
    require_stage_binding(rule, data, definition, "stage_table")
    if definition["diffGroup"] == "EASY":
        # Display entries have item identities but no quantities in this
        # frozen import. Require explicit catalog quantities, never invent 1.
        displayed = {(item["id"], item["type"]) for item in
                     definition["stageDropInfo"].get("displayDetailRewards") or []
                     if item["dropType"] == "COMPLETE"}
        rewards = rule.get("first_complete_rewards")
        if type(rewards) is not list:
            raise DomainError("LOWER_REWARD_POLICY_MISSING", "剧情体验首次奖励数量未准备", 503)
        try:
            declared = [Reward.model_validate(item) for item in rewards]
        except ValueError as error:
            raise DomainError("LOWER_REWARD_POLICY_MISSING", "剧情体验首次奖励数量无效", 503) from error
        if ({(item.id, item.type) for item in declared} != displayed
                or len(declared) != len(displayed)):
            raise DomainError("LOWER_REWARD_POLICY_MISSING", "剧情体验首次奖励未完整绑定显示物品及明确数量", 503)
    return rule


def prepare(ctx, definition, pry, rules, *, practice=False, retro=False):
    if pry == 0:
        return None  # A non-compatible request is not silently upgraded.
    group = difficulty_groups.resolve(ctx.data, definition)
    if group is None or retro:
        raise DomainError("BATTLE_MODE_UNSUPPORTED", "此版本或关卡尚未验证环境兼容作战", 501)
    if type(pry) is not int or not 1 <= pry <= 7:
        raise DomainError("INVALID_DIFFICULTY_MASK", "环境兼容标记无效")
    if practice:
        raise DomainError("PRY_PRACTICE_UNSUPPORTED", "演习的环境兼容组合尚未验证", 501)
    states = {row.data["stageId"]: current.stars if (current := _progress(ctx, row.data["stageId"])) else 0
              for row in group[1]}
    if pry != difficulty_groups.request_mask(group, definition["stageId"], states):
        raise DomainError("DIFFICULTY_MASK_CONFLICT", "环境兼容标记与实际难度及通关状态不匹配", 409)
    lower = []
    for selected in difficulty_groups.participating(group, definition["stageId"], states):
        stage = selected.data
        if stage.get("etItemId") and stage.get("etCost", 0) != 0:
            raise DomainError("STAGE_RESOURCE_UNSUPPORTED", "兼容环境额外资源尚未实现", 501)
        rule = reward_rule(ctx.data, stage, rules)
        progress = _progress(ctx, stage["stageId"])
        lower.append({"stage_id": stage["stageId"], "definition": stage, "definition_sha256": selected.sha256,
                      "stage_source": "stage_table", "rule_hash": fingerprint(rule),
                      "previous_stars": progress.stars if progress else 0,
                      "previous_clears": progress.clear_count if progress else 0,
                      "previous_first_claimed": progress.first_clear_claimed if progress else False})
    value = {"policy": POLICY, "gamedata_hash": ctx.data.manifest["hash"], "stage_id": definition["stageId"],
             "normal_id": group[0], "pry": pry, "states": states, "lower": lower}
    value["hash"] = fingerprint(value)
    try:
        validate(ctx.data, definition, value)
    except (ValueError, TypeError, KeyError) as error:
        raise DomainError("BATTLE_PROGRESS_INCOMPATIBLE", "兼容环境的已有进度无法验证，未创建战斗", 503) from error
    return value


def validate(data, definition, value):
    """Verify persisted participation without reading today's clock or save stars."""
    group = difficulty_groups.resolve(data, definition)
    if (group is None or type(value) is not dict or set(value) != _FIELDS
            or value["policy"] != POLICY or value["gamedata_hash"] != data.manifest["hash"]
            or value["stage_id"] != definition["stageId"] or value["normal_id"] != group[0]
            or value["hash"] != fingerprint({k: v for k, v in value.items() if k != "hash"})):
        raise ValueError("环境兼容的冻结身份或版本不匹配")
    states = value["states"]
    if (type(states) is not dict or set(states) != {row.data["stageId"] for row in group[1]}
            or any(type(stars) is not int or stars not in (0, 1, 2, 3) for stars in states.values())
            or type(value["pry"]) is not int or not 1 <= value["pry"] <= 7
            or value["pry"] != difficulty_groups.request_mask(group, definition["stageId"], states)):
        raise ValueError("环境兼容冻结进度或难度标记不匹配")
    expected = difficulty_groups.participating(group, definition["stageId"], states)
    if type(value["lower"]) is not list or len(value["lower"]) != len(expected):
        raise ValueError("环境兼容参与关卡列表不完整")
    for row, selected in zip(value["lower"], expected, strict=True):
        if (type(row) is not dict or set(row) != _LOWER_FIELDS or row["stage_id"] != selected.data["stageId"]
                or row["definition"] != selected.data or row["definition_sha256"] != selected.sha256
                or row["stage_source"] != "stage_table" or type(row["rule_hash"]) is not str
                or not re.fullmatch(r"[0-9a-f]{64}", row["rule_hash"])
                or type(row["previous_stars"]) is not int or row["previous_stars"] != states[row["stage_id"]]
                or type(row["previous_clears"]) is not int or row["previous_clears"] < 0
                or type(row["previous_first_claimed"]) is not bool or row["previous_first_claimed"]
                or selected.data.get("etItemId") and selected.data.get("etCost", 0) != 0):
            raise ValueError("环境兼容冻结定义、奖励或已有领取状态不匹配")
    return sum(row["definition"]["apCost"] for row in value["lower"])


def settlement_rows(ctx, value, rules):
    """Validate every lower policy and state before granting any stage reward."""
    selected = _progress(ctx, value["stage_id"])
    if selected is None or selected.stars != value["states"][value["stage_id"]]:
        raise DomainError("BATTLE_PROGRESS_CHANGED", "战斗期间当前环境的进度发生变化，未重复发奖", 409)
    result = []
    for row in value["lower"]:
        rule = reward_rule(ctx.data, row["definition"], rules)
        if fingerprint(rule) != row["rule_hash"]:
            raise DomainError("BATTLE_DROP_RULE_CHANGED", "战斗期间兼容环境的奖励规则发生变化", 503)
        progress = _progress(ctx, row["stage_id"])
        current = (progress.stars, progress.clear_count, progress.first_clear_claimed) if progress else (0, 0, False)
        if current != (row["previous_stars"], row["previous_clears"], row["previous_first_claimed"]):
            raise DomainError("BATTLE_PROGRESS_CHANGED", "战斗期间兼容环境的进度发生变化，未重复发奖", 409)
        result.append((row, rule, progress))
    return result
