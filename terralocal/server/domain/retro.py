"""Owned archive balances, weekly opportunities and transactional unlocks.

The seed/open-bit and sign-in checkpoints are versioned emulator policy.
Clock rewinds never recreate spent grants. Static availability is independent
of ownership; reward restoration and archive battles are separate features.
"""

import re
import sqlite3
from contextlib import closing

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP, ServerClock
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import battle_binding
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY_VERSION = "retro-wallet-signin-v1"
_TABLES = {"retro_accounts", "retro_blocks", "retro_weeks", "retro_coin_events"}
_SHA = re.compile(r"[0-9a-f]{64}")


def available(data):
    return data is not None and "retro_table" in data.manifest["tables"]


def rules_hash(data):
    return fingerprint({"policy": POLICY_VERSION, "retro": data.manifest["tables"]["retro_table"],
                        "activity": data.manifest["tables"]["activity_table"]})


def _account(ctx):
    if not available(ctx.data):
        raise DomainError("RETRO_DATA_MISSING", "缺少匹配的常驻归档数据", 503)
    row = ctx.session.get(m.RetroAccount, ctx.account_id)
    if (row is None or row.gamedata_hash != ctx.data.manifest["hash"]
            or row.policy_version != POLICY_VERSION or row.rules_hash != rules_hash(ctx.data)):
        raise DomainError("RETRO_STATE_INCOMPATIBLE", "归档存档缺少初始化或版本绑定不匹配", 503)
    return row


def initialize(ctx):
    """Seed a newly created account, never convert an existing unbound save."""
    if not available(ctx.data):
        return
    if ctx.session.get(m.RetroAccount, ctx.account_id) is not None:
        _account(ctx)
        return
    catalog = ctx.data.retro
    period = ctx.clock.period("weekly", at=ctx.now)
    row = m.RetroAccount(account_id=ctx.account_id, gamedata_hash=ctx.data.manifest["hash"],
                         policy_version=POLICY_VERSION, rules_hash=rules_hash(ctx.data),
                         coin=catalog.coin_rules.initial, initialized_at=ctx.now, observed_at=ctx.now,
                         highest_week=period, last_login_id=0, last_login_binding=None)
    ctx.session.add(row)
    ctx.session.flush()
    ctx.session.add(m.RetroWeek(account_id=ctx.account_id, period=period, created_at=ctx.now, granted=0))
    for ident in catalog.activities:
        ctx.session.add(m.RetroBlock(account_id=ctx.account_id, retro_id=ident, locked=True, opened=False, unlock_cost=0))
    ctx.session.add(m.RetroCoinEvent(account_id=ctx.account_id, event_key="INITIAL", kind="INITIAL",
                                    amount=row.coin, balance_after=row.coin, created_at=ctx.now))
    ctx.session.flush()


def _advance(ctx, row):
    if ctx.now < row.observed_at:
        return None, False
    period = ctx.clock.period("weekly", at=ctx.now)
    changed = False
    if period > row.highest_week:
        # Missed weeks are not accumulated. Retain older journals on rewind.
        row.highest_week = period
        ctx.session.add(m.RetroWeek(account_id=ctx.account_id, period=period, created_at=ctx.now, granted=0))
        changed = True
    if ctx.now > row.observed_at:
        row.observed_at = ctx.now
        changed = True
    ctx.session.flush()
    week = ctx.session.get(m.RetroWeek, (ctx.account_id, period))
    if week is None:
        raise DomainError("RETRO_STATE_INCOMPATIBLE", "归档每周机会记录缺失", 503)
    return week, changed


def signin(ctx, *, calendar=False):
    """A fresh game login or successful cross-day refresh can claim one week.

    Repeating syncData in the same login is a read of that sign-in, even after
    spending coins. A full wallet retains its unclaimed opportunity.
    """
    if not available(ctx.data):
        return False
    row = _account(ctx)
    week, changed = _advance(ctx, row)
    if week is None:
        return False
    local = ctx.local_session
    latest = ctx.session.scalar(select(m.LocalSession.id).where(
        m.LocalSession.account_id == ctx.account_id, m.LocalSession.kind == "game")
        .order_by(m.LocalSession.id.desc()).limit(1))
    if local is None or local.kind != "game" or local.account_id != ctx.account_id or local.id != latest:
        return changed
    binding = battle_binding(local)
    fresh = row.last_login_binding != binding
    if not fresh and not calendar:
        return changed
    if fresh:
        row.last_login_id, row.last_login_binding = local.id, binding
        changed = True
    if week.claimed_at is not None:
        return changed
    level = ctx.profile.level
    if type(level) is not int or not 1 <= level <= ctx.data.constants["maxPlayerLevel"]:
        raise DomainError("INVALID_RETRO_LEVEL", "归档领取所需玩家等级非法", 503)
    cap = ctx.data.retro.coin_rules.cap_for_level(level)
    amount = min(ctx.data.retro.coin_rules.per_week, max(0, cap - row.coin))
    if amount == 0:
        return changed
    row.coin += amount
    week.claimed_at, week.granted = ctx.now, amount
    week.claim_level, week.cap = level, cap
    ctx.session.add(m.RetroCoinEvent(account_id=ctx.account_id, event_key="CLAIM:" + week.period,
                                    kind="WEEKLY", amount=amount, balance_after=row.coin,
                                    created_at=ctx.now, period=week.period))
    ctx.session.flush()
    return True


