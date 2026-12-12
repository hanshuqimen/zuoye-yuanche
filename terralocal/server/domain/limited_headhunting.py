"""Per-banner LIMITED state, proven daily free sources and separate extra claim."""

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

POLICY = "local-limited-headhunting-v1"
ENTITIES = (m.LimitedHeadHunting, m.LimitedFreeDraw, m.LimitedContract)


def pools(data):
    if data is None or "gacha_table" not in data.manifest["tables"]:
        return {}
    return {key: pool for key, pool in data.headhunting.pools.items() if pool["rule_type"] == "LIMITED"}


def history(ctx, pool_id):
    return list(ctx.session.scalars(select(m.GachaHistory).where(
        m.GachaHistory.account_id == ctx.account_id, m.GachaHistory.banner_id == pool_id).order_by(m.GachaHistory.id)))


def invalid():
    raise DomainError("LIMITED_HEADHUNTING_STATE", "限定寻访来源、次数或额外领取记录不一致，请保留存档", 503)


def validate_one(ctx, pool_id, pool, row):
    from terralocal.server.domain.standard_headhunting import group_state, validate_banner

    banner = ctx.session.get(m.HeadHuntingBanner, (ctx.account_id, pool_id))
    group = ctx.session.get(m.GachaPity, (ctx.account_id, pool["group"]))
    entries = history(ctx, pool_id)
    cfg = pool["limited"]
    if (banner is None or group is None or not entries or row.policy != POLICY
            or row.gamedata_hash != ctx.data.manifest["hash"] or row.rules_hash != pool["hash"]
            or row.created_at != entries[0].drawn_at
            or any(type(r.drawn_at) is not int or not pool["start"] <= r.drawn_at <= pool["end"] for r in entries)
            or any(a.drawn_at > b.drawn_at for a, b in zip(entries, entries[1:]))):
        invalid()
    validate_banner(ctx, pool_id, pool, banner)
    group_state(ctx, pool)  # Presence checked above; this admission cannot create a new state.
    by_id = {r.id: r for r in entries}
    frees = list(ctx.session.scalars(select(m.LimitedFreeDraw).where(
        m.LimitedFreeDraw.account_id == ctx.account_id, m.LimitedFreeDraw.pool_id == pool_id)))
    contract = ctx.session.get(m.LimitedContract, (ctx.account_id, cfg["coin"]))
    if (type(row.free_draw_count) is not int or not 0 <= row.free_draw_count == len(frees) <= len(entries)
            or contract is None or type(contract.credited) is not int or contract.credited < len(entries)):
        invalid()
    for free in frees:
        source = by_id.get(free.history_id)
        if (cfg["free_quota"] != 1 or source is None or free.used_at != source.drawn_at
                or not cfg["free_start"] <= free.used_at <= cfg["free_end"]
                or free.period != ctx.clock.period("daily", at=free.used_at)):
            invalid()
    if row.extra_claimed_at is None:
        if row.extra_source_id is not None or row.extra_reward is not None:
            invalid()
    else:
        if (not cfg["extra_enabled"] or len(entries) < cfg["extra_count"]
                or row.extra_source_id != entries[cfg["extra_count"] - 1].id
                or type(row.extra_claimed_at) is not int
                or not entries[cfg["extra_count"] - 1].drawn_at <= row.extra_claimed_at <= MAX_TIMESTAMP
                or type(row.extra_reward) is not dict or set(row.extra_reward) != {"items"}):
            invalid()
        items = row.extra_reward["items"]
        if (type(items) is not list or len(items) != 1 or type(items[0]) is not dict
                or set(items[0]) != {"id", "type", "count", "charGet"}
                or items[0]["id"] != cfg["extra_char"] or items[0]["type"] != "CHAR"
                or type(items[0]["count"]) is not int or items[0]["count"] != 1
                or type(items[0]["charGet"]) is not dict or items[0]["charGet"].get("charId") != cfg["extra_char"]):
            invalid()
    return entries


