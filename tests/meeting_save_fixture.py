"""Original prepared clue inputs; no claim of natural daily/search eligibility."""
from meeting_fixture import tables
from natural_building_fixture import command, start

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain.building_meeting_inventory import Clue
from terralocal.server.persistence import models as m


def make_runtime(tmp_path, values=None):
    runtime = start(tmp_path, tables() if values is None else values)

    def prepare(ctx):
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), {
            'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
            'function_c': {'room_id': 'MEETING', 'level': 1}},
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason='Original prepared meeting QA baseline, not a natural unlock playthrough')
    command(runtime, prepare)
    return runtime


def clue(runtime, ident='daily-a', *, account=1, origin='DAILY', record='AUTH_A2', created_at=None,
         expires_at=None, uid=None, source_ref=None, chars=()):
    def build(ctx):
        rules, identity = meeting.source(ctx.data)
        at = ctx.now if created_at is None else created_at
        owner = ctx.session.get(m.Account, account)
        actor = int(owner.uid) if uid is None else uid
        if origin == 'GIFT' and uid is None:
            actor = 10000001 if actor != 10000001 else 10000002
        expiry = at + 3600 if origin == 'GIFT' and expires_at is None else expires_at
        return Clue(rules, identity, ident, record, origin, source_ref or 'original-source-' + ident,
            actor, '0042', 'Original clue QA', chars, at, expiry)
    return command(runtime, build, account)


def offer(runtime, *items, account=1):
    return command(runtime, lambda ctx: meeting.prepare(ctx, list(items),
        reason='Explicit original clue grants for transaction QA; not natural eligibility'), account)
