"""Owned mailbox lifecycle and immutable receipts shared by local/native routes."""

import sqlite3
from contextlib import closing
from copy import deepcopy

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS as VOUCHERS
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "local-mail-lifecycle-v1"
TABLE = "mail_lifecycle_states"
# Local sender text never establishes official delivery or a system category.
PERSON, SYSTEM, SURVEY = 0, 1, 2
UNSUPPORTED = {"PLAYER_AVATAR", "HOME_BACKGROUND", "NAME_CARD_SKIN", "ITEM_PACK"}
EVENTS = {"MailReceived": "received_at", "MailRemoved": "removed_at", "MailExpired": "expired_at"}


def invalid():
    raise DomainError("MAIL_STATE", "邮件定义、领取或删除来源不一致，请保留存档", 503)


def rewards(ctx, row):
    if type(row.rewards) is not list or len(row.rewards) > 1000:
        invalid()
    result = []
    for item in row.rewards:
        if (type(item) is not dict or not {"id", "count"} <= set(item) <= {"id", "type", "count"}
                or type(item["id"]) is not str or not 1 <= len(item["id"]) <= 96
                or type(item["count"]) is not int or not 1 <= item["count"] <= 2_000_000_000):
            invalid()
        try:
            kind = ctx.data.item(item["id"])["itemType"]
        except (DomainError, KeyError, TypeError):
            invalid()
        if "type" in item and item["type"] != kind:
            invalid()
        result.append({"id": item["id"], "type": kind, "count": item["count"]})
    return result


def definition(ctx, row, kind):
    if (type(row.created_at) is not int or not 0 <= row.created_at <= MAX_TIMESTAMP
            or row.expires_at is not None and (type(row.expires_at) is not int
                or not row.created_at < row.expires_at <= MAX_TIMESTAMP)
            or type(row.title) is not str or not 1 <= len(row.title) <= 256
            or type(row.body) is not str or type(row.sender) is not str or len(row.sender) > 64):
        invalid()
    return {"policy": POLICY, "mailId": row.id, "accountId": row.account_id, "type": kind,
            "subject": row.title, "content": row.body, "sender": row.sender,
            "createdAt": row.created_at, "expiresAt": row.expires_at, "rewards": rewards(ctx, row)}


def validate(ctx, *, include_campaigns=True, include_attachments=True, include_collections=True, include_supplies=True):
    entries = {r.id: r for r in ctx.rows(m.Mail)}
    states = {r.mail_id: r for r in ctx.rows(m.NativeMailState)}
    events = list(ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS))))
    observed = set()
    for event in events:
        if type(event.payload) is not dict or event.payload.get("policy") != POLICY:
            invalid()
        key = event.payload.get("mail_id")
        state = states.get(key) if type(key) is int else None
        witness = (key, event.event_type)
        if (state is None or witness in observed
                or getattr(state, EVENTS[event.event_type]) != event.occurred_at):
            invalid()
        observed.add(witness)
    credited = {}
    for key, state in states.items():
        row = entries.get(key)
        if row is None or state.from_type not in {PERSON, SYSTEM}:
            invalid()
        expected = definition(ctx, row, state.from_type)
        if (state.gamedata_hash != ctx.data.manifest["hash"] or state.policy != POLICY
                or not same_json_value(state.definition, expected) or state.rules_hash != fingerprint(expected)
                or type(state.legacy_claimed) is not bool
                or any(at is not None and (type(at) is not int or not 0 <= at <= MAX_TIMESTAMP)
                       for at in (state.received_at, state.removed_at, state.expired_at))):
            invalid()
        if state.received_at is not None:
            if (state.legacy_claimed or not row.claimed or not row.read or state.received_at < row.created_at
                    or row.expires_at is not None and state.received_at >= row.expires_at):
                invalid()
            for item in expected["rewards"]:
                if item["type"] in VOUCHERS:
                    credited[item["id"]] = credited.get(item["id"], 0) + item["count"]
        elif bool(row.claimed) != state.legacy_claimed:
            invalid()
        if state.removed_at is not None and (not row.claimed or state.removed_at < row.created_at
                or state.received_at is not None and state.removed_at < state.received_at):
            invalid()
        if state.expired_at is not None and (row.expires_at is None or state.expired_at < row.expires_at):
            invalid()
        if any(getattr(state, field) is not None and (key, name) not in observed for name, field in EVENTS.items()):
            invalid()
    if credited:
        for claim in ctx.rows(m.ActivityRewardClaim):
            for item in claim.rewards:
                if item["type"] in VOUCHERS:
                    credited[item["id"]] = credited.get(item["id"], 0) + item["count"]
        for item, count in credited.items():
            source = ctx.session.get(m.TimedGachaVoucher, (ctx.account_id, item))
            if source is None or type(source.credited) is not int or source.credited < count:
                invalid()
    if include_campaigns:
        from terralocal.server.domain.mail_campaigns import validate as validate_campaigns

        validate_campaigns(ctx, entries, states)
    if include_attachments:
        from terralocal.server.domain.mail_attachments import validate as validate_attachments

        validate_attachments(ctx, entries, states)
    if include_collections:
        from terralocal.server.domain.mail_collection import validate as validate_collections

        validate_collections(ctx, entries, states)
    if include_supplies:
        from terralocal.server.domain.mail_supplies import validate as validate_supplies

        validate_supplies(ctx, entries, states)
    return entries, states


