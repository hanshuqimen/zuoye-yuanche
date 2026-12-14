"""Stamped envelopes, durable collection ownership and proven campaign backfill."""

import sqlite3
from contextlib import closing
from copy import deepcopy

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.mail_collection import (
    POLICY,
    STAMPED_CAMPAIGNS,
    campaign_definition,
    static_campaign_archive,
    wire,
)
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

TABLES = {"mail_collection_links", "mail_collection_unlocks"}
LINKED, UNLOCKED = "MailCollectionLinked", "MailCollectionUnlocked"


def rules(data):
    return data.mail_collections if data is not None else None


def require_open(ctx):
    catalog = rules(ctx.data)
    if catalog is None:
        raise NotImplementedFeature("此数据尚未导入邮件收藏目录")
    if ctx.now < catalog["opens"]:
        raise DomainError("MAIL_COLLECTION_NOT_OPEN", "邮件夹功能尚未开放", 409)
    return catalog


def invalid():
    raise DomainError("MAIL_COLLECTION_STATE", "盖戳信封、领取或收藏来源不一致，请保留存档", 503)


def witness(name, link):
    return {"value": 1, "policy": POLICY, "mail_id": link.mail_id,
            "collection_id": link.collection_id, "operation": name}


def entry_for_link(ctx, link):
    catalog = rules(ctx.data)
    if catalog is None:
        invalid()
    if link.origin == "GM_STATIC":
        if link.source_id is not None or link.slot is not None:
            invalid()
        definition = catalog["entries"].get(link.collection_id)
    elif link.origin == "CAMPAIGN":
        rule = ctx.data.mail_campaigns.get(link.source_id)
        if (type(link.slot) is not int or link.source_id not in STAMPED_CAMPAIGNS
                and static_campaign_archive(ctx.data, rule) is None):
            invalid()
        delivery = ctx.session.get(m.MailCampaignDelivery, (ctx.account_id, link.source_id, link.slot))
        if (delivery is None or rule is None or delivery.mail_id != link.mail_id
                or not 1 <= link.slot <= len(rule["slots"]) or link.linked_at < delivery.delivered_at):
            invalid()
        definition = campaign_definition(ctx.data, rule, link.slot)
    else:
        invalid()
    if definition is None or definition["data"]["id"] != link.collection_id:
        invalid()
    return definition


def binding(ctx, row, definition, origin, source_id, slot):
    from terralocal.server.domain.mail import definition as mail_definition

    return {"policy": POLICY, "origin": origin, "source_id": source_id, "slot": slot,
            "archive": deepcopy(definition["binding"]), "mail": mail_definition(ctx, row, 0)}


def validate(ctx, entries, states):
    links = {r.mail_id: r for r in ctx.rows(m.MailCollectionLink)}
    owned = {r.collection_id: r for r in ctx.rows(m.MailCollectionUnlock)}
    identifiers = set()
    for key, link in links.items():
        row, state = entries.get(key), states.get(key)
        if (row is None or state is None or state.from_type != 0 or link.policy != POLICY
                or link.gamedata_hash != ctx.data.manifest["hash"]
                or type(link.linked_at) is not int or not row.created_at <= link.linked_at <= MAX_TIMESTAMP
                or link.collection_id in identifiers):
            invalid()
        definition = entry_for_link(ctx, link)
        archive = definition["data"]
        expected = binding(ctx, row, definition, link.origin, link.source_id, link.slot)
        if (link.linked_at < rules(ctx.data)["opens"] or link.rules_hash != fingerprint(expected)
                or not same_json_value(link.definition, expected)
                or row.title != archive["title"] or row.body != archive["content"] or row.sender != archive["senderId"]
                or not same_json_value(expected["mail"]["rewards"], archive["rewardList"])):
            invalid()
        identifiers.add(link.collection_id)
        unlock = owned.get(link.collection_id)
        if row.claimed:
            if (unlock is None or unlock.mail_id != key or unlock.policy != POLICY
                    or unlock.link_hash != link.rules_hash or type(unlock.unlocked_at) is not int
                    or not link.linked_at <= unlock.unlocked_at <= MAX_TIMESTAMP
                    or state.received_at is None or unlock.unlocked_at < state.received_at):
                invalid()
        elif unlock is not None:
            invalid()
    if set(owned) != {link.collection_id for key, link in links.items() if entries[key].claimed}:
        invalid()
    seen = set()
    for event in ctx.session.scalars(select(m.DomainEvent).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_((LINKED, UNLOCKED)))):
        if type(event.payload) is not dict or type(event.payload.get("mail_id")) is not int:
            invalid()
        link = links.get(event.payload["mail_id"])
        key = (event.event_type, event.payload["mail_id"])
        if link is None or key in seen or not same_json_value(event.payload, witness(event.event_type, link)):
            invalid()
        at = link.linked_at if event.event_type == LINKED else (
            owned[link.collection_id].unlocked_at if link.collection_id in owned else None)
        if at is None or event.occurred_at != at:
            invalid()
        seen.add(key)
    expected_events = {(LINKED, key) for key in links} | {
        (UNLOCKED, key) for key, link in links.items() if link.collection_id in owned}
    if seen != expected_events:
        invalid()
    return links, owned