def unlock(ctx, ident):
    row = _account(ctx)
    if type(ident) is not str or ident not in ctx.data.retro.activities:
        raise DomainError("UNKNOWN_RETRO", "归档活动不存在", 404)
    block = ctx.session.get(m.RetroBlock, (ctx.account_id, ident))
    if block is None:
        raise DomainError("RETRO_STATE_INCOMPATIBLE", "归档区块记录缺失", 503)
    if not block.locked:
        return {"result": 0}  # New sequence retries do not purchase twice.
    if not ctx.data.retro.available_at(ident, ctx.now):
        raise DomainError("RETRO_NOT_OPEN", "归档活动尚未开放", 409)
    cost = ctx.data.retro.coin_rules.unlock_cost
    if row.coin < cost:
        raise DomainError("INSUFFICIENT_RETRO_COIN", "事相结晶不足", 409)
    row.coin -= cost
    row.observed_at = max(row.observed_at, ctx.now)
    # The independent open bit has no proved transition here; preserve it.
    block.locked, block.unlocked_at, block.unlock_cost = False, ctx.now, cost
    ctx.session.add(m.RetroCoinEvent(account_id=ctx.account_id, event_key="UNLOCK:" + ident,
                                    kind="UNLOCK", amount=-cost, balance_after=row.coin,
                                    created_at=ctx.now, retro_id=ident))
    ctx.session.flush()
    from terralocal.server.domain.story import reconcile_stages

    # Old read flags can suppress a new native commit. Once ownership is valid,
    # repair their progression in this same delta without re-paying old rewards.
    reconcile_stages(ctx)
    return {"result": 0}


def _blocks(ctx):
    blocks = ctx.read_rows(m.RetroBlock)
    if {b.retro_id for b in blocks} != ctx.data.retro.activities.keys():
        raise DomainError("RETRO_STATE_INCOMPATIBLE", "归档区块目录不完整", 503)
    return blocks


def unlocked_blocks(ctx, *, at=None):
    """Bound ownership and release time only; stage prerequisites are separate."""
    _account(ctx)
    at = ctx.now if at is None else at
    return frozenset(b.retro_id for b in _blocks(ctx)
                     if not b.locked and ctx.data.retro.available_at(b.retro_id, at))


def snapshot(ctx, *, at=None):
    row = _account(ctx)
    period = ctx.clock.period("weekly", at=ctx.now if at is None else at)
    week = ctx.session.get(m.RetroWeek, (ctx.account_id, period))
    pending = (ctx.now >= row.observed_at and
               (period > row.highest_week or period == row.highest_week and week is not None and week.claimed_at is None))
    blocks = _blocks(ctx)
    # Fresh accounts have no record-restoration claims or reward permissions.
    # Their separate reward routes remain unsupported rather than minting any.
    return {"coin": row.coin, "supplement": bool(pending),
            "block": {b.retro_id: {"locked": b.locked, "open": b.opened} for b in blocks},
            "trail": {}, "rewardPerm": []}


def _integer(value, *, maximum=2**31 - 1):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("归档存档整数越界")


