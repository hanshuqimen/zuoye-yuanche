"""Expiring LIMITED contracts, projected as native consumable lots.

Lot key 1 is a stable local identifier, not an inferred official instance ID.
The matching exchange schedule binds expiry; conversion is recorded once.
"""

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

POLICY = "local-limited-contract-v1"
LIMIT = 2_000_000_000


def rules(data):
    if data is None or "gacha_table" not in data.manifest["tables"]:
        return {}
    result = {}
    for pool in data.headhunting.pools.values():
        if pool["rule_type"] != "LIMITED":
            continue
        coin = pool["limited"]["coin"]
        if coin in result:
            raise DomainError("LIMITED_CONTRACT_STATE", "限定契约重复绑定卡池", 503)
        result[coin] = pool
    return result


def validate(ctx):
    catalog = rules(ctx.data)
    lots = {r.item_id: r for r in ctx.rows(m.LimitedContract)}
    balances = {r.item_id: r for r in ctx.rows(m.Currency)
                if ctx.data.item(r.item_id)["itemType"] == "LMTGS_COIN"}
    for coin, balance in balances.items():
        if balance.balance and coin not in lots:
            raise DomainError("LIMITED_CONTRACT_STATE", "旧契约余额缺少到期来源，不能自动补造", 503)
    for coin, row in lots.items():
        pool, balance = catalog.get(coin), balances.get(coin)
        if (pool is None or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or row.rules_hash != pool["hash"] or row.expires_at != pool["limited"]["coin_end"]
                or type(row.created_at) is not int
                or not pool["limited"]["coin_start"] <= row.created_at <= row.expires_at
                or any(type(n) is not int or not 0 <= n <= LIMIT for n in (row.credited, row.spent, row.converted))
                or row.spent + row.converted > row.credited or balance is None
                or type(balance.balance) is not int or balance.balance != row.credited - row.spent - row.converted
                or row.converted_at is None and row.converted != 0
                or row.converted_at is not None and (type(row.converted_at) is not int
                    or not row.expires_at < row.converted_at <= MAX_TIMESTAMP or balance.balance != 0)):
            raise DomainError("LIMITED_CONTRACT_STATE", "限定契约来源、余额或到期记录不一致", 503)
    return lots


def change(ctx, coin, amount):
    if type(amount) is not int:
        raise DomainError("INVALID_COST", "限定契约变动必须为整数")
    catalog = rules(ctx.data)
    pool = catalog.get(coin)
    if pool is None:
        raise DomainError("LIMITED_CONTRACT_UNAVAILABLE", "此契约没有匹配的具体卡池和兑换期", 501)
    cfg = pool["limited"]
    lots = validate(ctx)
    row = lots.get(coin)
    if not cfg["coin_start"] <= ctx.now <= cfg["coin_end"] or row is not None and row.converted_at is not None:
        raise DomainError("LIMITED_CONTRACT_EXPIRED", "此契约尚未开放或已结束兑换", 409)
    balance = ctx.session.get(m.Currency, (ctx.account_id, coin))
    old = balance.balance if balance else 0
    if old + amount < 0:
        raise DomainError("INSUFFICIENT_ITEM", "寻访数据契约不足")
    if old + amount > LIMIT or row is not None and row.credited + max(amount, 0) > LIMIT:
        raise DomainError("INVENTORY_LIMIT", "寻访数据契约数量超出范围")
    if row is None:
        row = m.LimitedContract(account_id=ctx.account_id, item_id=coin, gamedata_hash=ctx.data.manifest["hash"],
            rules_hash=pool["hash"], policy=POLICY, expires_at=cfg["coin_end"], created_at=ctx.now,
            credited=0, spent=0, converted=0)
        ctx.session.add(row)
    if balance is None:
        balance = m.Currency(account_id=ctx.account_id, item_id=coin, balance=0)
        ctx.session.add(balance)
    balance.balance = old + amount
    row.credited += max(amount, 0)
    row.spent += max(-amount, 0)
    ctx.session.flush()


def snapshot(ctx):
    lots = validate(ctx)
    return {coin: {"1": {"ts": row.expires_at, "count": row.credited - row.spent - row.converted}}
            for coin, row in lots.items()}


def reconcile(ctx):
    """Run in the caller's transaction; inventory overflow rolls back conversion."""
    changed = False
    catalog = rules(ctx.data)
    for coin, row in validate(ctx).items():
        if row.converted_at is not None or ctx.now <= row.expires_at:
            continue
        count = row.credited - row.spent
        if ctx.data.item("EPGS_COIN")["itemType"] != "EPGS_COIN":
            raise DomainError("LIMITED_CONTRACT_STATE", "寻访参数模型定义不匹配", 503)
        ratio = catalog[coin]["limited"]["conversion_ratio"]
        ctx.change_item("EPGS_COIN", count * ratio)
        ctx.session.get(m.Currency, (ctx.account_id, coin)).balance = 0
        row.converted, row.converted_at = count, ctx.now
        ctx.emit("LimitedContractConverted", item_id=coin, count=count, models=count * ratio, policy=POLICY)
        changed = True
    ctx.session.flush()
    return changed
