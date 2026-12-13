"""One-time native login claims, independent of gacha balances or old QA grants."""

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.activity_login import POLICY
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

CLAIM_KEY = "login"
TABLES = {"activity_reward_claims", "activity_reward_avatars"}


def rules(data):
    return data.login_activities if data is not None else {}


def invalid():
    raise DomainError("ACTIVITY_LOGIN_STATE", "登录活动的奖励来源、领取记录或头像不一致，请保留存档", 503)


def owned_avatars(ctx):
    old = {r.avatar_id for r in ctx.rows(m.MainlineRecordAvatar)}
    return old | {r.avatar_id for r in ctx.rows(m.ActivityRewardAvatar)}


def validate(ctx):
    catalog = rules(ctx.data)
    claims = {}
    credited = {}
    owned = owned_avatars(ctx)
    for row in ctx.rows(m.ActivityRewardClaim):
        definition = catalog.get(row.activity_id)
        if (definition is None or row.activity_type != "LOGIN_ONLY" or row.claim_key != CLAIM_KEY
                or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or row.rules_hash != definition["hash"] or not same_json_value(row.definition, definition["binding"])
                or type(row.claimed_at) is not int or not definition["start"] <= row.claimed_at < definition["end"]
                or not same_json_value(row.rewards, definition["rewards"])):
            invalid()
        claims[row.activity_id] = row
        for item in row.rewards:
            if item["type"] == "PLAYER_AVATAR":
                if item["id"] not in owned or row.claimed_at < definition["avatar_starts"][item["id"]]:
                    invalid()
            elif item["id"] in ctx.data.timed_gacha_vouchers:
                credited[item["id"]] = credited.get(item["id"], 0) + item["count"]
    for item, count in credited.items():
        source = ctx.session.get(m.TimedGachaVoucher, (ctx.account_id, item))
        if source is None or type(source.credited) is not int or source.credited < count:
            invalid()
    for row in ctx.rows(m.ActivityRewardAvatar):
        claim = claims.get(row.source_activity_id)
        if (claim is None or row.source_claim_key != CLAIM_KEY or row.obtained_at != claim.claimed_at
                or {"id": row.avatar_id, "type": "PLAYER_AVATAR", "count": 1} not in claim.rewards):
            invalid()
    return claims


def snapshot(ctx, *, at=None):
    claims = validate(ctx)
    at = ctx.now if at is None else at
    # The frozen consumer tests reward > 0. One is this server's explicit
    # availability marker, not a recovered official counter implementation.
    return {key: {"reward": int(key not in claims)} for key, row in rules(ctx.data).items()
            if row["start"] <= at < row["end"]}


def avatar_snapshot(ctx):
    from terralocal.server.domain.mainline_records import avatar_snapshot as mainline_avatars

    result = mainline_avatars(ctx)
    for row in ctx.rows(m.ActivityRewardAvatar):
        result["avatar_icon"].setdefault(row.avatar_id, {"ts": row.obtained_at, "src": ""})
    return result


def claim(ctx, activity_id):
    catalog = rules(ctx.data)
    definition = catalog.get(activity_id)
    if definition is None:
        table = ctx.data.table("activity_table") if "activity_table" in ctx.data.manifest["tables"] else {}
        if activity_id in table.get("basicInfo", {}):
            raise NotImplementedFeature("此活动不是已匹配的一次性登录领奖")
        raise DomainError("UNKNOWN_LOGIN_ACTIVITY", "登录活动不在当前数据中", 404)
    if not definition["start"] <= ctx.now < definition["end"]:
        raise DomainError("LOGIN_ACTIVITY_CLOSED", "登录奖励活动尚未开始或已经结束", 409)
    if activity_id in validate(ctx):
        raise DomainError("LOGIN_ACTIVITY_ALREADY_CLAIMED", "本账号已领取这项登录奖励", 409)
    if any(ctx.now < start for start in definition["avatar_starts"].values()):
        raise DomainError("LOGIN_AVATAR_NOT_OPEN", "登录奖励头像尚未开放", 409)
    row = m.ActivityRewardClaim(account_id=ctx.account_id, activity_id=activity_id, claim_key=CLAIM_KEY,
        activity_type="LOGIN_ONLY", gamedata_hash=ctx.data.manifest["hash"], policy=POLICY,
        rules_hash=definition["hash"], definition=definition["binding"], rewards=definition["rewards"], claimed_at=ctx.now)
    ctx.session.add(row)
    ctx.session.flush()
    owned = owned_avatars(ctx)
    for item in definition["rewards"]:
        if item["type"] == "PLAYER_AVATAR":
            if item["id"] not in owned:
                ctx.session.add(m.ActivityRewardAvatar(account_id=ctx.account_id, avatar_id=item["id"],
                    source_activity_id=activity_id, source_claim_key=CLAIM_KEY, obtained_at=ctx.now))
                owned.add(item["id"])
        else:
            ctx.change_item(item["id"], item["count"])
    ctx.emit("ActivityLoginRewardClaimed", activity_id=activity_id, policy=POLICY)
    return {"reward": definition["rewards"]}


def preflight(data, path):
    catalog = rules(data)  # Validate complete definitions even before a new database is opened.
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import ACTIVITY_REWARD_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        saved = any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in TABLES & tables)
        if TABLES - tables:
            if saved or version and revision_at_least(version[0], ACTIVITY_REWARD_REVISION):
                raise ValueError("登录活动奖励存档缺少来源表，不能补空")
            return
        if not catalog and saved:
            raise ValueError("登录活动奖励存档缺少匹配的数据")
        if not saved:
            return
        for name in TABLES:
            if db.execute(f"PRAGMA foreign_key_check({name})").fetchone():
                raise ValueError("登录活动奖励来源引用不完整")
    from terralocal.server.domain.context import Context

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for account_id in session.scalars(select(m.Account.id)):
                validate(Context(session, data, account_id))
    except (DomainError, ValueError, KeyError, TypeError) as error:
        raise ValueError("登录活动奖励存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
