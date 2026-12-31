"""LOCAL activity projection from matched sources and owned result history.

This is not a normal-mode unlock/reward implementation. Internal QA clears and
unproven native results cannot become client completion or strategy ownership.
"""

import json
import sqlite3
from contextlib import closing

from terralocal.server.domain import autochess_training as training
from terralocal.server.domain.autochess_native_context import POLICY as NATIVE_POLICY
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_state import PermanentInitialState, SeasonInitialState

POLICY = "cn-autochess-initial-local-profile-v1"


def catalog(data):
    return getattr(data, "autochess_catalog", None)


def check_flags(flags):
    if type(flags) is not dict:
        raise DomainError("AUTOCHESS_LEGACY_STATE", "卫戍旧状态来源不明确，不能补成空进度", 503)
    activity = flags.get("activity")
    candidates = [flags.get("autochessPerm"), flags.get("AUTOCHESS_SEASON")]
    if type(activity) is dict:
        candidates.append(activity.get("AUTOCHESS_SEASON"))
    if any(value is not None and not same_json_value(value, {}) for value in candidates):
        raise DomainError("AUTOCHESS_LEGACY_STATE", "旧卫戍进度需要独立来源准入，不能覆盖为初始状态", 503)


def check_results(starts, ends):
    by_id = {row.id: row for row in starts}
    if any(
        by_id[end.session_id].policy == NATIVE_POLICY
        and end.native_result is None
        and end.outcome != "ABANDONED"
        for end in ends
    ):
        raise DomainError(
            "AUTOCHESS_NATIVE_RESULT_UNVERIFIED",
            "已存原版训练正常结果没有匹配映射，不能投影为通关或补零",
            503,
        )


def _initial(season, at, clears=0, chess_squad=None):
    # Only the single, complete training prerequisite is consumed here.
    # Hard/abyss count and cross-mode prerequisites remain unsupported.
    modes = {
        key: {
            "unlock": mode.start <= at < season.end and (
                key == season.training.mode_id
                or clears > 0
                and mode.kind in {"SINGLE", "MULTI"}
                and mode.difficulty == "FUNNY"
                and mode.prerequisite_keys == (season.training.mode_id,)
                and mode.unlock_text == "通关【入门协议】后解锁"
            ),
            "completeCnt": clears if key == season.training.mode_id else 0,
        }
        for key, mode in season.modes.items()
    }
    return SeasonInitialState.model_validate(
        {
            "mode": modes,
            "dailyMission": {"process": 0, "state": 0},
            "band": {},
            "protectTs": 0,
            "trophyNum": 0,
            "milestone": {"point": 0, "got": []},
            "match": None,
            "scene": {"lastMate": []},
            "globalBan": False,
            "chessSquad": chess_squad or {},
        }
    ).model_dump()


def snapshot(ctx):
    source = catalog(ctx.data)
    if source is None:
        return None
    if type(ctx.now) is not int or not 0 <= ctx.now <= MAX_TIMESTAMP:
        raise DomainError("AUTOCHESS_STATE_TIME", "卫戍初始状态需要有效的整数服务器时刻", 503)
    check_flags(ctx.profile.flags)
    if any(row.event_id in source.seasons for row in ctx.rows(m.EventProgress)):
        raise DomainError("AUTOCHESS_LEGACY_STATE", "旧通用活动表含卫戍记录，不能隐式采用或覆盖", 503)
    starts, ends = training.history(ctx)
    check_results(starts, ends)
    by_id = {row.id: row for row in starts}
    clears = {key: 0 for key in source.seasons}
    permanent = {}
    for end in ends:
        if end.native_result is not None and end.outcome == "CLEAR":
            row = by_id[end.session_id]
            clears[row.activity_id] += 1
            # The observed reader tests >0. One is our explicit completion
            # marker, not a claim about the official writer's exact value.
            permanent[row.mode_id] = 1
    from terralocal.server.domain.autochess_pool import snapshot as pool_snapshot

    pools = pool_snapshot(ctx)
    return {
        "seasons": {key: _initial(season, ctx.now, clears[key], pools.get(key)) for key, season in source.seasons.items()},
        "permanent": PermanentInitialState(band={}, trainingModeFin=permanent).model_dump(),
    }


def delta(ctx, activity_id):
    source = catalog(ctx.data)
    if source is None:
        raise DomainError("AUTOCHESS_SOURCE_REQUIRED", "卫戍同步需要匹配赛季来源", 503)
    source.season(activity_id)
    state = snapshot(ctx)
    return {
        "modified": {
            "activity": {"AUTOCHESS_SEASON": {activity_id: state["seasons"][activity_id]}},
            "autochessPerm": state["permanent"],
        },
        "deleted": {},
    }


def preflight(data, path):
    """After core training admission, refuse silently discarded old progress."""
    source = catalog(data)
    if source is None or not path.exists():
        return
    training.preflight(data, path)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "player_profiles" in tables:
                for (raw,) in db.execute("SELECT flags FROM player_profiles"):
                    check_flags(json.loads(raw))
            if "event_progress" in tables:
                placeholders = ",".join("?" for _key in source.seasons)
                if db.execute(
                    "SELECT 1 FROM event_progress WHERE event_id IN (" + placeholders + ") LIMIT 1",
                    tuple(source.seasons),
                ).fetchone():
                    raise ValueError("旧通用表包含未绑定的卫戍状态")
            if {"autochess_training_sessions", "autochess_training_finishes"} <= tables:
                columns = {row[1] for row in db.execute('PRAGMA table_info(autochess_training_finishes)')}
                unbound = (
                    "(f.native_result IS NULL OR f.native_result='null')"
                    if "native_result" in columns else "1"
                )
                if db.execute(
                    "SELECT 1 FROM autochess_training_sessions s JOIN autochess_training_finishes f "
                    "ON f.session_id=s.id WHERE s.policy=? AND f.outcome!=? AND " + unbound + " LIMIT 1",
                    (NATIVE_POLICY, "ABANDONED"),
                ).fetchone():
                    raise ValueError("未核原版正常结果不能投影或补零")
    except (DomainError, ValueError, TypeError, sqlite3.DatabaseError) as error:
        raise ValueError("卫戍初始投影缺少旧进度或正常结果的明确来源") from error
