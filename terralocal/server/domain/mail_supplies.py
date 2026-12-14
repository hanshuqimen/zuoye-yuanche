"""Versioned mail AP instances with conserved grants, use and expiry witnesses."""

import sqlite3
from contextlib import closing
from copy import deepcopy

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY, TABLE, LIMIT = "mail-ap-supply-grant-v1", "mail_supply_grants", 2_000_000_000
GRANTED, USED, EXPIRED = "MailSupplyGranted", "MailSupplyUsed", "MailSupplyExpired"
EVENTS = (GRANTED, USED, EXPIRED)


def invalid():
    raise DomainError("MAIL_SUPPLY_STATE", "邮件药品的领取、实例、期限或来源数量不一致，请保留存档", 503)


def rules(data):
    return data.mail_supply_sources if data is not None else {}


def rewards(ctx, row):
    from terralocal.server.domain.mail import rewards as mail_rewards

    return mail_rewards(ctx, row)


def source_definition(ctx, row, *, claiming=False):
    link = ctx.session.get(m.MailCollectionLink, row.id)
    rule = rules(ctx.data).get(link.collection_id) if link is not None and link.account_id == ctx.account_id else None
    if rule is None:
        if claiming:
            raise NotImplementedFeature("此理智药邮件缺少已匹配的投递和具体期限来源")
        invalid()
    if not same_json_value(rule["binding"]["archive"]["rewardList"], rewards(ctx, row)):
        invalid()
    binding = {"policy": POLICY, "account_id": ctx.account_id, "mail_id": row.id,
        "link_hash": link.rules_hash, "source_rule": deepcopy(rule["binding"])}
    return rule, binding


def witness(event, source, count, **extra):
    return {"value": 1, "policy": POLICY, "mail_id": source.mail_id, "item_id": source.item_id,
            "inst_id": source.consumable_id, "count": count, "operation": event, **extra}


def validate(ctx, entries=None, states=None):
    if entries is None:
        from terralocal.server.domain.mail import validate as validate_mail

        validate_mail(ctx)
        return {r.consumable_id: r for r in ctx.rows(m.MailSupplyGrant)}
    sources = {(r.mail_id, r.item_id): r for r in ctx.rows(m.MailSupplyGrant)}
    expected = {}
    for key, row in entries.items():
        if not row.claimed:
            continue
        header = ctx.session.get(m.MailAttachmentGrant, key)
        if header is None:
            invalid()
        if header.legacy:
            continue  # Unknown old attachment results never authorize a new instance.
        for reward in rewards(ctx, row):
            if reward.get("type") == "AP_SUPPLY":
                target = (key, reward["id"])
                expected[target] = expected.get(target, 0)+reward["count"]
    if set(sources) != set(expected):
        invalid()
    by_instance, definitions = {}, {}
    for key, source in sources.items():
        row, state = entries.get(source.mail_id), states.get(source.mail_id)
        if row is None or state is None:
            invalid()
        rule, binding = source_definition(ctx, row)
        lot = ctx.session.get(m.Consumable, source.consumable_id)
        link = ctx.session.get(m.MailCollectionLink, row.id)
        if (source.policy != POLICY or source.gamedata_hash != ctx.data.manifest["hash"]
                or source.item_id != rule["item_id"] or not same_json_value(source.definition, binding)
                or source.rules_hash != fingerprint(binding) or lot is None or lot.account_id != ctx.account_id
                or lot.item_id != source.item_id or lot.expires_at != rule["supply_expires_at"]
                or ctx.session.scalar(select(m.ActivityRewardSupply.consumable_id).where(
                    m.ActivityRewardSupply.consumable_id == source.consumable_id)) is not None
                or source.consumable_id in by_instance
                or type(source.granted_at) is not int or source.granted_at != state.received_at
                or not max(link.linked_at, rule["scheduled_at"]) <= source.granted_at <= rule["supply_expires_at"]
                or any(type(n) is not int or not 0 <= n <= LIMIT for n in
                       (source.credited, source.spent, source.expired, lot.count))
                or source.credited != expected[key] or source.credited < 1
                or lot.count != source.credited-source.spent-source.expired
                or source.expired_at is None and source.expired != 0
                or source.expired_at is not None and (type(source.expired_at) is not int
                    or not lot.expires_at < source.expired_at <= MAX_TIMESTAMP or lot.count != 0)):
            invalid()
        by_instance[source.consumable_id], definitions[source.consumable_id] = source, rule
    totals = {ident: {GRANTED: 0, USED: 0, EXPIRED: 0, "grant_events": 0, "expiry_events": 0} for ident in by_instance}
    for event in ctx.session.scalars(select(m.DomainEvent).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS))):
        payload = event.payload
        if (type(payload) is not dict or type(payload.get("inst_id")) is not int
                or type(payload.get("count")) is not int or not 0 <= payload["count"] <= LIMIT):
            invalid()
        source = by_instance.get(payload["inst_id"])
        if source is None or type(event.occurred_at) is not int:
            invalid()
        rule, count = definitions[source.consumable_id], payload["count"]
        extra = {}
        if event.event_type == GRANTED:
            extra = {"expires_at": rule["supply_expires_at"]}
            if count != source.credited or event.occurred_at != source.granted_at:
                invalid()
            totals[source.consumable_id]["grant_events"] += 1
        elif event.event_type == USED:
            if (count < 1 or not source.granted_at <= event.occurred_at <= rule["supply_expires_at"]
                    or any(type(payload.get(k)) is not int for k in ("ap", "before_ap", "after_ap", "recovery_anchor"))
                    or not 0 <= payload["before_ap"] < payload["after_ap"] <= LIMIT
                    or payload["after_ap"]-payload["before_ap"] != rule["ap"]*count
                    or payload["ap"] != rule["ap"]*count
                    or not event.occurred_at <= payload["recovery_anchor"] <= MAX_TIMESTAMP):
                invalid()
            extra = {k: payload[k] for k in ("ap", "before_ap", "after_ap", "recovery_anchor")}
        else:
            if source.expired_at is None or event.occurred_at != source.expired_at or count != source.expired:
                invalid()
            totals[source.consumable_id]["expiry_events"] += 1
        if not same_json_value(payload, witness(event.event_type, source, count, **extra)):
            invalid()
        totals[source.consumable_id][event.event_type] += count
    for ident, source in by_instance.items():
        total = totals[ident]
        if (total[GRANTED] != source.credited or total[USED] != source.spent or total[EXPIRED] != source.expired
                or total["grant_events"] != 1 or total["expiry_events"] != int(source.expired_at is not None)):
            invalid()
    return by_instance