def record(ctx, row, *, kind=PERSON):
    state = ctx.session.get(m.NativeMailState, row.id)
    if state is None:
        source = definition(ctx, row, kind)
        state = m.NativeMailState(mail_id=row.id, account_id=ctx.account_id,
            gamedata_hash=ctx.data.manifest["hash"], policy=POLICY, rules_hash=fingerprint(source),
            definition=deepcopy(source), from_type=kind, legacy_claimed=bool(row.claimed))
        ctx.session.add(state)
        ctx.session.flush()
    return state


def visible(ctx, row, state=None):
    return (row.created_at <= ctx.now and (row.expires_at is None or ctx.now < row.expires_at)
            and (state is None or state.removed_at is None and state.expired_at is None))


def reconcile(ctx):
    entries, states = validate(ctx)
    from terralocal.server.domain.mail_campaigns import deliver

    changed = deliver(ctx)
    if changed:
        entries, states = validate(ctx)
    from terralocal.server.domain.mail_collection import reconcile as reconcile_collections

    if reconcile_collections(ctx):
        changed = True
        entries, states = validate(ctx)
    for key, row in entries.items():
        state = states.get(key)
        if (row.expires_at is not None and row.expires_at <= ctx.now
                and (state is None or state.expired_at is None and state.removed_at is None)):
            state = record(ctx, row)
            state.expired_at = ctx.now
            ctx.emit("MailExpired", mail_id=key, policy=POLICY)
            changed = True
    ctx.session.flush()
    return changed


def has_unread(ctx):
    entries, states = validate(ctx)
    return any(not row.read and visible(ctx, row, states.get(key)) for key, row in entries.items())


def list_mail(ctx: Context) -> list[dict]:
    entries, states = validate(ctx)
    return [{"id": row.id, "title": row.title, "body": row.body, "sender": row.sender,
             "rewards": row.rewards, "createdAt": row.created_at, "expiresAt": row.expires_at,
             "read": row.read, "claimed": row.claimed} for key, row in entries.items()
            if visible(ctx, row, states.get(key))]


def inspect_mail(ctx):
    entries, states = validate(ctx)
    attachments = {r.mail_id: r for r in ctx.rows(m.MailAttachmentGrant)}
    return [{"id": row.id, "title": row.title, "rewards": row.rewards, "claimed": row.claimed,
             "createdAt": row.created_at, "expiresAt": row.expires_at,
             "receivedAt": states[row.id].received_at if row.id in states else None,
             "removedAt": states[row.id].removed_at if row.id in states else None,
             "expiredAt": states[row.id].expired_at if row.id in states else None,
             "attachmentPolicy": attachments[row.id].policy if row.id in attachments else None,
             "legacyAttachmentResultUnknown": bool(row.id in attachments and attachments[row.id].legacy),
             "restoredAp": attachments[row.id].ap_amount if row.id in attachments and not attachments[row.id].legacy else None}
            for row in entries.values()]


def meta(ctx):
    entries, states = validate(ctx)
    result = []
    for row in sorted(entries.values(), key=lambda r: (r.created_at, r.id), reverse=True):
        state = states.get(row.id)
        if visible(ctx, row, state):
            definition(ctx, row, state.from_type if state else PERSON)
            result.append({"mailId": row.id, "surveyMailId": "", "state": int(row.claimed),
                           "createTime": row.created_at, "hasItem": int(bool(row.rewards)),
                           "type": state.from_type if state else PERSON})
    return {"result": result}


def selected(ctx, groups):
    entries, states = validate(ctx)
    found, seen = [], set()
    for kind, ids in groups.items():
        for key in ids:
            if key in seen:
                raise DomainError("MAIL_TYPE_CONFLICT", "同一邮件不能同时属于两个分类")
            row, state = entries.get(key), states.get(key)
            if row is None or (state.from_type if state else PERSON) != kind:
                raise DomainError("UNKNOWN_MAIL", "邮件不存在或不属于此账号及分类", 404)
            found.append((row, state))
            seen.add(key)
    return found


