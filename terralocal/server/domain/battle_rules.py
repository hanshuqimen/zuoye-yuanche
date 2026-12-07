"""Freeze modern ordinary-battle fees and verify them before settlement."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.battle_rules import POLICY, available
from terralocal.server.gamedata.repository import fingerprint

KEY = "gameplay_rules"
CODEC = "cn-android-2.7.71-battle-v2"
ENV_CODEC = "cn-android-2.7.71-battle-v3"
ENV_POLICY = POLICY + "+explicit-pry-v1"
_FIELDS = {"policy", "gamedata_hash", "battle_id", "account_id", "stage_id", "stage_source", "retro_id",
           "definition", "definition_sha256", "practice", "reserved_ap", "failed_ap_return", "hash"}


def bind(ctx, source, *, environment=None):
    if not available(ctx.data):
        return
    selected = ctx.data.select_stage(source.stage_id, ctx.now)
    if selected is None:
        raise DomainError("STAGE_NOT_OPEN", "关卡当前不在开放时间内", 409)
    definition = selected.data
    if definition.get("etItemId") and definition.get("etCost", 0) != 0:
        raise DomainError("STAGE_RESOURCE_UNSUPPORTED", "此关卡的额外资源结算尚未实现", 501)
    value = {"policy": POLICY, "gamedata_hash": ctx.data.manifest["hash"],
             "battle_id": source.id, "account_id": source.account_id, "stage_id": source.stage_id,
             "stage_source": selected.source, "retro_id": selected.retro_id,
             "definition": definition, "definition_sha256": selected.sha256,
             "practice": source.practice, "reserved_ap": source.sanity_cost,
             "failed_ap_return": 0 if source.practice else source.sanity_cost}
    if environment is not None:
        value["policy"] = ENV_POLICY
        value["environment"] = environment
    value["hash"] = fingerprint(value)
    source.native_context = {**(source.native_context or {}), KEY: value}


def validate(data, source):
    context = source.native_context
    value = context.get(KEY) if isinstance(context, dict) else None
    if not (isinstance(context, dict) and (KEY in context or context.get("codec_version") in {CODEC, ENV_CODEC})):
        return None  # Preserve already-started legacy sessions and receipts.
    fields = _FIELDS | {"environment"} if isinstance(value, dict) and "environment" in value else _FIELDS
    if (not available(data) or type(value) is not dict or set(value) != fields
            or context.get("codec_version") not in (None, CODEC, ENV_CODEC)
            or context.get("codec_version") == ENV_CODEC and "environment" not in value
            or context.get("codec_version") == CODEC and "environment" in value
            or value["policy"] != (ENV_POLICY if "environment" in value else POLICY)
            or value["gamedata_hash"] != data.manifest["hash"]
            or value["battle_id"] != source.id or value["account_id"] != source.account_id
            or value["stage_id"] != source.stage_id or type(value["practice"]) is not bool
            or value["practice"] != source.practice
            or value["hash"] != fingerprint({k: v for k, v in value.items() if k != "hash"})):
        raise ValueError("战斗费用缺少匹配的冻结版本、身份或完整记录")
    if value["stage_source"] == "stage_table":
        selected = data.stage_catalog.stages.get(source.stage_id)
    elif value["stage_source"] == "retro_table" and "retro_table" in data.manifest["tables"]:
        selected = data.retro.stages.get(source.stage_id)
    else:
        selected = None
    if (selected is None or selected.retro_id != value["retro_id"]
            or selected.sha256 != value["definition_sha256"] or selected.data != value["definition"]):
        raise ValueError("战斗冻结定义与原数据表不匹配")
    if context.get("codec_version") in {CODEC, ENV_CODEC} and (
            context.get("gamedata_hash") != value["gamedata_hash"]
            or context.get("level_id") != selected.data.get("levelId")):
        raise ValueError("原生战斗与冻结定义的版本或关卡资源不匹配")
    extra = 0
    if "environment" in value:
        from terralocal.server.domain.battle_environments import validate as validate_environment

        if source.practice:
            raise ValueError("演习不能包含未验证的环境兼容组合")
        extra = validate_environment(data, selected.data, value["environment"])
    cost = 0 if source.practice else selected.data["apCost"] + extra
    if (type(value["reserved_ap"]) is not int or type(value["failed_ap_return"]) is not int
            or source.sanity_cost != cost or value["reserved_ap"] != cost or value["failed_ap_return"] != cost):
        raise ValueError("战斗理智预扣与冻结全额退款规则不匹配")
    return value


def require(ctx, source):
    try:
        return validate(ctx.data, source)
    except (ValueError, TypeError, KeyError) as error:
        raise DomainError("BATTLE_RULES_INCOMPATIBLE", "战斗费用或定义记录无法验证，未提交结算", 503) from error


def definition(ctx, source):
    value = require(ctx, source)
    return value["definition"] if value is not None else ctx.data.stage(source.stage_id)


def preflight(data, path):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='battle_sessions'").fetchone():
            return
        if "native_context" not in {row["name"] for row in db.execute("PRAGMA table_info(battle_sessions)")}:
            return
        for row in db.execute("SELECT id,account_id,stage_id,sanity_cost,practice,native_context FROM battle_sessions"):
            context = json.loads(row["native_context"]) if row["native_context"] is not None else None
            if (not isinstance(context, dict)
                    or KEY not in context and context.get("codec_version") not in {CODEC, ENV_CODEC}):
                continue
            if row["practice"] not in (0, 1):
                raise ValueError("战斗演习标记非法")
            validate(data, SimpleNamespace(**{**dict(row), "practice": bool(row["practice"]), "native_context": context}))
