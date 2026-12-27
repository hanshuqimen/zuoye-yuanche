"""Atomic furniture-only processing with historical physical-layout reservations."""

import uuid

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_diy as diy
from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = "building-workshop-decomposition-receipt-v1"
EVENT = "BuildingWorkshopDecomposed"


def source(data):
    value = getattr(data, "building_decomposition_catalog", None)
    if value is None:
        raise DomainError("BUILDING_DECOMPOSITION_UNAVAILABLE", "当前版本没有匹配家具分解目录", 501)
    return value


def quote(catalog, recipe, times, current, layouts, owned, diy_records):
    if type(times) is not int or not 1 <= times <= 2_147_483_647:
        raise DomainError("BUILDING_WORKSHOP_TIMES_INVALID", "分解次数必须为客户端范围内的正整数", 400)
    if not recipe.allowed:
        raise DomainError("BUILDING_DECOMPOSITION_FORBIDDEN", "当前版本明确禁止分解该家具", 409)
    if not recipe.supported:
        raise DomainError("BUILDING_DECOMPOSITION_RULE_UNAVAILABLE", "该家具声明的分解产出规则尚未接通", 501)
    room = workshop._room(current)
    if room.level < 1:
        raise workshop.bad()
    if any(row.room_id == "DORMITORY" and slot not in layouts for slot, row in current.items()):
        raise DomainError("BUILDING_DECOMPOSITION_LAYOUT_REQUIRED", "旧宿舍需要先保存明确的物理布置来源", 501)
    reserved = diy.in_use(layouts)[recipe.id]
    owned = workshop.integer(owned, 0, 2_000_000_000)
    if owned - reserved < times:
        raise DomainError("BUILDING_DECOMPOSITION_IDLE_REQUIRED", "闲置家具不足，已摆放家具不能分解", 409)
    amount = recipe.product_count * times
    if amount > 2_000_000_000:
        raise DomainError("BUILDING_WORKSHOP_BATCH_LIMIT", "本次分解超过现有库存数量范围", 400)
    return {
        "schema": SCHEMA, "data_hash": catalog.data_hash, "catalog_hash": catalog.hash,
        "mode": "DECOMPOSITION", "room_ids": sorted(row.id for row in current.values()),
        "diy_cut": len(diy_records), "diy_tip_id": diy_records[-1].id if diy_records else None,
        "layout_ids": sorted(row.id for row in layouts.values()),
        "owned_before": owned, "in_use_before": reserved, "owned_after": owned - times,
        "debits": [{"id": recipe.id, "type": "FURN", "count": times}],
        "response": {"results": {"id": recipe.product_id, "type": "MATERIAL", "count": amount}},
    }


def validate_receipt(data, row, state, rooms, current, records, get):
    """Past reservations never use today's reduced inventory as past ownership."""
    records = sorted(records, key=lambda value: value.sequence)
    cut = workshop.integer(row.definition["diy_cut"], 0, len(records))
    if (
        cut and records[cut - 1].saved_at > row.processed_at
        or cut < len(records) and records[cut].saved_at < row.processed_at
    ):
        raise workshop.bad()
    prefix = records[:cut]
    layouts, _ = diy.validate(data, state, rooms, prefix, get, check_ownership=False)
    catalog = source(data)
    expected = quote(
        catalog, catalog.recipe(row.formula_id), row.times, current, layouts,
        row.definition["owned_before"], prefix,
    )
    if not same_json_value(row.definition, expected):
        raise workshop.bad()
    return cut