def mailbox(ctx, groups):
    result = []
    collections = {r.mail_id: r.collection_id for r in ctx.rows(m.MailCollectionLink)}
    for row, state in selected(ctx, groups):
        if not visible(ctx, row, state):
            raise DomainError("MAIL_UNAVAILABLE", "邮件尚未投递、已经过期或已经删除", 409)
        kind = state.from_type if state else PERSON
        result.append({"mailId": row.id, "type": kind, "uid": ctx.session.get(m.Account, ctx.account_id).uid,
            "items": rewards(ctx, row), "from": row.sender, "subject": row.title, "content": row.body,
            "createAt": row.created_at, "expireAt": row.expires_at if row.expires_at is not None else MAX_TIMESTAMP,
            "receiveAt": state.received_at if state and state.received_at is not None else 0,
            "state": int(row.claimed), "style": {"route": 0, "banner": ""}, "collectionId": collections.get(row.id, "")})
    return {"mailList": result, "surveyMailList": []}


def receive(ctx, groups):
    claimed, items = [], []
    chosen = selected(ctx, groups)
    deliveries = {r.mail_id: r.delivered_at for r in ctx.rows(m.MailCampaignDelivery)}
    for row, state in chosen:
        if not visible(ctx, row, state):
            raise DomainError("MAIL_UNAVAILABLE", "邮件尚未投递、已经过期或已经删除", 409)
        if row.claimed:
            continue
        if ctx.now < deliveries.get(row.id, row.created_at):
            raise DomainError("MAIL_CLOCK_BEFORE_DELIVERY", "当前时间早于已记录的邮件投递时间", 409)
        grants = rewards(ctx, row)
        if any(i["type"] in UNSUPPORTED for i in grants):
            raise NotImplementedFeature("此邮件奖励需要独立拥有或有期限物品来源")
        state = record(ctx, row)
        from terralocal.server.domain.mail_attachments import grant as grant_attachments

        grant_attachments(ctx, row, state)
        from terralocal.server.domain.mail_supplies import grant as grant_supplies

        grant_supplies(ctx, row)
        for item in grants:
            items.extend([item] if item["type"] in {"AP_ITEM", "AP_SUPPLY"} else ctx.rewards([item]))
        row.read, row.claimed = True, True
        state.received_at = ctx.now
        claimed.append(row.id)
        ctx.emit("MailReceived", mail_id=row.id, policy=POLICY)
        from terralocal.server.domain.mail_collection import on_received

        on_received(ctx, row)
    ctx.session.flush()
    return {"items": items, "claimed": claimed}


def claim(ctx: Context, mail_ids: list[int]) -> dict:
    entries, states = validate(ctx)
    groups = {PERSON: [], SYSTEM: []}
    for key in dict.fromkeys(mail_ids):
        row, state = entries.get(key), states.get(key)
        if row is None:
            raise DomainError("UNKNOWN_MAIL", "邮件不存在", 404)
        if row.expires_at is not None and row.expires_at <= ctx.now:
            raise DomainError("MAIL_EXPIRED", "邮件已过期")
        groups[state.from_type if state else PERSON].append(key)
    result = receive(ctx, groups)
    return {"rewards": result["items"], "claimed": result["claimed"]}


def remove(ctx, groups):
    for row, state in selected(ctx, groups):
        if not row.claimed:
            raise DomainError("MAIL_NOT_RECEIVED", "请先领取邮件中的物品", 409)
        if ctx.now < row.created_at or state and state.received_at is not None and ctx.now < state.received_at:
            raise DomainError("MAIL_CLOCK_BEFORE_RECEIPT", "当前时间早于邮件投递或领取时间", 409)
        if state is not None and state.removed_at is not None:
            continue
        state = record(ctx, row)
        state.removed_at = ctx.now
        ctx.emit("MailRemoved", mail_id=row.id, policy=POLICY)
    ctx.session.flush()
    return {}


def preflight(data, path):
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import MAIL_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        event_table = m.DomainEvent.__tablename__
        recorded = event_table in tables and db.execute(
            f"SELECT 1 FROM {event_table} WHERE event_type IN ('MailReceived','MailRemoved','MailExpired') LIMIT 1").fetchone()
        if TABLE not in tables:
            if recorded or version and revision_at_least(version[0], MAIL_REVISION):
                raise ValueError("邮件存档缺少领取和删除来源表，不能补空")
            return
        if not db.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone() and not recorded:
            return
        if data is None or db.execute(f"PRAGMA foreign_key_check({TABLE})").fetchone():
            raise ValueError("邮件存档缺少匹配数据或邮件来源")
    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate(Context(session, data, owner), include_campaigns="mail_campaign_deliveries" in tables,
                         include_attachments="mail_attachment_grants" in tables,
                         include_collections={"mail_collection_links", "mail_collection_unlocks"} <= tables,
                         include_supplies="mail_supply_grants" in tables)
    except (DomainError, KeyError, TypeError, ValueError, SQLAlchemyError) as error:
        raise ValueError("邮件存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
