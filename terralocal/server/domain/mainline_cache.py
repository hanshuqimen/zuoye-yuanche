"""Native pending-cache claims, with explicitly local, audited GM deposits.

Historical official compensation eligibility is unknown. No stage progress
creates these grants; the only admitted producer is an identified GM deposit.
"""

import json
import re
import sqlite3
from contextlib import closing

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import CURRENCY_TYPES
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "local-gm-mainline-cache-v1"
AUDIT_ACTION = "mainline-cache-grant-created"
SUPPORTED = CURRENCY_TYPES | {"MATERIAL", "CARD_EXP", "FURN", "EXP_PLAYER"}
MAX_PENDING_ITEMS = 256
MAX_GRANT_ITEMS = 50


def _enabled(data):
    from terralocal.server.domain.mainline_records import available

    return available(data)


def _source_id(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", value) is not None


def _rewards(data, value):
    if type(value) is not list or not 1 <= len(value) <= MAX_GRANT_ITEMS:
        raise ValueError("主线缓存补发清单必须包含有限的明确物品")
    result, seen = [], set()
    for item in value:
        if (type(item) is not dict or set(item) != {"id", "type", "count"}
                or type(item["id"]) is not str or not item["id"] or item["id"] in seen
                or type(item["type"]) is not str or item["type"] not in SUPPORTED
                or type(item["count"]) is not int or not 1 <= item["count"] <= 1_000_000):
            raise ValueError("主线缓存物品、类型或数量非法，特殊奖励仍未适配")
        if data.item(item["id"])["itemType"] != item["type"]:
            raise ValueError("主线缓存物品类型与原匹配版本不符")
        seen.add(item["id"])
        result.append(dict(item))
    return result


def _validate(row, data, audit):
    if (not _enabled(data) or not _source_id(row["source_id"]) or row["policy"] != POLICY
            or row["gamedata_hash"] != data.manifest["hash"]
            or type(row["reason"]) is not str or not row["reason"].strip() or len(row["reason"]) > 256
            or type(row["created_at"]) is not int or not 0 <= row["created_at"] <= MAX_TIMESTAMP
            or row["claimed_at"] is not None and (
                type(row["claimed_at"]) is not int or not 0 <= row["claimed_at"] <= MAX_TIMESTAMP)):
        raise ValueError("主线缓存的来源、版本、时间或本地策略不匹配")
    rewards = _rewards(data, row["rewards"])
    expected = {"sourceId": row["source_id"], "policy": POLICY, "gamedataHash": row["gamedata_hash"],
                "reason": row["reason"], "rewards": rewards}
    if (audit is None or audit["id"] != row["source_audit_id"] or audit["actor"] != "admin"
            or audit["action"] != AUDIT_ACTION or audit["account_id"] != row["account_id"]
            or audit["created_at"] != row["created_at"] or not same_json_value(audit["detail"], expected)):
        raise ValueError("主线缓存缺少原始补发审计或与审计内容不符")


def _validate_all(data, rows, audits):
    if {r["source_audit_id"] for r in rows} != set(audits) or len(rows) != len(audits):
        raise ValueError("主线缓存补发记录与原始审计不完整，不能自动补空")
    # Reject invalid timestamp types before sorting mixed, corrupted values.
    for row in rows:
        _validate(row, data, audits.get(row["source_audit_id"]))
    pending = []
    for row in sorted(rows, key=lambda r: (r["created_at"], r["source_id"])):
        if row["claimed_at"] is None:
            pending.extend(dict(item) for item in row["rewards"])
    if len(pending) > MAX_PENDING_ITEMS:
        raise ValueError("待领取主线缓存清单超出支持范围")
    return pending


def snapshot(ctx):
    rows = [r._mapping for r in ctx.read_rows(m.MainlineCacheGrant)]
    audits = {r.id: r._mapping for r in ctx.session.execute(select(m.AuditLog.__table__).where(
        m.AuditLog.account_id == ctx.account_id, m.AuditLog.action == AUDIT_ACTION))}
    try:
        return _validate_all(ctx.data, rows, audits)
    except (ValueError, KeyError, TypeError, DomainError) as error:
        raise DomainError("MAINLINE_CACHE_STATE_INCOMPATIBLE", "主线缓存或原始补发审计无法验证，请保留存档", 503) from error


def queue(ctx, source_id, reason, entries):
    """A retry with the same source must never create another pending grant."""
    if not _enabled(ctx.data):
        raise DomainError("MAINLINE_CACHE_UNAVAILABLE", "当前版本没有匹配的主线缓存投影", 501)
    if (not _source_id(source_id) or type(reason) is not str or not reason.strip() or len(reason) > 256
            or type(entries) is not list or not 1 <= len(entries) <= MAX_GRANT_ITEMS
            or any(type(item) is not dict or set(item) != {"id", "count"} for item in entries)):
        raise DomainError("INVALID_MAINLINE_CACHE_GRANT", "请填写补发编号、原因及明确物品数量")
    try:
        rewards = _rewards(ctx.data, [{**item, "type": ctx.data.item(item["id"])["itemType"]} for item in entries])
    except (ValueError, KeyError, TypeError, DomainError) as error:
        raise DomainError("INVALID_MAINLINE_CACHE_GRANT", "补发物品或数量无效，特殊奖励仍未适配") from error
    current = snapshot(ctx)
    old = ctx.session.get(m.MainlineCacheGrant, (ctx.account_id, source_id))
    if old is not None:
        if old.reason != reason or not same_json_value(old.rewards, rewards):
            raise DomainError("MAINLINE_CACHE_SOURCE_CONFLICT", "相同补发编号不能更换原因或奖励", 409)
        return {"sourceId": source_id, "created": False, "claimed": old.claimed_at is not None}
    if len(current) + len(rewards) > MAX_PENDING_ITEMS:
        raise DomainError("MAINLINE_CACHE_FULL", "待领取的主线缓存过多，请先在游戏中领取", 409)
    detail = {"sourceId": source_id, "policy": POLICY, "gamedataHash": ctx.data.manifest["hash"],
              "reason": reason, "rewards": rewards}
    audit = m.AuditLog(actor="admin", account_id=ctx.account_id, action=AUDIT_ACTION,
                       detail=detail, created_at=ctx.now)
    ctx.session.add(audit)
    ctx.session.flush()
    ctx.session.add(m.MainlineCacheGrant(account_id=ctx.account_id, source_id=source_id,
        source_audit_id=audit.id, gamedata_hash=ctx.data.manifest["hash"], policy=POLICY,
        reason=reason, rewards=rewards, created_at=ctx.now, claimed_at=None))
    ctx.session.flush()
    return {"sourceId": source_id, "created": True, "claimed": False}


def claim(ctx):
    if not _enabled(ctx.data):
        raise DomainError("MAINLINE_CACHE_UNAVAILABLE", "缺少匹配的主线缓存数据", 503)
    rewards = snapshot(ctx)  # Validate every grant before the first inventory change.
    granted = ctx.rewards(rewards)
    for row in ctx.rows(m.MainlineCacheGrant):
        if row.claimed_at is None:
            row.claimed_at = ctx.now
    if rewards:
        ctx.emit("MainlineCacheClaimed", items=len(rewards), policy=POLICY)
    ctx.session.flush()
    return {"items": granted}


def preflight(data, path):
    """Read-only admission before migrations; no inferred historical rewards."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        from terralocal.server.persistence.migrations import MAINLINE_CACHE_REVISION, revision_at_least

        audits = {r["id"]: {**dict(r), "detail": json.loads(r["detail"])} for r in db.execute(
            "SELECT * FROM audit_log WHERE action=?", (AUDIT_ACTION,))} if "audit_log" in tables else {}
        if "mainline_cache_grants" not in tables:
            if audits or version and revision_at_least(version[0], MAINLINE_CACHE_REVISION):
                raise ValueError("主线缓存数据库版本缺少补发记录，不能自动补空")
            return
        rows = [{**dict(r), "rewards": json.loads(r["rewards"])} for r in db.execute("SELECT * FROM mainline_cache_grants")]
        owners = {r[0] for r in db.execute("SELECT id FROM accounts")}
        if any(r["account_id"] not in owners for r in [*rows, *audits.values()]):
            raise ValueError("主线缓存缺少所属账号")
        if not rows and not audits:
            return
        for owner in {r["account_id"] for r in [*rows, *audits.values()]}:
            _validate_all(data, [r for r in rows if r["account_id"] == owner],
                          {k: v for k, v in audits.items() if v["account_id"] == owner})
