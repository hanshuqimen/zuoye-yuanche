"""Natural mailbox delivery, separately witnessed from attachment receipt."""

import sqlite3
from contextlib import closing
from copy import deepcopy

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.mail_campaigns import POLICY, envelope
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

TABLE = "mail_campaign_deliveries"
EVENT = "MailCampaignDelivered"


def rules(data):
    return data.mail_campaigns if data is not None else {}


def invalid():
    raise DomainError("MAIL_CAMPAIGN_STATE", "活动邮件投递来源、资格或信封不一致，请保留存档", 503)


def witness(source, slot, mail_id):
    return {"value": 1, "policy": POLICY, "source": source, "slot": slot, "mail_id": mail_id}


def creation_cutoff(rule, slot):
    cutoff = rule.get("cohort_before", rule["slots"][slot-1])
    if type(cutoff) is not int or not 0 <= cutoff <= MAX_TIMESTAMP:
        invalid()
    return cutoff


def validate(ctx, entries, states):
    catalog = rules(ctx.data)
    deliveries = {(row.source_id, row.slot): row for row in ctx.rows(m.MailCampaignDelivery)}
    account = ctx.session.get(m.Account, ctx.account_id)
    for key, row in deliveries.items():
        rule = catalog.get(row.source_id)
        if (rule is None or type(row.slot) is not int or not 1 <= row.slot <= len(rule["slots"])
                or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or row.rules_hash != rule["hash"] or not same_json_value(row.definition, rule["binding"])
                or type(row.account_created_at) is not int or row.account_created_at != account.created_at
                or not 0 <= row.account_created_at < creation_cutoff(rule, row.slot)
                or type(row.delivered_at) is not int
                or not rule["slots"][row.slot-1] <= row.delivered_at < rule["expires"]):
            invalid()
        message, state = entries.get(row.mail_id), states.get(row.mail_id)
        if (message is None or state is None or state.from_type != 0 or state.legacy_claimed
                or state.received_at is not None and state.received_at < row.delivered_at
                or any(not same_json_value(getattr(message, name), value)
                       for name, value in envelope(rule, row.slot).items())):
            invalid()
    observed = set()
    for event in ctx.session.scalars(select(m.DomainEvent).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT)):
        payload = event.payload
        if type(payload) is not dict:
            invalid()
        key = (payload.get("source"), payload.get("slot"))
        if type(key[0]) is not str or type(key[1]) is not int:
            invalid()
        row = deliveries.get(key)
        if (row is None or key in observed or row.delivered_at != event.occurred_at
                or not same_json_value(payload, witness(row.source_id, row.slot, row.mail_id))):
            invalid()
        observed.add(key)
    if observed != set(deliveries):
        invalid()
    return deliveries


def deliver(ctx):
    if ctx.local_session is None or ctx.local_session.kind != "game":
        return False
    if ctx.local_session.account_id != ctx.account_id:
        invalid()
    from terralocal.server.domain.mail import record

    existing = {(r.source_id, r.slot) for r in ctx.rows(m.MailCampaignDelivery)}
    account = ctx.session.get(m.Account, ctx.account_id)
    if type(account.created_at) is not int or not 0 <= account.created_at <= MAX_TIMESTAMP:
        invalid()
    changed = False
    for source_id, rule in sorted(rules(ctx.data).items()):
        if not rule["slots"][0] <= ctx.now < rule["expires"]:
            continue
        for slot, at in enumerate(rule["slots"], 1):
            if (source_id, slot) in existing or at > ctx.now or account.created_at >= creation_cutoff(rule, slot):
                continue
            if rule.get("archive_id"):
                prepared = next((r for r in ctx.rows(m.MailCollectionLink) if r.collection_id == rule["archive_id"]), None)
                if prepared is not None:
                    if prepared.origin != "GM_STATIC":
                        invalid()
                    continue  # Explicit GM preparation must not create a second paid envelope.
            message = m.Mail(account_id=ctx.account_id, **envelope(rule, slot))
            ctx.session.add(message)
            ctx.session.flush()
            record(ctx, message)
            ctx.session.add(m.MailCampaignDelivery(account_id=ctx.account_id, source_id=source_id,
                slot=slot, mail_id=message.id, policy=POLICY, gamedata_hash=ctx.data.manifest["hash"],
                rules_hash=rule["hash"], definition=deepcopy(rule["binding"]),
                account_created_at=account.created_at, delivered_at=ctx.now))
            ctx.emit(EVENT, **witness(source_id, slot, message.id))
            changed = True
    ctx.session.flush()
    return changed


def preflight(data, path):
    rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import MAIL_CAMPAIGN_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        recorded = "domain_events" in tables and db.execute(
            "SELECT 1 FROM domain_events WHERE event_type=? LIMIT 1", (EVENT,)).fetchone()
        if TABLE not in tables:
            if recorded or version and revision_at_least(version[0], MAIL_CAMPAIGN_REVISION):
                raise ValueError("活动邮件投递来源表缺失，不能补空")
            return
        saved = db.execute(f"SELECT 1 FROM {TABLE} LIMIT 1").fetchone()
        if not saved and not recorded:
            return
        if data is None or "mail_lifecycle_states" not in tables or db.execute(f"PRAGMA foreign_key_check({TABLE})").fetchone():
            raise ValueError("活动邮件缺少匹配数据或完整来源")
    from terralocal.server.domain.context import Context
    from terralocal.server.domain.mail import validate as validate_mail

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate_mail(Context(session, data, owner), include_attachments="mail_attachment_grants" in tables,
                              include_collections={"mail_collection_links", "mail_collection_unlocks"} <= tables,
                              include_supplies="mail_supply_grants" in tables)
    except (DomainError, KeyError, TypeError, ValueError, SQLAlchemyError) as error:
        raise ValueError("活动邮件存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
