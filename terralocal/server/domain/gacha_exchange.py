"""Atomic native LMTGS/EPGS purchases and immutable admitted definitions."""

import json
import sqlite3
import uuid
from contextlib import closing

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.voucher_shop import check_bans
from terralocal.server.gamedata.gacha_exchange import LIMIT
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m


def invalid():
    raise DomainError("GACHA_EXCHANGE_STATE", "兑换购买记录或已接纳目录不一致，请保留存档", 503)


def catalog(ctx):
    return getattr(ctx.data, "gacha_exchange_catalog", None)


def validate_purchase(row, source):
    cycle = source.cycle(row["shop_id"], row["period"]) if source else None
    offer = next((o for o in cycle.goodList if o.goodId == row["good_id"]), None) if cycle else None
    if (offer is None or type(row["count"]) is not int or not 1 <= row["count"] <= LIMIT
            or type(row["unit_price"]) is not int or row["unit_price"] != offer.price
            or type(row["created_at"]) is not int or not cycle.active(row["created_at"])
            or not offer.active(row["created_at"]) or row["count"] * offer.price > LIMIT
            or row["count"] * offer.item.count > LIMIT
            or cycle.shop == "LMTGS" and row["count"] > 100):
        invalid()
    return offer


def counts(ctx, shop):
    source, result = catalog(ctx), {}
    for row in ctx.read_rows(m.GachaExchangePurchase):
        if row.shop_id != shop:
            continue
        entry = row._mapping
        offer = validate_purchase(entry, source)
        result[row.good_id] = result.get(row.good_id, 0) + row.count
        if result[row.good_id] > LIMIT or offer.availCount != -1 and result[row.good_id] > offer.availCount:
            invalid()
    return result


def project(ctx, shop):
    return {"info": [{"id": key, "count": value} for key, value in sorted(counts(ctx, shop).items())]}


def active_cycles(ctx, shop):
    source = catalog(ctx)
    if shop == "EPGS":
        cycle = source.cycle(shop, "permanent") if source else None
        if cycle is None:
            raise DomainError("GACHA_EXCHANGE_NOT_READY", "请导入匹配版本的参数模型商品目录", 503)
        return [cycle] if cycle.active(ctx.now) else []
    if "shop_client_table" not in ctx.data.manifest["tables"]:
        raise DomainError("GACHA_EXCHANGE_NOT_READY", "缺少匹配的限定兑换期", 503)
    schedules = ctx.data.table("shop_client_table").get("ls")
    if not isinstance(schedules, list):
        raise DomainError("GACHA_EXCHANGE_NOT_READY", "缺少明确的限定兑换期目录", 503)
    result = []
    for row in schedules:
        if not row["startTime"] <= ctx.now <= row["endTime"]:
            continue
        cycle = source.cycle(shop, row["gachaPoolId"]) if source else None
        if cycle is None:
            raise DomainError("GACHA_EXCHANGE_NOT_READY", "当前限定兑换期缺少真实商品目录", 503)
        result.append(cycle)
    return result


def list_goods(ctx, shop):
    cycles = active_cycles(ctx, shop)
    return {"goodList": [row.wire(shop, cycle.currencyId) for cycle in cycles
                         for row in sorted(cycle.goodList, key=lambda r: (r.sortId, r.goodId)) if row.active(ctx.now)],
            "newFlag": [key for cycle in cycles for key in cycle.newFlag
                        if any(row.goodId == key and row.active(ctx.now) for row in cycle.goodList)]}


