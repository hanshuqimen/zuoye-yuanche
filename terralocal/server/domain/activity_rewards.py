"""Shared immutable activity reward provenance; ownership is never an item count."""

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS
from terralocal.server.persistence import models as m


def invalid():
    raise DomainError("ACTIVITY_REWARD_STATE", "活动奖励及其独立拥有或物品来源不一致，请保留存档", 503)


def validate(ctx, *, include_checkin=True, include_cosmetics=True):
    from terralocal.server.domain import (
        activity_checkin,
        activity_cosmetics,
        activity_login,
        activity_supplies,
    )
    from terralocal.server.gamedata.activity_cosmetics import KINDS as COSMETIC_KINDS

    states = activity_checkin.validate_states(ctx) if include_checkin else {}
    claims = {(r.activity_id, r.claim_key): r for r in ctx.rows(m.ActivityRewardClaim)}
    owned, credited = activity_login.owned_avatars(ctx), {}
    for row in claims.values():
        if row.activity_type == "LOGIN_ONLY":
            definition = activity_login.validate_claim(ctx, row)
        elif row.activity_type == "CHECKIN_ONLY" and include_checkin:
            definition = activity_checkin.validate_claim(ctx, row, claims, states)
        else:
            invalid()
        for item in row.rewards:
            if item["type"] in COSMETIC_KINDS and not include_cosmetics:
                invalid()
            if item["type"] == "PLAYER_AVATAR":
                if item["id"] not in owned or row.claimed_at < definition["avatar_starts"][item["id"]]:
                    invalid()
            elif item["type"] in KINDS:
                credited[item["id"]] = credited.get(item["id"], 0) + item["count"]
            elif item["type"] == "CHAR_SKIN" and ctx.session.get(m.OwnedSkin, (ctx.account_id, item["id"])) is None:
                invalid()
            elif item["type"] == "CHAR" and not any(r.char_id == item["id"] for r in ctx.rows(m.Operator)):
                invalid()
    for item, count in credited.items():
        source = ctx.session.get(m.TimedGachaVoucher, (ctx.account_id, item))
        if source is None or type(source.credited) is not int or source.credited < count:
            invalid()
    for row in ctx.rows(m.ActivityRewardAvatar):
        claim = claims.get((row.source_activity_id, row.source_claim_key))
        if (claim is None or row.obtained_at != claim.claimed_at
                or {"id": row.avatar_id, "type": "PLAYER_AVATAR", "count": 1} not in claim.rewards):
            invalid()
    if include_checkin:
        activity_supplies.validate(ctx, claims)
    if include_cosmetics:
        activity_cosmetics.validate(ctx, claims)
    return claims


def grant(ctx, claim, definition):
    from terralocal.server.domain import activity_cosmetics, activity_itempacks
    from terralocal.server.domain.activity_login import owned_avatars
    from terralocal.server.domain.activity_supplies import grant as grant_supply

    owned, items, supplies = owned_avatars(ctx), [], {}
    for item in claim.rewards:
        if item["type"] in {"HOME_BACKGROUND", "NAME_CARD_SKIN"}:
            items.append(activity_cosmetics.grant(ctx, claim, item))
        elif item["type"] == "ITEM_PACK" and claim.policy == activity_itempacks.POLICY:
            items.extend(activity_itempacks.grant(ctx, claim, item))
        elif item["type"] == "PLAYER_AVATAR":
            if ctx.now < definition["avatar_starts"][item["id"]]:
                raise DomainError("ACTIVITY_AVATAR_NOT_OPEN", "活动头像尚未开放", 409)
            if item["id"] not in owned:
                ctx.session.add(m.ActivityRewardAvatar(account_id=ctx.account_id, avatar_id=item["id"],
                    source_activity_id=claim.activity_id, source_claim_key=claim.claim_key, obtained_at=ctx.now))
                owned.add(item["id"])
            items.append(dict(item))
        elif item["type"] == "AP_SUPPLY":
            supplies[item["id"]] = supplies.get(item["id"], 0) + item["count"]
            items.append(dict(item))
        else:
            items.extend(ctx.rewards([item]))
    for item, count in supplies.items():
        grant_supply(ctx, claim, item, count, definition["ap_expiry"][item])
    return items
