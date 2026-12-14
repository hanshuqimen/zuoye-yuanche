"""Activity AP supplies retain separate instances and conserved source counts."""

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

LIMIT = 2_000_000_000


def invalid():
    raise DomainError("ACTIVITY_SUPPLY_STATE", "活动理智药的实例、期限或来源数量不一致，请保留存档", 503)


def validate(ctx, claims=None):
    if claims is None:
        from terralocal.server.domain.activity_rewards import validate as validate_rewards

        validate_rewards(ctx)
        return {r.consumable_id: r for r in ctx.rows(m.ActivityRewardSupply)}
    sources = {r.consumable_id: r for r in ctx.rows(m.ActivityRewardSupply)}
    expected = {}
    for claim in claims.values():
        for item in claim.rewards:
            if item["type"] == "AP_SUPPLY":
                key = (claim.activity_id, claim.claim_key, item["id"])
                expected[key] = expected.get(key, 0) + item["count"]
    observed = set()
    for ident, source in sources.items():
        key = (source.activity_id, source.claim_key, source.item_id)
        claim = claims.get(key[:2])
        lot = ctx.session.get(m.Consumable, ident)
        definition = ctx.data.checkin_activities.get(source.activity_id)
        if (key not in expected or source.credited != expected[key] or claim is None or definition is None
                or lot is None or lot.account_id != ctx.account_id or lot.item_id != source.item_id
                or lot.expires_at != definition["ap_expiry"].get(source.item_id)
                or any(type(n) is not int or not 0 <= n <= LIMIT for n in
                       (source.credited, source.spent, source.expired, lot.count))
                or source.spent + source.expired > source.credited
                or lot.count != source.credited - source.spent - source.expired
                or source.expired_at is None and source.expired != 0
                or source.expired_at is not None and (type(source.expired_at) is not int
                    or not lot.expires_at < source.expired_at <= MAX_TIMESTAMP or lot.count != 0)):
            invalid()
        observed.add(key)
    if set(expected) != observed:
        invalid()
    return sources


def grant(ctx, claim, item, count, expiry):
    if ctx.now > expiry:
        raise DomainError("ACTIVITY_SUPPLY_EXPIRED", "这项签到理智药已过期", 409)
    lot = m.Consumable(account_id=ctx.account_id, item_id=item, count=count, expires_at=expiry)
    ctx.session.add(lot)
    ctx.session.flush()
    ctx.session.add(m.ActivityRewardSupply(account_id=ctx.account_id, activity_id=claim.activity_id,
        claim_key=claim.claim_key, item_id=item, consumable_id=lot.id, credited=count, spent=0, expired=0))
    ctx.session.flush()


def snapshot(ctx):
    result = {}
    for ident, source in validate(ctx).items():
        lot = ctx.session.get(m.Consumable, ident)
        result.setdefault(source.item_id, {})[str(ident)] = {"ts": lot.expires_at, "count": lot.count}
    return result


def reconcile(ctx):
    changed = False
    for ident, source in validate(ctx).items():
        lot = ctx.session.get(m.Consumable, ident)
        if source.expired_at is not None or ctx.now <= lot.expires_at:
            continue
        source.expired, source.expired_at = lot.count, ctx.now
        lot.count = 0
        ctx.emit("ActivitySupplyExpired", item_id=source.item_id, inst_id=ident, count=source.expired)
        changed = True
    ctx.session.flush()
    return changed


def use(ctx, item_id, instance_id, count):
    source = validate(ctx).get(instance_id)
    if source is None or source.item_id != item_id:
        raise DomainError("UNKNOWN_ACTIVITY_SUPPLY", "此账号不拥有匹配的活动理智药实例", 404)
    lot = ctx.session.get(m.Consumable, instance_id)
    if source.expired_at is not None or ctx.now > lot.expires_at:
        raise DomainError("ACTIVITY_SUPPLY_EXPIRED", "此理智药已经过期", 409)
    claim = ctx.session.get(m.ActivityRewardClaim, (ctx.account_id, source.activity_id, source.claim_key))
    if ctx.now < claim.claimed_at:
        raise DomainError("ACTIVITY_SUPPLY_BEFORE_RECEIPT", "当前时间早于这份理智药的领取时间", 409)
    if type(count) is not int or not 1 <= count <= lot.count:
        raise DomainError("INSUFFICIENT_ITEM", "活动理智药数量不足")
    definition = ctx.data.checkin_activities[source.activity_id]
    sanity = ctx.sanity()
    amount = definition["ap_values"][item_id] * count
    if sanity.current + amount > LIMIT:
        raise DomainError("SANITY_LIMIT", "恢复后的理智超出范围")
    source.spent += count
    lot.count -= count
    sanity.current += amount
    sanity.last_recovery_at = max(sanity.last_recovery_at, ctx.now)
    ctx.emit("ActivitySupplyUsed", item_id=item_id, inst_id=instance_id, count=count, ap=amount)
    return {"items": []}
