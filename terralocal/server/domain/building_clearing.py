"""Append-only slot clearing, immutable prices and exact drone grants."""
import uuid

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

CLEARED = "BuildingSlotCleared"


def _payload(row):
    return {"clearing_id": row.id, "slot_id": row.slot_id, "sequence": row.sequence,
        "after_version_sequence": row.after_version_sequence, "automatic_version_id": row.automatic_version_id,
        "definition_hash": row.definition_hash}


def _source(data):
    result = getattr(data, "building_access_catalog", None)
    if result is None:
        raise DomainError("BUILDING_CLEARING_UNAVAILABLE", "当前数据没有匹配的清理连通目录", 501)
    return result


def definition(data, slot_id, cleared, current, *, sequence, after_version_sequence, automatic_version_id):
    from terralocal.server.domain import building_construction as construction

    source, access = construction._source(data), _source(data)
    control = current.get(source.control_slot_id)
    if control is None or control.room_id != "CONTROL":
        raise DomainError("BUILDING_CLEARING_ROOT_REQUIRED", "清理路径缺少已建立的控制中枢", 409)
    access.authorize(slot_id, cleared, control.level)
    price = source.clean(slot_id, cleared)
    kind = access.automatic_kind(slot_id)
    automatic = None
    if kind is not None:
        construction._uuid(automatic_version_id)
        automatic = construction._definition(source, slot_id, kind, 1, current, None, automatic=True)
    elif automatic_version_id is not None:
        raise construction._bad()
    return {"schema": "building-slot-clearing-v1", "slot_id": slot_id, "sequence": sequence,
        "after_version_sequence": after_version_sequence, "access_catalog_hash": access.hash,
        "price": price, "control_version_id": control.id, "cleared_before": sorted(cleared),
        "capacity_before": source.capacity(cleared), "capacity_after": source.capacity([*cleared, slot_id]),
        "labor_grant": price["capacity_added"], "automatic_version_id": automatic_version_id,
        "automatic_room": automatic}


def clear(ctx, slot_id):
    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_power_ledger as power_ledger

    source, state, slots, versions, current = construction._account(ctx)
    prior = ctx.rows(m.BuildingSlotClearing)
    automatic_id = str(uuid.uuid4()) if _source(ctx.data).automatic_kind(slot_id) is not None else None
    quote = definition(ctx.data, slot_id, [row.slot_id for row in slots], current,
        sequence=len(prior) + 1, after_version_sequence=len(versions), automatic_version_id=automatic_id)
    power_change = power_ledger.prepare_change(ctx)
    value, progress = construction._advance(state.labor_value, state.labor_progress,
        ctx.now - state.last_observed_at, quote["capacity_before"], source.labor_recover_time)
    if value < quote["price"]["labor"]:
        raise DomainError("BUILDING_LABOR_REQUIRED", "可用无人机不足以清理", 409)
    ctx.consume(quote["price"]["items"])
    row = m.BuildingSlotClearing(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=state.uid,
        data_hash=state.data_hash, sequence=len(prior) + 1, slot_id=slot_id,
        after_version_sequence=len(versions), automatic_version_id=automatic_id, cleared_at=ctx.now,
        definition=quote, definition_hash=fingerprint(quote))
    row.event_id = construction._emit(ctx, CLEARED, **_payload(row))
    if automatic_id is not None:
        phase = quote["automatic_room"]
        version = m.BuildingRoomVersion(id=automatic_id, account_id=ctx.account_id, uid=state.uid,
            data_hash=state.data_hash, sequence=len(versions) + 1, slot_id=slot_id, room_id=phase["room_id"],
            level=1, previous_id=None, origin="BUILD", started_at=ctx.now, due_at=ctx.now,
            completed_at=ctx.now, state="COMPLETED", definition=phase, definition_hash=fingerprint(phase))
        version.start_event_id = construction._emit(ctx, construction.STARTED, **construction._payload(version))
        version.completion_event_id = construction._emit(ctx, construction.COMPLETED, **construction._payload(version))
        ctx.session.add(version)
        ctx.session.flush()
    ctx.session.add(row)
    ctx.session.add(m.NativeBuildingSlot(account_id=ctx.account_id, slot_id=slot_id, cleaned_at=ctx.now,
        current_version=automatic_id))
    state.labor_value = value - quote["price"]["labor"] + quote["labor_grant"]
    state.labor_progress, state.last_observed_at = progress, ctx.now
    ctx.session.flush()
    power_ledger.finish_change(ctx, power_change, 'CLEAR', row.id)
    construction.history(ctx)
    return {}