def add_link(ctx, row, definition, origin, *, source_id=None, slot=None):
    from terralocal.server.domain.mail import record

    record(ctx, row)
    source = binding(ctx, row, definition, origin, source_id, slot)
    link = m.MailCollectionLink(mail_id=row.id, account_id=ctx.account_id,
        collection_id=definition["data"]["id"], origin=origin, source_id=source_id, slot=slot,
        policy=POLICY, gamedata_hash=ctx.data.manifest["hash"], rules_hash=fingerprint(source),
        definition=source, linked_at=ctx.now)
    ctx.session.add(link)
    ctx.emit(LINKED, **witness(LINKED, link))
    ctx.session.flush()
    return link


def on_received(ctx, row):
    link = ctx.session.get(m.MailCollectionLink, row.id)
    if link is None or ctx.session.get(m.MailCollectionUnlock, (ctx.account_id, link.collection_id)) is not None:
        return False
    ctx.session.add(m.MailCollectionUnlock(account_id=ctx.account_id, collection_id=link.collection_id,
        mail_id=row.id, policy=POLICY, link_hash=link.rules_hash, unlocked_at=ctx.now))
    ctx.emit(UNLOCKED, **witness(UNLOCKED, link))
    ctx.session.flush()
    return True


def reconcile(ctx):
    catalog = rules(ctx.data)
    if (catalog is None or ctx.now < catalog["opens"] or ctx.local_session is None
            or ctx.local_session.kind != "game"):
        return False
    if ctx.local_session.account_id != ctx.account_id:
        invalid()
    changed = False
    for delivery in ctx.rows(m.MailCampaignDelivery):
        rule = ctx.data.mail_campaigns.get(delivery.source_id)
        if (delivery.source_id not in STAMPED_CAMPAIGNS and static_campaign_archive(ctx.data, rule) is None
                or delivery.delivered_at > ctx.now):
            continue
        row = ctx.session.get(m.Mail, delivery.mail_id)
        state = ctx.session.get(m.NativeMailState, row.id)
        if state is None or state.received_at is not None and state.received_at > ctx.now:
            continue
        if ctx.session.get(m.MailCollectionLink, row.id) is None:
            definition = campaign_definition(ctx.data, ctx.data.mail_campaigns[delivery.source_id], delivery.slot)
            add_link(ctx, row, definition, "CAMPAIGN", source_id=delivery.source_id, slot=delivery.slot)
            changed = True
            if row.claimed:
                on_received(ctx, row)
    return changed


