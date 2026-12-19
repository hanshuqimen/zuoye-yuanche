"""Daily credit stock and sourced purchases, atomically bound to one UID.

Selection/IDs/discount distribution are the catalog's explicit local policy.
Only direct ItemBundle sales are supported; ShopSlot replacement is unproven.
"""

import copy
import json
import random
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.social_credit import day, period, uid
from terralocal.server.domain.voucher_shop import check_bans
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.social_shop import MAX_TIME, POLICY
from terralocal.server.persistence import models as m

TABLES = {"social_shop_accounts", "social_shop_days", "social_shop_purchases"}


def catalog(data):
    return getattr(data, "social_shop_catalog", None)


def _contracts(source, at):
    return [c for group in source.groups if group.starts_at <= at for c in group.contracts]


def _daily(data, source, owner, target, at, spent, previous, purchased):
    carry = next((r for r in previous["goods"] if r["contract"] and r["goodId"] not in purchased), None) if previous else None
    completed = {r["key"] for r in previous["goods"] if r["goodId"] in purchased and r["contract"]} if previous else set()
    # The caller includes all historical contract keys, not just yesterday's.
    completed.update(purchased.values())
    contract = next((r for r in _contracts(source, at) if r.key not in completed), None)
    if carry:
        special = copy.deepcopy(carry)
    elif contract and spent >= contract.unlock_spend:
        special = {"key": contract.key, "contract": True,
            "goodId": "TLSC_" + target.replace("-", "") + "_" + owner + "_" + contract.key,
            "displayName": data.character(contract.character_id)["name"],
            "item": {"id": contract.character_id, "type": "CHAR", "count": 1},
            "price": contract.price, "originPrice": contract.price, "discount": 0.0,
            "availCount": 1, "slotItem": None}
    else:
        special = None
    rng = random.Random(int(fingerprint({"policy": POLICY, "uid": owner, "period": target,
                                        "catalog_hash": source.hash}), 16))
    choices = rng.sample(source.pool, 9 if special else 10)
    discounted, goods = rng.randint(3, 7), []
    for index, offer in enumerate(choices):
        rate = 0
        if index < discounted:
            rate = offer.rare_discount if offer.rare_discount and rng.randrange(100) == 0 else rng.choice((50, 75))
        goods.append({"key": offer.key, "contract": False,
            "goodId": "TLSC_" + target.replace("-", "") + "_" + owner + "_" + offer.key,
            "displayName": data.item(offer.item.id)["name"], "item": offer.item.model_dump(),
            "price": offer.price * (100 - rate) // 100, "originPrice": offer.price,
            "discount": rate / 100, "availCount": 1, "slotItem": None})
    goods.sort(key=lambda r: -r["discount"])
    active = [g for g in source.groups if g.starts_at <= at]
    return {"policy": POLICY, "catalog_hash": source.hash, "uid": owner, "period": target,
        "admitted_spend": spent, "credit_group": active[-1].id if active else "",
        "goods": ([special] if special else []) + goods}


def _purchase(source, owner, daily, offer, sequence, before):
    return {"policy": POLICY, "catalog_hash": source.hash, "uid": owner,
        "day_hash": daily.definition_hash, "good_id": offer["goodId"], "key": offer["key"],
        "item": offer["item"], "amount": offer["price"], "sequence": sequence,
        "spent_before": before, "spent_after": before + offer["price"]}


