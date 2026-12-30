"""Private local-session provenance, without client keys or private telemetry."""

import re

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import battle_binding
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = "cn-2.7.71-autochess-local-start-v1"
POLICY = "autochess-local-training-session-v2"
PROFILE = "cn-android-2.7.71"


def validate(value, activity_id, stage_id):
    if (
        type(value) is not dict
        or set(value) != {"schema", "profile", "login_time", "session_binding", "request"}
        or value["schema"] != SCHEMA
        or value["profile"] != PROFILE
        or type(value["login_time"]) is not int
        or not 0 <= value["login_time"] <= MAX_TIMESTAMP
        or type(value["session_binding"]) is not str
        or re.fullmatch("[0-9a-f]{64}", value["session_binding"]) is None
        or not same_json_value(value["request"], {"activityId": activity_id, "stageId": stage_id})
    ):
        raise ValueError("卫戍原版训练登录上下文不匹配")
    return value


def capture(ctx, activity_id, stage_id):
    origin = ctx.local_session
    latest = ctx.session.scalar(
        select(m.LocalSession.id)
        .where(m.LocalSession.account_id == ctx.account_id, m.LocalSession.kind == "game")
        .order_by(m.LocalSession.id.desc())
        .limit(1)
    )
    if origin is None or origin.kind != "game" or origin.account_id != ctx.account_id or origin.id != latest:
        raise DomainError("INVALID_SESSION", "请使用最新游戏登录开始卫戍训练", 401)
    result = {
        "schema": SCHEMA,
        "profile": PROFILE,
        "login_time": ctx.profile.flags.get("loginTime", ctx.profile.last_online_at),
        "session_binding": battle_binding(origin),
        "request": {"activityId": activity_id, "stageId": stage_id},
    }
    try:
        return validate(result, activity_id, stage_id)
    except ValueError as error:
        raise DomainError("AUTOCHESS_NATIVE_CONTEXT", "卫戍训练登录时间无效", 503) from error