def buy(ctx, shop, good_id, count):
    if type(count) is not int or not 1 <= count <= LIMIT:
        raise DomainError("INVALID_PURCHASE_COUNT", "购买数量必须为正整数")
    cycles = active_cycles(ctx, shop)
    pair = next(((cycle, row) for cycle in cycles for row in cycle.goodList if row.goodId == good_id), None)
    if pair is None:
        source = catalog(ctx)
        known = source and any(c.shop == shop and any(o.goodId == good_id for o in c.goodList) for c in source.cycles)
        raise DomainError("GOOD_UNAVAILABLE" if known else "UNKNOWN_GOOD",
                          "此兑换商品不在销售期" if known else "此兑换商品不存在", 409 if known else 404)
    cycle, offer = pair
    if not offer.active(ctx.now):
        raise DomainError("GOOD_UNAVAILABLE", "此兑换商品尚未上架或已下架", 409)
    check_bans(ctx, good_id)
    purchased = counts(ctx, shop).get(good_id, 0)
    if purchased + count > LIMIT:
        raise DomainError("PURCHASE_LIMIT", "累计购买数量超出范围")
    if offer.availCount != -1 and purchased + count > offer.availCount:
        raise DomainError("GOOD_SOLD_OUT", "购买数量超过剩余库存", 409)
    if (offer.price * count > LIMIT or offer.item.count * count > LIMIT
            or shop == "LMTGS" and count > 100):
        # A local per-request bound prevents millions of character acquisitions.
        # This does not impose a lifetime stock cap on unlimited offers.
        raise DomainError("PURCHASE_LIMIT", "单次兑换数量超出处理范围")
    ctx.consume([{"id": cycle.currencyId, "count": offer.price * count}])
    items = ctx.rewards([offer.item.model_dump()], count)
    ctx.session.add(m.GachaExchangePurchase(id=str(uuid.uuid4()), account_id=ctx.account_id,
        shop_id=shop, period=cycle.period, good_id=good_id, count=count,
        unit_price=offer.price, created_at=ctx.now))
    ctx.emit("GachaExchangePurchased", shop=shop, period=cycle.period, good_id=good_id,
             count=count, currency=cycle.currencyId, spent=offer.price * count)
    ctx.session.flush()
    return {"items": items}


def preflight(source, path):
    """Check every existing definition/purchase read-only before migration writes."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        names = {"gacha_exchange_catalogs", "gacha_exchange_purchases"}
        if not tables & names:
            from terralocal.server.persistence.migrations import GACHA_EXCHANGE_REVISION, revision_at_least

            versions = list(db.execute("SELECT version_num FROM alembic_version")) if "alembic_version" in tables else []
            if any(revision_at_least(row[0], GACHA_EXCHANGE_REVISION) for row in versions):
                invalid()
            return
        if not names <= tables or db.execute("PRAGMA foreign_key_check(gacha_exchange_purchases)").fetchone():
            invalid()
        required = {"gacha_exchange_catalogs": {"shop_id", "period", "definition"},
                    "gacha_exchange_purchases": {"id", "account_id", "shop_id", "period", "good_id", "count", "unit_price", "created_at"}}
        if any(not fields <= {r[1] for r in db.execute("PRAGMA table_info(" + name + ")")}
               for name, fields in required.items()):
            invalid()
        definitions = {}
        for row in db.execute("SELECT * FROM gacha_exchange_catalogs"):
            key = row["shop_id"], row["period"]
            cycle = source.cycle(*key) if source else None
            try:
                definition = json.loads(row["definition"])
            except (TypeError, ValueError):
                invalid()
            if cycle is None or not same_json_value(definition, source.binding(cycle)):
                invalid()
            definitions[key] = definition
        sums = {}
        for row in db.execute("SELECT * FROM gacha_exchange_purchases"):
            if (row["shop_id"], row["period"]) not in definitions:
                invalid()
            offer = validate_purchase(row, source)
            key = row["account_id"], row["good_id"]
            sums[key] = sums.get(key, 0) + row["count"]
            if sums[key] > LIMIT or offer.availCount != -1 and sums[key] > offer.availCount:
                invalid()


def admit(source, database):
    if source is None:
        return
    with database.transaction() as session:
        for cycle in source.cycles:
            key, definition = (cycle.shop, cycle.period), source.binding(cycle)
            row = session.get(m.GachaExchangeCatalog, key)
            if row is None:
                session.add(m.GachaExchangeCatalog(shop_id=cycle.shop, period=cycle.period, definition=definition))
            elif not same_json_value(row.definition, definition):
                invalid()
        # Preflight normally covers this; also protect a second initializing process.
        if any(source.cycle(row.shop_id, row.period) is None for row in session.scalars(select(m.GachaExchangeCatalog))):
            invalid()