def preflight(data, path):
    """Read-only admission before migration, startup or candidate restore."""
    enabled = available(data)
    if enabled:
        catalog = data.retro
        binding = rules_hash(data)
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        from terralocal.server.persistence.migrations import RETRO_REVISION, revision_at_least

        revision = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        if revision and revision_at_least(revision[0], RETRO_REVISION) and _TABLES - tables:
            raise ValueError("归档数据库版本缺少必要数据表")
        owners = db.execute("SELECT id FROM accounts").fetchall() if "accounts" in tables else []
        records = db.execute("SELECT * FROM retro_accounts").fetchall() if "retro_accounts" in tables else []
        if not enabled:
            if records or any(db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone()
                              for table in _TABLES - {"retro_accounts"} if table in tables):
                raise ValueError("归档存档需要原兼容数据，不能移除归档表")
            return
        if _TABLES - tables:
            present_children = _TABLES.intersection(tables) - {"retro_accounts"}
            if owners or records or any(db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone()
                                        for table in present_children):
                raise ValueError("已有账号缺少归档版本绑定；请保留原保存并使用新兼容档")
            return  # An empty older database may acquire the four empty tables.
        if {r["account_id"] for r in records} != {r["id"] for r in owners}:
            raise ValueError("已有账号缺少归档版本绑定；请保留原保存并使用新兼容档")
        for table in _TABLES - {"retro_accounts"}:
            if db.execute(f'SELECT 1 FROM "{table}" c LEFT JOIN retro_accounts a ON a.account_id=c.account_id '
                          'WHERE a.account_id IS NULL LIMIT 1').fetchone():
                raise ValueError("归档子记录缺少所属账号")
        clock = ServerClock(None)
        for row in records:
            owner = row["account_id"]
            if (row["gamedata_hash"] != data.manifest["hash"] or row["policy_version"] != POLICY_VERSION
                    or row["rules_hash"] != binding):
                raise ValueError("归档存档与GameData或本地策略不匹配")
            _integer(row["coin"])
            for key in ("initialized_at", "observed_at"):
                _integer(row[key], maximum=MAX_TIMESTAMP)
            _integer(row["last_login_id"], maximum=2**63 - 1)
            if (row["observed_at"] < row["initialized_at"] or
                    (row["last_login_id"] == 0) != (row["last_login_binding"] is None)
                    or row["last_login_binding"] is not None and (type(row["last_login_binding"]) is not str
                                                               or not _SHA.fullmatch(row["last_login_binding"]))):
                raise ValueError("归档时间或登录绑定非法")
            blocks = {r["retro_id"]: r for r in db.execute("SELECT * FROM retro_blocks WHERE account_id=?", (owner,))}
            if blocks.keys() != catalog.activities.keys():
                raise ValueError("归档区块引用不完整")
            weeks = {r["period"]: r for r in db.execute("SELECT * FROM retro_weeks WHERE account_id=?", (owner,))}
            if row["highest_week"] not in weeks or row["highest_week"] != max(weeks):
                raise ValueError("归档周记录缺失或高水位不匹配")
            events, balance = {}, 0
            for event in db.execute("SELECT * FROM retro_coin_events WHERE account_id=? ORDER BY id", (owner,)):
                if event["event_key"] in events:
                    raise ValueError("归档流水键重复")
                _integer(event["created_at"], maximum=MAX_TIMESTAMP)
                if (type(event["amount"]) is not int or not -(2**31 - 1) <= event["amount"] <= 2**31 - 1
                        or event["created_at"] > row["observed_at"]):
                    raise ValueError("归档流水数量或时间非法")
                before = balance
                balance += event["amount"]
                if not 0 <= balance <= 2**31 - 1 or event["balance_after"] != balance:
                    raise ValueError("归档流水余额不一致")
                key, kind = event["event_key"], event["kind"]
                if kind == "INITIAL":
                    if (events or key != "INITIAL" or event["amount"] != catalog.coin_rules.initial
                            or event["created_at"] != row["initialized_at"] or event["retro_id"] is not None
                            or event["period"] is not None):
                        raise ValueError("归档初始流水非法")
                elif kind == "WEEKLY":
                    week = weeks.get(event["period"])
                    if (week is None or key != "CLAIM:" + week["period"] or event["retro_id"] is not None
                            or event["amount"] != week["granted"] or not 0 < event["amount"] <= catalog.coin_rules.per_week
                            or event["created_at"] != week["claimed_at"]):
                        raise ValueError("归档周领取流水非法")
                    if (type(week["claim_level"]) is not int or not 1 <= week["claim_level"] <= data.constants["maxPlayerLevel"]
                            or week["cap"] != catalog.coin_rules.cap_for_level(week["claim_level"])
                            or event["amount"] != min(catalog.coin_rules.per_week, max(0, week["cap"] - before))):
                        raise ValueError("归档周领取缺少匹配的等级、上限和余额依据")
                elif kind == "UNLOCK":
                    block = blocks.get(event["retro_id"])
                    if (block is None or key != "UNLOCK:" + block["retro_id"] or block["locked"] != 0
                            or event["amount"] != -block["unlock_cost"] or event["period"] is not None
                            or event["created_at"] != block["unlocked_at"]):
                        raise ValueError("归档解锁流水非法")
                else:
                    raise ValueError("归档流水类型未知")
                events[key] = event
            if "INITIAL" not in events or balance != row["coin"]:
                raise ValueError("归档余额缺少完整收支依据")
            for ident, block in blocks.items():
                if block["locked"] not in (0, 1) or block["opened"] not in (0, 1):
                    raise ValueError("归档区块布尔非法")
                if block["locked"]:
                    if block["unlocked_at"] is not None or block["unlock_cost"] != 0 or "UNLOCK:" + ident in events:
                        raise ValueError("未解锁区块包含扣费记录")
                elif ("UNLOCK:" + ident not in events or block["unlock_cost"] != catalog.coin_rules.unlock_cost):
                    raise ValueError("已解锁区块缺少扣费依据")
            for period, week in weeks.items():
                _integer(week["created_at"], maximum=MAX_TIMESTAMP)
                if clock.period("weekly", at=week["created_at"]) != period or week["created_at"] > row["observed_at"]:
                    raise ValueError("归档周时间非法")
                if week["claimed_at"] is None:
                    if (week["granted"] != 0 or week["claim_level"] is not None or week["cap"] is not None
                            or "CLAIM:" + period in events):
                        raise ValueError("未领取机会含有收支记录")
                elif ("CLAIM:" + period not in events or not week["created_at"] <= week["claimed_at"] <= row["observed_at"]
                      or clock.period("weekly", at=week["claimed_at"]) != period):
                    raise ValueError("归档领取时间或依据非法")