def grant(ctx, row):
    grants = rewards(ctx, row)
    if not any(r["type"] == "AP_SUPPLY" for r in grants):
        return
    rule, binding = source_definition(ctx, row, claiming=True)
    link = ctx.session.get(m.MailCollectionLink, row.id)
    if ctx.now < max(rule["scheduled_at"], link.linked_at):
        raise DomainError("MAIL_SUPPLY_BEFORE_RECEIPT", "当前时间早于这份药品的可领取时间", 409)
    if ctx.now > rule["supply_expires_at"]:
        raise DomainError("MAIL_SUPPLY_EXPIRED", "这份邮件理智药已经过期", 409)
    count = sum(r["count"] for r in grants if r["type"] == "AP_SUPPLY")
    lot = m.Consumable(account_id=ctx.account_id, item_id=rule["item_id"], count=count, expires_at=rule["supply_expires_at"])
    ctx.session.add(lot)
    ctx.session.flush()
    if lot.id > 2**31-1:
        raise DomainError("CONSUMABLE_INSTANCE_LIMIT", "药品实例数量超过原版请求可表示范围", 503)
    source = m.MailSupplyGrant(mail_id=row.id, item_id=rule["item_id"], account_id=ctx.account_id,
        consumable_id=lot.id, policy=POLICY, gamedata_hash=ctx.data.manifest["hash"], rules_hash=fingerprint(binding),
        definition=binding, granted_at=ctx.now, credited=count, spent=0, expired=0)
    ctx.session.add(source)
    ctx.emit(GRANTED, **witness(GRANTED, source, count, expires_at=lot.expires_at))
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
        ctx.emit(EXPIRED, **witness(EXPIRED, source, source.expired))
        changed = True
    ctx.session.flush()
    return changed


def use(ctx, item_id, instance_id, count):
    source = validate(ctx).get(instance_id)
    if source is None or source.item_id != item_id:
        raise DomainError("UNKNOWN_MAIL_SUPPLY", "此账号不拥有匹配的邮件理智药实例", 404)
    rule = rules(ctx.data)[ctx.session.get(m.MailCollectionLink, source.mail_id).collection_id]
    lot = ctx.session.get(m.Consumable, instance_id)
    if source.expired_at is not None or ctx.now > lot.expires_at:
        raise DomainError("MAIL_SUPPLY_EXPIRED", "这份邮件理智药已经过期", 409)
    if ctx.now < source.granted_at:
        raise DomainError("MAIL_SUPPLY_BEFORE_RECEIPT", "当前时间早于这份药品的领取时间", 409)
    if type(count) is not int or not 1 <= count <= lot.count:
        raise DomainError("INSUFFICIENT_ITEM", "邮件理智药数量不足")
    sanity, amount = ctx.sanity(), rule["ap"]*count
    if sanity.current+amount > LIMIT:
        raise DomainError("SANITY_LIMIT", "恢复后的理智超出范围")
    before = sanity.current
    source.spent += count
    lot.count -= count
    sanity.current += amount
    sanity.last_recovery_at = max(sanity.last_recovery_at, ctx.now)
    ctx.emit(USED, **witness(USED, source, count, ap=amount, before_ap=before,
        after_ap=sanity.current, recovery_anchor=sanity.last_recovery_at))
    return {"items": []}


def inspect(ctx):
    return [{"mailId": r.mail_id, "itemId": r.item_id, "instId": ident, "credited": r.credited,
        "spent": r.spent, "expired": r.expired, "grantedAt": r.granted_at,
        "expiresAt": ctx.session.get(m.Consumable, ident).expires_at,
        "count": ctx.session.get(m.Consumable, ident).count} for ident, r in validate(ctx).items()]


def preflight(data, path):
    rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import MAIL_SUPPLY_REVISION, revision_at_least

    url = path.resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        recorded = "domain_events" in tables and db.execute(
            "SELECT 1 FROM domain_events WHERE event_type IN (?,?,?) LIMIT 1", EVENTS).fetchone()
        if TABLE not in tables:
            if recorded or version and revision_at_least(version[0], MAIL_SUPPLY_REVISION):
                raise ValueError("邮件药品来源表缺失，不能补空")
            return
        if {r[1] for r in db.execute(f"PRAGMA table_info({TABLE})")} != set(m.MailSupplyGrant.__table__.columns.keys()):
            raise ValueError("邮件药品来源表结构不兼容")
        if not db.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone() and not recorded:
            return
        if data is None or db.execute(f"PRAGMA foreign_key_check({TABLE})").fetchone():
            raise ValueError("邮件药品缺少完整实例或账号引用")
    from terralocal.server.domain.context import Context
    from terralocal.server.domain.mail import validate as validate_mail

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate_mail(Context(session, data, owner))
    except (DomainError, KeyError, TypeError, ValueError, SQLAlchemyError) as error:
        raise ValueError("邮件理智药存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