def decompose(ctx, furni_id, times):
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one_or_none()
    if not revision_at_least(stamp, BUILDING_WORKSHOP_REVISION):
        raise DomainError("BUILDING_WORKSHOP_SCHEMA_REQUIRED", "加工需要先完成对应存档迁移", 503)
    catalog = source(ctx.data)
    recipe = catalog.recipe(furni_id)
    state, _, _, current = construction.history(ctx)
    workshop._room({slot: row for slot, row in current.items() if row.state == "COMPLETED"})
    if ctx.now < state.last_observed_at:
        raise DomainError("BUILDING_WORKSHOP_CLOCK_REWOUND", "分解时间早于已保存的设施来源", 409)
    # Elapsed common production may change AP; decomposition itself never does.
    construction.reconcile(ctx)
    state, _, rooms, current = construction.history(ctx)
    current = {slot: row for slot, row in current.items() if row.state == "COMPLETED"}
    room = workshop._room(current)
    _, _, _, staffing, _ = staff.history(ctx, base=(state, rooms, current))
    prior = workshop.history(ctx)
    records = sorted(ctx.read_rows(m.BuildingDiyVersion), key=lambda row: row.sequence)
    if ctx.now < max(
        state.last_observed_at, prior[-1].processed_at if prior else 0,
        max((row.assigned_at for row in staffing), default=0),
        records[-1].saved_at if records else 0,
    ):
        raise DomainError("BUILDING_WORKSHOP_CLOCK_REWOUND", "分解时间早于已保存的设施或加工来源", 409)
    definition = quote(catalog, recipe, times, current, diy.latest(records), ctx.balance(furni_id), records)
    row = m.BuildingWorkshopCraft(
        id=str(uuid.uuid4()), account_id=ctx.account_id, sequence=len(prior) + 1,
        uid=state.uid, data_hash=catalog.data_hash, catalog_hash=catalog.hash,
        # The existing subject column stores a furniture ID only for this codec.
        formula_id=furni_id, times=times, processed_at=ctx.now,
        room_cut=len(rooms), staff_cut=len(staffing), room_version_id=room.id,
        staff_version_id=staffing[-1].id if staffing else None,
        event_id=str(uuid.uuid4()), definition=definition,
    )
    ctx.session.add(m.DomainEvent(
        id=row.event_id, account_id=ctx.account_id, event_type=EVENT,
        occurred_at=ctx.now, payload=workshop.payload(row),
    ))
    ctx.session.flush()
    ctx.session.add(row)
    ctx.consume(definition["debits"])
    result = definition["response"]["results"]
    ctx.change_item(result["id"], result["count"])
    ctx.session.flush()
    workshop.history(ctx)
    return definition["response"]


def inspect(ctx):
    """Read-only source/stock/receipt view; no clock adoption or wallet repair."""
    catalog = getattr(ctx.data, "building_decomposition_catalog", None)
    if catalog is None:
        return {"available": False, "nativeAcceptanceVerified": False}
    _, _, _, current = construction.history(ctx)
    completed = {slot: row for slot, row in current.items() if row.state == "COMPLETED"}
    layouts = diy.latest(ctx.read_rows(m.BuildingDiyVersion))
    reserved = diy.in_use(layouts)
    covered = not any(row.room_id == "DORMITORY" and slot not in layouts for slot, row in completed.items())
    ready = sum(row.room_id == "WORKSHOP" and row.level >= 1 for row in completed.values()) == 1
    stock = []
    for row in sorted(ctx.read_rows(m.OwnedFurniture), key=lambda value: value.item_id):
        recipe = catalog.recipe(row.item_id)
        idle = row.count - reserved[row.item_id] if covered else None
        stock.append({
            "furniId": row.item_id, "owned": row.count, "inUse": reserved[row.item_id] if covered else None,
            "idle": idle, "allowed": recipe.allowed, "supported": recipe.supported,
            "canProcess": ready and covered and recipe.supported and idle > 0,
            "product": {"id": recipe.product_id, "type": "MATERIAL", "count": recipe.product_count},
        })
    receipts = [row for row in workshop.history(ctx) if row.definition.get("schema") == SCHEMA]
    return {
        "available": True, "catalogHash": catalog.hash, "nativeAcceptanceVerified": False,
        "furnitureRecords": len(catalog.recipes), "supportedFurniture": sum(row.supported for row in catalog.recipes.values()),
        "forbiddenFurniture": sum(not row.allowed for row in catalog.recipes.values()),
        "roomReady": ready, "reservationsVerified": covered, "stock": stock,
        "receipts": [{
            "id": row.id, "sequence": row.sequence, "furniId": row.formula_id, "times": row.times,
            "processedAt": row.processed_at, "diyCut": row.definition["diy_cut"],
            "roomVersionId": row.room_version_id, "response": row.definition["response"],
        } for row in receipts],
    }
