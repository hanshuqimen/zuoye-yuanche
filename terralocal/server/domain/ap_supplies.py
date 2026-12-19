"""Dispatch the existing native use request by the witnessed instance owner."""

from sqlalchemy import select

from terralocal.server.domain import activity_supplies, mail_supplies, periodic_rewards
from terralocal.server.persistence import models as m


def reconcile(ctx):
    activity_changed = activity_supplies.reconcile(ctx)
    mail_changed = mail_supplies.reconcile(ctx)
    periodic_changed = periodic_rewards.reconcile_supplies(ctx)
    return activity_changed or mail_changed or periodic_changed


def use(ctx, item_id, instance_id, count):
    periodic_source = ctx.session.get(m.PeriodicSupplyGrant, instance_id)
    if periodic_source is not None and periodic_source.account_id == ctx.account_id:
        return periodic_rewards.use_supply(ctx, item_id, instance_id, count)
    source = ctx.session.scalar(select(m.MailSupplyGrant).where(
        m.MailSupplyGrant.account_id == ctx.account_id, m.MailSupplyGrant.consumable_id == instance_id))
    handler = mail_supplies.use if source is not None else activity_supplies.use
    return handler(ctx, item_id, instance_id, count)