def validate_all(ctx):
    catalog = pools(ctx.data)
    rows = {r.pool_id: r for r in ctx.rows(m.LimitedHeadHunting)}
    known = set(rows)
    for banner in ctx.rows(m.HeadHuntingBanner):
        if (banner.pool_id in catalog or banner.pool_id.startswith("LIMITED_")) and banner.pool_id not in known:
            invalid()
    for entry in ctx.rows(m.GachaHistory):
        if (entry.banner_id in catalog or entry.banner_id.startswith("LIMITED_")) and entry.banner_id not in known:
            invalid()
    for state in ctx.rows(m.GachaPity):
        if state.group_id.startswith("LIMITED_") and state.group_id not in {catalog[k]["group"] for k in known if k in catalog}:
            invalid()
    for free in ctx.rows(m.LimitedFreeDraw):
        if free.pool_id not in known:
            invalid()
    for key, row in rows.items():
        if key not in catalog:
            invalid()
        validate_one(ctx, key, catalog[key], row)


def begin(ctx, pool_id, pool, banner):
    row = ctx.session.get(m.LimitedHeadHunting, (ctx.account_id, pool_id))
    if row is None:
        if banner.total_pulls or history(ctx, pool_id):
            invalid()
        row = m.LimitedHeadHunting(account_id=ctx.account_id, pool_id=pool_id,
            gamedata_hash=ctx.data.manifest["hash"], rules_hash=pool["hash"], policy=POLICY, created_at=ctx.now)
        ctx.session.add(row)
        ctx.session.flush()
    else:
        entries = validate_one(ctx, pool_id, pool, row)
        if ctx.now < max(entries[-1].drawn_at, row.extra_claimed_at or 0):
            raise DomainError("LIMITED_CLOCK_REWIND", "时间早于本池最近操作，不能重新获取免费次数", 409)
    return row


def free_remaining(ctx, pool_id, pool, *, at=None):
    at = ctx.now if at is None else at
    cfg = pool["limited"]
    if not cfg["free_quota"] or not cfg["free_start"] <= at <= cfg["free_end"]:
        return 0
    entries = history(ctx, pool_id)
    row = ctx.session.get(m.LimitedHeadHunting, (ctx.account_id, pool_id))
    if (entries and entries[-1].drawn_at > at) or row and row.extra_claimed_at is not None and row.extra_claimed_at > at:
        return 0
    used = ctx.session.get(m.LimitedFreeDraw, (ctx.account_id, pool_id, ctx.clock.period("daily", at=at)))
    return int(used is None)


def pay_free(ctx, pool_id, pool, count, item_id, items):
    if count != 1 or item_id is not None or items is not None:
        raise DomainError("INVALID_GACHA_PAYMENT", "每日免费仅支持不附加券的单抽")
    if not free_remaining(ctx, pool_id, pool):
        raise DomainError("LIMITED_FREE_UNAVAILABLE", "本日没有可用的免费寻访次数", 409)


def record_draw(ctx, pool_id, pool, entry, result, *, free):
    ctx.change_item(pool["limited"]["coin"], 1)
    result["itemGet"].append({"id": pool["limited"]["coin"], "type": "LMTGS_COIN", "count": 1})
    if free:
        ctx.session.flush()
        ctx.session.get(m.LimitedHeadHunting, (ctx.account_id, pool_id)).free_draw_count += 1
        ctx.session.add(m.LimitedFreeDraw(account_id=ctx.account_id, pool_id=pool_id,
            period=ctx.clock.period("daily", at=ctx.now), history_id=entry.id, used_at=ctx.now))


def snapshot(ctx, *, at=None):
    validate_all(ctx)
    states = {r.pool_id: r for r in ctx.rows(m.LimitedHeadHunting)}
    banners = {r.pool_id: r for r in ctx.rows(m.HeadHuntingBanner)}
    return {key: {"leastFree": free_remaining(ctx, key, pool, at=at),
        "poolCnt": banners[key].total_pulls if key in banners else 0,
        "recruitedFreeChar": key in states and states[key].extra_claimed_at is not None}
        for key, pool in pools(ctx.data).items()}