def send_static(ctx, collection_id, lifetime):
    catalog = require_open(ctx)
    from terralocal.server.domain.mail import validate as validate_mail

    validate_mail(ctx)
    definition = catalog["entries"].get(collection_id)
    if definition is None:
        raise DomainError("UNKNOWN_MAIL_COLLECTION", "收藏条目不在当前目录", 404)
    if type(lifetime) is not int or not 1 <= lifetime <= 31*86400 or ctx.now+lifetime > MAX_TIMESTAMP:
        raise DomainError("INVALID_MAIL_LIFETIME", "本地重发邮件有效期应为1秒至31天")
    if not definition["claimable"]:
        raise NotImplementedFeature("此收藏邮件附件尚缺已实现的明确来源")
    supply = ctx.data.mail_supply_sources.get(collection_id)
    if supply is not None and not supply["scheduled_at"] <= ctx.now <= supply["supply_expires_at"]:
        raise DomainError("COLLECTION_SUPPLY_UNAVAILABLE", "这项理智药尚未发放或已经过期", 409)
    if any(r.collection_id == collection_id for r in ctx.rows(m.MailCollectionLink)):
        raise DomainError("COLLECTION_MAIL_ALREADY_SENT", "本账号已经准备过这项盖戳邮件", 409)
    archive = definition["data"]
    expires = min(ctx.now+lifetime, supply["supply_expires_at"]+1) if supply is not None else ctx.now+lifetime
    message = m.Mail(account_id=ctx.account_id, title=archive["title"], body=archive["content"],
        sender=archive["senderId"], rewards=deepcopy(archive["rewardList"]), created_at=ctx.now,
        expires_at=expires)
    ctx.session.add(message)
    ctx.session.flush()
    add_link(ctx, message, definition, "GM_STATIC")
    return {"mailId": message.id, "collectionId": collection_id}


def snapshot(ctx):
    require_open(ctx)
    from terralocal.server.domain.mail import validate as validate_mail

    entries, states = validate_mail(ctx)
    links, owned = validate(ctx, entries, states)
    selected = sorted((links[r.mail_id] for r in owned.values()), key=lambda r: r.collection_id)
    return {"unlockIdList": [r.collection_id for r in selected],
            "extraData": [wire(entry_for_link(ctx, r)["data"]) for r in selected
                          if r.origin == "CAMPAIGN" and r.collection_id not in rules(ctx.data)["entries"]]}


def inspect(ctx):
    from terralocal.server.domain.mail import validate as validate_mail

    validate_mail(ctx)
    catalog = rules(ctx.data)
    if catalog is None:
        return {"available": False, "opensAt": None, "owned": []}
    return {"available": True, "opensAt": catalog["opens"], "owned": [
        {"id": row.collection_id, "mailId": row.mail_id, "unlockedAt": row.unlocked_at}
        for row in ctx.rows(m.MailCollectionUnlock)]}


def preflight(data, path):
    rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import MAIL_COLLECTION_REVISION, revision_at_least

    url = path.resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        recorded = "domain_events" in tables and db.execute(
            "SELECT 1 FROM domain_events WHERE event_type IN (?,?) LIMIT 1", (LINKED, UNLOCKED)).fetchone()
        for model in (m.MailCollectionLink, m.MailCollectionUnlock):
            name = model.__tablename__
            if name in tables and {r[1] for r in db.execute(f"PRAGMA table_info({name})")} != set(model.__table__.columns.keys()):
                raise ValueError("邮件收藏来源表结构不兼容")
        saved = any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in TABLES & tables)
        if TABLES-tables:
            if recorded or saved or version and revision_at_least(version[0], MAIL_COLLECTION_REVISION):
                raise ValueError("邮件收藏来源表缺失，不能补空")
            return
        if not saved and not recorded:
            return
        if data is None or any(db.execute(f"PRAGMA foreign_key_check({name})").fetchone() for name in TABLES):
            raise ValueError("邮件收藏缺少匹配数据或完整引用")
    from terralocal.server.domain.context import Context
    from terralocal.server.domain.mail import validate as validate_mail

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate_mail(Context(session, data, owner), include_supplies="mail_supply_grants" in tables)
    except (DomainError, KeyError, TypeError, ValueError, SQLAlchemyError) as error:
        raise ValueError("邮件收藏存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