def _audit(data, source, owner, account, days, purchases, counters):
    nonzero = [r for r in counters if r.bought != 0]
    if any(type(r.bought) is not int or r.bought < 0 for r in counters):
        raise ValueError("信用商店旧计数无效")
    if account is None:
        if days or purchases or nonzero:
            raise ValueError("信用商店历史缺少账号来源；不能猜测历史消费")
        return {"account": None, "spent": 0, "purchased": {}, "charPurchase": {}, "last": None, "sequence": 0}
    if (source is None or account.uid != owner or account.definition != source.model_dump()
            or account.catalog_hash != source.hash
            or type(account.initialized_at) is not int or type(account.last_at) is not int
            or not source.valid_from <= account.initialized_at <= account.last_at <= MAX_TIME
            or account.last_period != period(account.last_at) or not days):
        raise ValueError("信用商店账号、版本或日期无效")
    ordered = sorted(purchases, key=lambda r: r.sequence)
    if [r.sequence for r in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("信用交易序列不连续")
    if any(r.account_id != account.account_id for r in [*days, *ordered, *counters]):
        raise ValueError("信用商店账号引用不一致")
    spent, purchased, char_counts, last, sequence, previous_at = 0, {}, {}, None, 0, account.initialized_at
    expected_counters = set()
    for daily in sorted(days, key=lambda r: r.period):
        if (type(daily.created_at) is not int or not previous_at <= daily.created_at <= account.last_at
                or day(daily.period) != period(daily.created_at) or daily.period > account.last_period):
            raise ValueError("信用商品刷新日期无效")
        expected = _daily(data, source, owner, daily.period, daily.created_at, spent, last, purchased)
        if daily.definition != expected or daily.definition_hash != fingerprint(expected):
            raise ValueError("信用每日商品或累计准入来源被改变")
        previous_at = daily.created_at
        for row in (r for r in ordered if r.period == daily.period):
            sequence += 1
            offer = next((r for r in expected["goods"] if r["goodId"] == row.good_id), None)
            if (row.sequence != sequence or row.good_id in purchased or offer is None
                    or type(row.purchased_at) is not int or not previous_at <= row.purchased_at <= account.last_at
                    or period(row.purchased_at) != daily.period or type(row.amount) is not int
                    or row.amount != offer["price"] or spent + row.amount > 2_000_000_000):
                raise ValueError("信用购买商品、日期或消费不匹配")
            definition = _purchase(source, owner, daily, offer, sequence, spent)
            if row.definition != definition or row.definition_hash != fingerprint(definition):
                raise ValueError("信用购买来源被改变")
            purchased[row.good_id] = offer["key"]
            spent += row.amount
            previous_at = row.purchased_at
            expected_counters.add((row.good_id, row.period, 1))
            if offer["contract"]:
                key = offer["item"]["id"]
                char_counts[key] = char_counts.get(key, 0) + 1
        last = daily.definition
    if (sequence != len(ordered) or type(account.spent) is not int or account.spent != spent
            or expected_counters != {(r.offer_id, r.period, r.bought) for r in nonzero}):
        raise ValueError("信用累计消费、购买缓存或历史不完整")
    return {"account": account, "spent": spent, "purchased": purchased, "charPurchase": char_counts,
            "last": last, "sequence": sequence}


def _book(ctx):
    source = catalog(ctx.data)
    try:
        return _audit(ctx.data, source, uid(ctx), ctx.session.get(m.SocialShopAccount, ctx.account_id),
            ctx.rows(m.SocialShopDay), ctx.rows(m.SocialShopPurchase),
            [r for r in ctx.rows(m.ShopState) if r.shop_id == "SOCIAL"])
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        raise DomainError("SOCIAL_SHOP_STATE_INVALID", "信用商店历史无法验证，未修改保存", 503) from error


def _current(ctx):
    source = catalog(ctx.data)
    if source is None or ctx.now < source.valid_from:
        raise DomainError("SOCIAL_SHOP_NOT_READY", "请准备匹配版本和时期的信用商品目录", 503)
    book, owner, target = _book(ctx), uid(ctx), period(ctx.now)
    account = book["account"]
    if account and ctx.now < account.last_at:
        raise DomainError("SOCIAL_SHOP_CLOCK_REWIND", "信用商品历史不能因时间回退重新生成", 409)
    if account is None:
        account = m.SocialShopAccount(account_id=ctx.account_id, uid=owner, definition=source.model_dump(),
            catalog_hash=source.hash, initialized_at=ctx.now, last_at=ctx.now, last_period=target, spent=0)
        ctx.session.add(account)
        book["account"] = account
    daily = ctx.session.get(m.SocialShopDay, (ctx.account_id, target))
    if daily is None:
        value = _daily(ctx.data, source, owner, target, ctx.now, book["spent"], book["last"], book["purchased"])
        daily = m.SocialShopDay(account_id=ctx.account_id, period=target, created_at=ctx.now,
                              definition=value, definition_hash=fingerprint(value))
        ctx.session.add(daily)
        ctx.emit("SocialShopRefreshed", period=target, catalog_hash=source.hash)
    account.last_at, account.last_period = ctx.now, target
    ctx.session.flush()
    return source, book, daily


def list_goods(ctx):
    source, book, daily = _current(ctx)
    char_counts = {c.character_id: book["charPurchase"].get(c.character_id, 0)
                   for g in source.groups for c in g.contracts}
    return {"goodList": [{k: copy.deepcopy(v) for k, v in r.items() if k not in {"key", "contract"}}
                         for r in daily.definition["goods"]],
            "charPurchase": char_counts, "costSocialPoint": book["spent"],
            "creditGroup": daily.definition["credit_group"]}


def buy(ctx, good_id, count):
    if type(count) is not int or count != 1:
        raise DomainError("INVALID_PURCHASE_COUNT", "信用商品每格只能购买一次", 409)
    source, book, daily = _current(ctx)
    offer = next((r for r in daily.definition["goods"] if r["goodId"] == good_id), None)
    if offer is None:
        raise DomainError("SOCIAL_GOOD_UNAVAILABLE", "此信用商品不在今日已发放库存中", 409)
    if good_id in book["purchased"]:
        raise DomainError("GOOD_SOLD_OUT", "此信用商品已购买", 409)
    check_bans(ctx, good_id)
    if book["spent"] + offer["price"] > 2_000_000_000:
        raise DomainError("SHOP_SPEND_LIMIT", "信用累计消费超出范围", 409)
    ctx.consume([{"id": "SOCIAL_PT", "count": offer["price"]}])
    items = ctx.rewards([offer["item"]])
    value = _purchase(source, uid(ctx), daily, offer, book["sequence"] + 1, book["spent"])
    ctx.session.add(m.SocialShopPurchase(account_id=ctx.account_id, good_id=good_id, period=daily.period,
        sequence=book["sequence"] + 1, purchased_at=ctx.now, amount=offer["price"],
        definition=value, definition_hash=fingerprint(value)))
    counter = ctx.session.get(m.ShopState, (ctx.account_id, "SOCIAL", good_id, daily.period))
    if counter is None:
        counter = m.ShopState(account_id=ctx.account_id, shop_id="SOCIAL", offer_id=good_id, period=daily.period, bought=0)
        ctx.session.add(counter)
    counter.bought = 1
    book["account"].spent += offer["price"]
    ctx.session.add(m.PurchaseHistory(account_id=ctx.account_id, shop_id="SOCIAL", offer_id=good_id,
        count=1, cost={"items": [{"id": "SOCIAL_PT", "count": offer["price"]}], "period": daily.period},
        purchased_at=ctx.now))
    ctx.emit("SocialShopPurchased", good_id=good_id, period=daily.period, amount=offer["price"])
    return {"items": items}


def project(ctx, *, at=None):
    if catalog(ctx.data) is None:
        return None
    book = _book(ctx)
    target = period(ctx.now if at is None else at)
    daily = ctx.session.get(m.SocialShopDay, (ctx.account_id, target))
    return {"info": [{"id": r["goodId"], "count": 1} for r in daily.definition["goods"]
                     if r["goodId"] in book["purchased"]]} if daily else {"info": []}


def purchase_limits(ctx, requested):
    if catalog(ctx.data) is None or "SOCIAL" not in requested:
        return {}, set()
    _book(ctx)
    current = ctx.session.get(m.SocialShopDay, (ctx.account_id, period(ctx.now)))
    active = {r["goodId"] for r in current.definition["goods"]} if current else set()
    known = {r["goodId"] for daily in ctx.rows(m.SocialShopDay) for r in daily.definition["goods"]}
    ids = set(requested["SOCIAL"]) & known
    return {key: int(key in active) for key in ids}, {("SOCIAL", key) for key in ids}


def preflight(data, path):
    source = catalog(data) if data else None
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not TABLES & tables:
            from terralocal.server.persistence.migrations import revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            if version and revision_at_least(version[0], "0061_social_shop"):
                raise ValueError("信用商店版本声明缺少来源表")
            if source and "shop_states" in tables and db.execute(
                    "SELECT 1 FROM shop_states WHERE shop_id='SOCIAL' AND bought!=0 LIMIT 1").fetchone():
                raise ValueError("旧信用购买缺少明确消费来源，不能直接启用新供给")
            return
        if not TABLES <= tables:
            raise ValueError("信用商店来源表不完整")

        def rows(table, fields=()):
            for raw in db.execute('SELECT * FROM "' + table + '"'):
                values = dict(raw)
                for key in fields:
                    values[key] = json.loads(values[key])
                yield SimpleNamespace(**values)

        accounts = {r.account_id: r for r in rows("social_shop_accounts", ("definition",))}
        days = list(rows("social_shop_days", ("definition",)))
        purchases = list(rows("social_shop_purchases", ("definition",)))
        if ({r.account_id for r in [*days, *purchases]} - set(accounts)):
            raise ValueError("信用商店历史缺少账号来源")
        counters = [r for r in rows("shop_states") if r.shop_id == "SOCIAL"]
        owners = {r["id"]: r["uid"] for r in db.execute("SELECT id,uid FROM accounts")}
        if set(accounts) - set(owners):
            raise ValueError("信用商店账号身份缺失")
        keys = set(accounts) | ({r.account_id for r in counters} if source else set())
        if keys - set(owners):
            raise ValueError("信用购买缓存缺少账号身份")
        for key in keys:
            _audit(data, source, owners[key], accounts.get(key), [r for r in days if r.account_id == key],
                [r for r in purchases if r.account_id == key], [r for r in counters if r.account_id == key])