def claim_extra(ctx, pool_id):
    from terralocal.server.domain.acquisitions import acquire_standard
    from terralocal.server.domain.standard_headhunting import require_pool

    pool = require_pool(ctx, pool_id)
    if pool["rule_type"] != "LIMITED" or not pool["limited"]["extra_enabled"]:
        raise DomainError("LIMITED_EXTRA_UNAVAILABLE", "本池没有额外干员领取", 409)
    row = ctx.session.get(m.LimitedHeadHunting, (ctx.account_id, pool_id))
    entries = validate_one(ctx, pool_id, pool, row) if row else []
    cfg = pool["limited"]
    if len(entries) < cfg["extra_count"]:
        raise DomainError("LIMITED_EXTRA_NOT_READY", "本池寻访次数尚未达到额外领取条件", 409)
    if row.extra_claimed_at is not None:
        raise DomainError("LIMITED_EXTRA_ALREADY_CLAIMED", "本池额外干员已领取", 409)
    if ctx.now < entries[-1].drawn_at:
        raise DomainError("LIMITED_CLOCK_REWIND", "时间早于本池最近操作", 409)
    result = {"items": [{"id": cfg["extra_char"], "type": "CHAR", "count": 1,
                         "charGet": acquire_standard(ctx, cfg["extra_char"])}]}
    row.extra_claimed_at, row.extra_source_id, row.extra_reward = ctx.now, entries[cfg["extra_count"] - 1].id, result
    ctx.emit("LimitedExtraClaimed", pool_id=pool_id, char_id=cfg["extra_char"], policy=POLICY)
    return result


def preflight(data, path):
    """Read-only admission before migrations; never invent missing limited history."""
    if not path.exists():
        return
    from terralocal.server.domain.context import Context
    from terralocal.server.domain.limited_contracts import validate as validate_contracts
    from terralocal.server.persistence.migrations import LIMITED_HEADHUNTING_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        prior = any(db.execute(query).fetchone() for table, query in (
            ("gacha_history", "SELECT 1 FROM gacha_history WHERE banner_id LIKE 'LIMITED_%' LIMIT 1"),
            ("gacha_pity", "SELECT 1 FROM gacha_pity WHERE group_id LIKE 'LIMITED_%' LIMIT 1"),
            ("headhunting_banners", "SELECT 1 FROM headhunting_banners WHERE pool_id LIKE 'LIMITED_%' LIMIT 1")) if table in tables)
        saved = any(db.execute(f"SELECT 1 FROM {entity.__tablename__} LIMIT 1").fetchone()
                    for entity in ENTITIES if entity.__tablename__ in tables)
        missing = {entity.__tablename__ for entity in ENTITIES} - tables
        if missing:
            if saved or prior or version and revision_at_least(version[0], LIMITED_HEADHUNTING_REVISION):
                raise ValueError("限定寻访数据库缺少来源表，不能自动补空")
            # Old balances also need a provenance decision before schema changes.
            if "currencies" in tables and data is not None:
                for coin, amount in db.execute("SELECT item_id,balance FROM currencies WHERE balance != 0"):
                    if data.item(coin)["itemType"] == "LMTGS_COIN":
                        raise ValueError("旧契约余额缺少到期来源，不能自动补造")
            return
        for entity in ENTITIES:
            if db.execute(f"PRAGMA foreign_key_check({entity.__tablename__})").fetchone():
                raise ValueError("限定寻访来源引用不完整")
        if data is None:
            if saved or prior:
                raise ValueError("限定存档必须提供匹配的 GameData")
            return
    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for account_id in session.scalars(select(m.Account.id)):
                ctx = Context(session, data, account_id)
                validate_all(ctx)
                validate_contracts(ctx)
    except (DomainError, KeyError, TypeError) as error:
        raise ValueError("限定寻访或契约存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
