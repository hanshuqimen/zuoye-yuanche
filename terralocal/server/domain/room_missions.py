"""Derive room predicates from validated, completed native construction versions."""

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.room_missions import rule
from terralocal.server.persistence import models as m


def value(ctx, definition, *, auxiliary=None):
    parsed = rule(definition)
    auxiliary = {} if auxiliary is None else auxiliary
    if "mission_rooms" not in auxiliary:
        from terralocal.server.domain import building_construction as construction

        state, _, _, current = construction.history(ctx)
        # A save without an adopted native base is not an authoritative empty
        # base and cannot inherit a successful predicate from legacy defaults.
        auxiliary["mission_rooms"] = None if state is None else list(current.values())
    rooms = auxiliary["mission_rooms"]
    if rooms is None:
        return None
    return sum(room.state == "COMPLETED" and room.room_id == parsed["room_id"]
        and room.level >= parsed["minimum_level"] for room in rooms)


def reconcile(ctx):
    source = getattr(ctx.data, "room_mission_catalog", None)
    if source is None or not source.rules:
        return False
    from terralocal.server.domain.missions import _group, _prerequisites

    table = ctx.data.table("mission_table")
    saved = {row.mission_id: row for row in ctx.rows(m.MissionProgress) if row.period == "permanent"}
    changed, auxiliary = False, {}
    for ident in source.rules:
        definition = table["missions"][ident]
        if definition["type"] == "GUIDE":
            continue  # GUIDE allocation and stage/group filtering remain in guide_missions.
        try:
            _prerequisites(ctx, table, definition, _group(table, definition), permanent=saved)
        except DomainError as error:
            if error.code == "MISSION_LOCKED":
                continue
            raise
        row = saved.get(ident)
        if row is None:
            row = m.MissionProgress(account_id=ctx.account_id, mission_id=ident, period="permanent", progress=0, claimed=False)
            ctx.session.add(row)
            saved[ident] = row
            changed = True
        if type(row.progress) is not int or not 0 <= row.progress <= 2_000_000_000:
            raise DomainError("MISSION_ROOM_STATE_INVALID", "房间任务的保存进度无效", 503)
        if row.claimed:
            continue
        observed = value(ctx, definition, auxiliary=auxiliary)
        if observed is not None and observed > row.progress:
            row.progress = observed
            changed = True
    ctx.session.flush()
    return changed
