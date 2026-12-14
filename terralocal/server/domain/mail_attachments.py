"""Claimed attachment provenance, immediate AP recovery and honest legacy markers."""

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

POLICY, LEGACY = "mail-attachment-grant-v1", "mail-attachment-legacy-v1"
TABLE, EVENT, LIMIT = "mail_attachment_grants", "MailInstantApRecovered", 2_000_000_000
FIELDS = ("id", "account_id", "title", "body", "sender", "rewards", "created_at", "expires_at")


def legacy_definition(values):
    return {"policy": LEGACY, "mail": {key: deepcopy(values[key]) for key in FIELDS}}


def rules(data):
    return data.instant_ap_items if data is not None else {}


def invalid():
    raise DomainError("MAIL_ATTACHMENT_STATE", "邮件附件领取来源或即时理智记录不一致，请保留存档", 503)


def expected(ctx, row, state, *, claiming=False):
    from terralocal.server.domain.mail import definition

    message = definition(ctx, row, state.from_type)
    counts = {}
    for item in message["rewards"]:
        if item["type"] == "AP_ITEM":
            counts[item["id"]] = counts.get(item["id"], 0) + item["count"]
    catalog, sources, total = rules(ctx.data), {}, 0
    for item, count in counts.items():
        rule = catalog.get(item)
        if rule is None:
            if claiming:
                raise NotImplementedFeature("此即时理智附件缺少已匹配数值或尚未实装")
            invalid()
        total += rule["ap"] * count
        if not 1 <= count <= LIMIT or total > LIMIT:
            if claiming:
                raise DomainError("SANITY_LIMIT", "附件恢复理智超出范围")
            invalid()
        sources[item] = {"count": count, "rule": deepcopy(rule["binding"])}
    binding = {"policy": POLICY, "mail": message, "instant_ap": sources}
    return binding, total


def witness(mail_id, amount):
    return {"value": 1, "policy": POLICY, "mail_id": mail_id, "ap": amount}


def validate(ctx, entries, states):
    sources = {r.mail_id: r for r in ctx.rows(m.MailAttachmentGrant)}
    if set(sources) != {key for key, row in entries.items() if row.claimed}:
        invalid()
    for key, source in sources.items():
        row = entries[key]
        if type(source.legacy) is not bool:
            invalid()
        if source.legacy:
            binding = legacy_definition({name: getattr(row, name) for name in FIELDS})
            if (source.policy != LEGACY or source.gamedata_hash is not None or source.granted_at is not None
                    or source.ap_amount != 0 or source.ap_before is not None or source.ap_after is not None):
                invalid()
        else:
            state = states.get(key)
            if state is None or state.legacy_claimed:
                invalid()
            binding, amount = expected(ctx, row, state)
            if (source.policy != POLICY or source.gamedata_hash != ctx.data.manifest["hash"]
                    or type(source.granted_at) is not int or source.granted_at != state.received_at
                    or type(source.ap_amount) is not int or source.ap_amount != amount
                    or not 0 <= source.granted_at <= MAX_TIMESTAMP):
                invalid()
            if amount:
                if (type(source.ap_before) is not int or type(source.ap_after) is not int
                        or not 0 <= source.ap_before < source.ap_after <= LIMIT
                        or source.ap_after-source.ap_before != amount):
                    invalid()
            elif source.ap_before is not None or source.ap_after is not None:
                invalid()
        if (not same_json_value(source.definition, binding) or source.rules_hash != fingerprint(binding)):
            invalid()
    observed = set()
    for event in ctx.session.scalars(select(m.DomainEvent).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT)):
        if type(event.payload) is not dict or type(event.payload.get("mail_id")) is not int:
            invalid()
        key = event.payload["mail_id"]
        source = sources.get(key)
        if (source is None or source.legacy or not source.ap_amount or key in observed
                or source.granted_at != event.occurred_at
                or not same_json_value(event.payload, witness(key, source.ap_amount))):
            invalid()
        observed.add(key)
    if observed != {key for key, source in sources.items() if source.ap_amount}:
        invalid()


def grant(ctx, row, state):
    binding, amount = expected(ctx, row, state, claiming=True)
    before, after = None, None
    if amount:
        sanity = ctx.sanity()
        if sanity.current + amount > LIMIT:
            raise DomainError("SANITY_LIMIT", "恢复后的理智超出范围")
        before, after = sanity.current, sanity.current + amount
        sanity.current = after
        sanity.last_recovery_at = max(sanity.last_recovery_at, ctx.now)
        ctx.emit(EVENT, **witness(row.id, amount))
    ctx.session.add(m.MailAttachmentGrant(mail_id=row.id, account_id=ctx.account_id, policy=POLICY,
        legacy=False, gamedata_hash=ctx.data.manifest["hash"], rules_hash=fingerprint(binding),
        definition=binding, granted_at=ctx.now, ap_amount=amount, ap_before=before, ap_after=after))


def preflight(data, path):
    rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import MAIL_ATTACHMENT_REVISION, revision_at_least

    url = path.resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        recorded = "domain_events" in tables and db.execute(
            "SELECT 1 FROM domain_events WHERE event_type=? LIMIT 1", (EVENT,)).fetchone()
        if TABLE not in tables:
            if recorded or version and revision_at_least(version[0], MAIL_ATTACHMENT_REVISION):
                raise ValueError("邮件附件领取来源表缺失，不能补空")
            return
        if not db.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone() and not recorded:
            if "mails" not in tables or not db.execute("SELECT 1 FROM mails WHERE claimed=1 LIMIT 1").fetchone():
                return
        if data is None or db.execute(f"PRAGMA foreign_key_check({TABLE})").fetchone():
            raise ValueError("邮件附件来源缺少匹配数据或完整引用")
    from terralocal.server.domain.context import Context
    from terralocal.server.domain.mail import validate as validate_mail

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate_mail(Context(session, data, owner),
                              include_collections={"mail_collection_links", "mail_collection_unlocks"} <= tables,
                              include_supplies="mail_supply_grants" in tables)
    except (DomainError, KeyError, TypeError, ValueError, SQLAlchemyError) as error:
        raise ValueError("邮件附件存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
