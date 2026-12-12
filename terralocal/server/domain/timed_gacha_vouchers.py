"""Native expiring gacha vouchers with explicit local grant provenance."""

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS
from terralocal.server.persistence import models as m

POLICY = "local-timed-gacha-voucher-v1"
LIMIT = 2_000_000_000


def rules(data):
    return data.timed_gacha_vouchers if data is not None else {}


def invalid():
    raise DomainError("TIMED_GACHA_VOUCHER_STATE", "限时寻访券余额、到期时间或来源不一致，请保留存档", 503)


def validate(ctx):
    catalog = rules(ctx.data)
    lots = {row.item_id: row for row in ctx.rows(m.TimedGachaVoucher)}
    inventory = {row.item_id: row for row in ctx.rows(m.InventoryItem)
                 if ctx.data.item(row.item_id)["itemType"] in KINDS}
    if any(row.count and item not in lots for item, row in inventory.items()):
        invalid()
    for item, row in lots.items():
        rule, stock = catalog.get(item), inventory.get(item)
        if (rule is None or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or row.rules_hash != rule["hash"] or row.expires_at != rule["expires"]
                or type(row.created_at) is not int or not 0 <= row.created_at <= row.expires_at
                or any(type(n) is not int or not 0 <= n <= LIMIT for n in (row.credited, row.spent, row.expired))
                or row.spent + row.expired > row.credited or stock is None
                or type(stock.count) is not int or stock.count != row.credited - row.spent - row.expired
                or row.expired_at is None and row.expired != 0
                or row.expired_at is not None and (type(row.expired_at) is not int
                    or not row.expires_at < row.expired_at <= MAX_TIMESTAMP or stock.count != 0)):
            invalid()
    return lots


def balance(ctx, item):
    row = validate(ctx).get(item)
    return row.credited - row.spent if row is not None and row.expired_at is None and ctx.now <= row.expires_at else 0


def change(ctx, item, amount):
    if type(amount) is not int:
        raise DomainError("INVALID_COST", "限时寻访券变动必须为整数")
    rule = rules(ctx.data).get(item)
    if rule is None:
        raise DomainError("TIMED_GACHA_VOUCHER_UNAVAILABLE", "此券缺少匹配的限时寻访目录", 501)
    row = validate(ctx).get(item)
    if ctx.now > rule["expires"] or row is not None and row.expired_at is not None:
        raise DomainError("TIMED_GACHA_VOUCHER_EXPIRED", "此寻访券已到期，不能回拨后重新发放或使用", 409)
    stock = ctx.session.get(m.InventoryItem, (ctx.account_id, item))
    old = stock.count if stock else 0
    if old + amount < 0:
        raise DomainError("INSUFFICIENT_ITEM", "专用寻访券不足")
    if old + amount > LIMIT or row is not None and row.credited + max(amount, 0) > LIMIT:
        raise DomainError("INVENTORY_LIMIT", "专用寻访券数量超出范围")
    if row is None:
        row = m.TimedGachaVoucher(account_id=ctx.account_id, item_id=item, policy=POLICY,
            gamedata_hash=ctx.data.manifest["hash"], rules_hash=rule["hash"], expires_at=rule["expires"],
            created_at=ctx.now, credited=0, spent=0, expired=0)
        ctx.session.add(row)
    if stock is None:
        stock = m.InventoryItem(account_id=ctx.account_id, item_id=item, count=0)
        ctx.session.add(stock)
    stock.count = old + amount
    row.credited += max(amount, 0)
    row.spent += max(-amount, 0)
    ctx.session.flush()


def payment(ctx, item, *, pool_id, pool, count):
    rule = rules(ctx.data).get(item)
    if (rule is None or rule["draws"] > count
            or rule["family"] == "LIMITED" and pool["rule_type"] != "LIMITED"
            or rule["family"] != "LIMITED" and rule["pool"] != pool_id):
        raise DomainError("INVALID_GACHA_PAYMENT", "专用寻访券不适用于此卡池或次数")
    row = validate(ctx).get(item)
    if ctx.now > rule["expires"] or row is not None and row.expired_at is not None:
        raise DomainError("TIMED_GACHA_VOUCHER_EXPIRED", "此专用寻访券已到期", 409)
    return 1, rule["draws"], rule["kind"]


def snapshot(ctx):
    return {item: {"1": {"ts": row.expires_at, "count": row.credited - row.spent - row.expired}}
            for item, row in validate(ctx).items()}


def reconcile(ctx):
    changed = False
    for item, row in validate(ctx).items():
        if row.expired_at is not None or ctx.now <= row.expires_at:
            continue
        row.expired, row.expired_at = row.credited - row.spent, ctx.now
        ctx.session.get(m.InventoryItem, (ctx.account_id, item)).count = 0
        ctx.emit("TimedGachaVoucherExpired", item_id=item, count=row.expired, policy=POLICY)
        changed = True
    ctx.session.flush()
    return changed


def preflight(data, path):
    """Reject missing sources before migration; never infer login/event grants."""
    rules(data)  # Validate the selected catalog even when no save exists yet.
    if not path.exists():
        return
    from terralocal.server.domain.context import Context
    from terralocal.server.persistence.migrations import TIMED_GACHA_VOUCHER_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        if "timed_gacha_vouchers" not in tables:
            if version and revision_at_least(version[0], TIMED_GACHA_VOUCHER_REVISION):
                raise ValueError("限时寻访券存档缺少来源表，不能自动补空")
            if data is not None and "inventory_items" in tables:
                for item, amount in db.execute("SELECT item_id,count FROM inventory_items WHERE count != 0"):
                    if data.item(item)["itemType"] in KINDS:
                        raise ValueError("旧限时寻访券缺少独立来源，不能推算赠送或到期历史")
            return
        if db.execute("PRAGMA foreign_key_check(timed_gacha_vouchers)").fetchone():
            raise ValueError("限时寻访券缺少所属账号")
        if data is None:
            if db.execute("SELECT 1 FROM timed_gacha_vouchers LIMIT 1").fetchone():
                raise ValueError("限时寻访券必须提供匹配的GameData")
            return
    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate(Context(session, data, owner))
    except (DomainError, KeyError, TypeError) as error:
        raise ValueError("限时寻访券存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
