"""Shared processing chronology with independent material and furniture codecs."""

import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

EVENT = "BuildingWorkshopSynthesized"
DECOMPOSED = "BuildingWorkshopDecomposed"
EVENTS = {EVENT, DECOMPOSED}
SCHEMA = "building-workshop-unstaffed-receipt-v1"
FIELDS = (
    "id",
    "sequence",
    "uid",
    "data_hash",
    "catalog_hash",
    "formula_id",
    "times",
    "processed_at",
    "room_cut",
    "staff_cut",
    "room_version_id",
    "staff_version_id",
)


def bad():
    return DomainError("BUILDING_WORKSHOP_STATE_INVALID", "加工来源、设施资格或收据不匹配", 503)


def integer(value, low=0, high=2**63 - 1):
    if type(value) is not int or not low <= value <= high:
        raise bad()
    return value


def source(data):
    value = getattr(data, "building_workshop_catalog", None)
    if value is None:
        raise DomainError("BUILDING_WORKSHOP_UNAVAILABLE", "当前版本没有匹配材料加工目录", 501)
    return value


def _rooms(versions):
    current = {}
    for row in sorted(versions, key=lambda row: row.sequence):
        current[row.slot_id] = row
    return {slot: row for slot, row in current.items() if row.state == "COMPLETED"}


def _room(current):
    values = [row for row in current.values() if row.room_id == "WORKSHOP"]
    if not values:
        raise DomainError("BUILDING_WORKSHOP_ROOM_REQUIRED", "当前账号没有已完成的加工站", 409)
    if len(values) != 1:
        raise bad()
    return values[0]


def quote(catalog, recipe, times, current, stages):
    """No output can fund a gross input debit within the same batch."""
    if type(times) is not int or not 1 <= times <= 2_147_483_647:
        raise DomainError("BUILDING_WORKSHOP_TIMES_INVALID", "加工次数必须为客户端范围内的正整数", 400)
    for kind, level, count in recipe.room_requirements:
        if sum(row.room_id == kind and row.level >= level for row in current.values()) < count:
            raise DomainError("BUILDING_WORKSHOP_LOCKED", "加工配方的当前设施等级条件未满足", 409)
    qualifications = []
    if type(stages) is not dict or set(stages) != {ident for ident, _ in recipe.stage_requirements}:
        raise bad()
    for ident, rank in recipe.stage_requirements:
        value = stages[ident]
        if (
            type(value) is not dict
            or set(value) != {"stage_id", "stars", "clear_count"}
            or value["stage_id"] != ident
        ):
            raise bad()
        stars, clears = integer(value["stars"], 0, 3), integer(value["clear_count"])
        if stars < rank or not clears:
            raise DomainError("BUILDING_WORKSHOP_STAGE_LOCKED", "加工配方的通关星级条件未满足", 409)
        qualifications.append(dict(value))
    debits = [
        {"id": value.item_id, "type": value.item_type, "count": value.count * times} for value in recipe.costs
    ]
    if recipe.gold_cost:
        debits.append({"id": "4001", "type": "GOLD", "count": recipe.gold_cost * times})
    result = {
        "id": recipe.output.item_id,
        "type": recipe.output.item_type,
        "count": recipe.output.count * times,
    }
    if any(row["count"] > 2_000_000_000 for row in [*debits, result]):
        raise DomainError("BUILDING_WORKSHOP_BATCH_LIMIT", "本次加工超过现有库存数量范围", 400)
    return {
        "schema": SCHEMA,
        "data_hash": catalog.data_hash,
        "catalog_hash": catalog.hash,
        "mode": "UNSTAFFED",
        "room_ids": sorted(row.id for row in current.values()),
        "stages": qualifications,
        "debits": debits,
        "response": {"results": result, "additional": [], "recoverCost": 0},
    }


def payload(row):
    return {
        "value": 1,
        "schema": row.definition.get("schema", SCHEMA),
        **{key: getattr(row, key) for key in FIELDS},
        "definition": row.definition,
    }


def validate(data, account_id, uid, state, rooms, staffing, records, get, event_ids, *, diy_records=None):
    from terralocal.server.domain import building_decomposition as decomposition
    from terralocal.server.domain import building_workshop_staffed as staffed

    try:
        records = sorted(records, key=lambda row: row.sequence)
        rooms = sorted(rooms, key=lambda row: row.sequence)
        staffing = sorted(staffing, key=lambda row: row.sequence)
        # A later training assignment is not part of an earlier staff cut.
        # Replay the largest referenced history once, not once per craft.
        layouts = staff.prefix_layouts(
            data, state, rooms, staffing,
            lambda entity, key: None if entity is m.NativeTrainingRoom else get(entity, key),
            [(row.room_cut, row.staff_cut) for row in records],
        )
        expected, previous, previous_diy_cut = set(), None, 0
        for sequence, (row, layout) in enumerate(zip(records, layouts, strict=True), 1):
            if type(row.definition) is not dict:
                raise bad()
            schema = row.definition.get("schema")
            if schema == decomposition.SCHEMA:
                catalog = decomposition.source(data)
            elif schema in {SCHEMA, staffed.SCHEMA, staffed.SELECTED_SCHEMA, staffed.FAMILY_SCHEMA, staffed.ENVIRONMENT_SCHEMA, staffed.OUTCOME_SCHEMA, staffed.ORIGINAL_COST_SCHEMA, staffed.R6_SCHEMA, staffed.BONUS_SCHEMA}:
                catalog = source(data)
            else:
                raise bad()
            if (
                type(row.id) is not str
                or str(uuid.UUID(row.id)) != row.id
                or type(row.event_id) is not str
                or str(uuid.UUID(row.event_id)) != row.event_id
                or row.event_id in expected
                or integer(row.sequence, 1) != sequence
                or row.account_id != account_id
                or row.uid != uid
                or row.data_hash != catalog.data_hash
                or row.catalog_hash != catalog.hash
                or state is None
                or not 1 <= integer(row.room_cut, 1) <= len(rooms)
                or not 0 <= integer(row.staff_cut) <= len(staffing)
            ):
                raise bad()
            at = integer(row.processed_at)
            if (
                at < state.created_at
                or at > state.last_observed_at
                or previous is not None
                and any(
                    getattr(row, key) < getattr(previous, key)
                    for key in ("processed_at", "room_cut", "staff_cut")
                )
            ):
                raise bad()
            for cut, values, name in (
                (row.room_cut, rooms, "started_at"),
                (row.staff_cut, staffing, "assigned_at"),
            ):
                if (
                    cut
                    and getattr(values[cut - 1], name) > at
                    or cut < len(values)
                    and getattr(values[cut], name) < at
                ):
                    raise bad()
            prefix = rooms[: row.room_cut]
            current = _rooms(prefix)
            room = _room(current)
            if (
                room.id != row.room_version_id
                or room.account_id != account_id
                or room.uid != uid
                or room.data_hash != catalog.data_hash
                or integer(room.completed_at) > at
                or any(integer(value.completed_at) > at for value in current.values())
                or row.staff_version_id != (staffing[row.staff_cut - 1].id if row.staff_cut else None)
            ):
                raise bad()
            if schema == decomposition.SCHEMA:
                if diy_records is None:
                    raise bad()
                cut = decomposition.validate_receipt(data, row, state, prefix, current, diy_records, get)
                if cut < previous_diy_cut:
                    raise bad()
                previous_diy_cut = cut
            elif schema in {staffed.SCHEMA, staffed.SELECTED_SCHEMA, staffed.FAMILY_SCHEMA, staffed.ENVIRONMENT_SCHEMA, staffed.OUTCOME_SCHEMA, staffed.ORIGINAL_COST_SCHEMA, staffed.R6_SCHEMA, staffed.BONUS_SCHEMA}:
                staffed.validate_receipt(data, row, room, current, layout, get)
            else:
                if any(ident != -1 for ident in layout.get(room.slot_id, [])):
                    raise bad()
                recipe = catalog.recipe(row.formula_id)
                declared_stages = row.definition["stages"]
                if type(declared_stages) is not list:
                    raise bad()
                stages = {value["stage_id"]: value for value in declared_stages}
                if len(stages) != len(declared_stages) or not same_json_value(
                    row.definition, quote(catalog, recipe, row.times, current, stages)
                ):
                    raise bad()
            event = get(m.DomainEvent, row.event_id)
            if (
                event is None
                or event.account_id != account_id
                or event.event_type != (DECOMPOSED if schema == decomposition.SCHEMA else EVENT)
                or event.occurred_at != at
                or not same_json_value(event.payload, payload(row))
            ):
                raise bad()
            expected.add(row.event_id)
            previous = row
        if expected != set(event_ids):
            raise bad()
        return records
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise bad() from error


def history(ctx):
    records = ctx.read_rows(m.BuildingWorkshopCraft)
    event_ids = list(
        ctx.session.scalars(
            select(m.DomainEvent.id).where(
                m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS)
            )
        )
    )
    if not records and not event_ids:
        return []
    state, _, rooms, current = construction.history(ctx)
    _, _, _, staffing, _ = staff.history(ctx, base=(state, rooms, current))
    owner = ctx.session.get(m.Account, ctx.account_id)
    return validate(
        ctx.data, ctx.account_id, owner.uid, state, rooms, staffing, records, ctx.session.get, event_ids,
        diy_records=ctx.read_rows(m.BuildingDiyVersion),
    )


def synthesize(ctx, formula_id, times):
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    stamp = (
        ctx.session.connection()
        .exec_driver_sql("SELECT version_num FROM alembic_version")
        .scalar_one_or_none()
    )
    if not revision_at_least(stamp, BUILDING_WORKSHOP_REVISION):
        raise DomainError("BUILDING_WORKSHOP_SCHEMA_REQUIRED", "加工需要先完成对应存档迁移", 503)
    catalog = source(ctx.data)
    recipe = catalog.recipe(formula_id)
    state, _, rooms, current = construction.history(ctx)
    current = {slot: row for slot, row in current.items() if row.state == "COMPLETED"}
    room = _room(current)
    if ctx.now < state.last_observed_at:
        raise DomainError("BUILDING_WORKSHOP_CLOCK_REWOUND", "加工时间早于已保存的设施来源", 409)
    # Join the shared construction clock so a later staffing command cannot
    # enter a historical cut behind a successfully committed craft.
    construction.reconcile(ctx)
    state, _, rooms, current = construction.history(ctx)
    current = {slot: value for slot, value in current.items() if value.state == "COMPLETED"}
    room = _room(current)
    _, _, _, staffing, layout = staff.history(ctx, base=(state, rooms, current))
    prior = history(ctx)
    if ctx.now < max(
        state.last_observed_at,
        prior[-1].processed_at if prior else 0,
        max((row.assigned_at for row in staffing), default=0),
    ):
        raise DomainError("BUILDING_WORKSHOP_CLOCK_REWOUND", "加工时间早于已保存的设施或加工来源", 409)
    stages = {}
    for ident, _ in recipe.stage_requirements:
        value = ctx.session.get(m.StageProgress, (ctx.account_id, ident))
        stages[ident] = {
            "stage_id": ident,
            "stars": value.stars if value else 0,
            "clear_count": value.clear_count if value else 0,
        }
    definition = quote(catalog, recipe, times, current, stages)
    if any(ident != -1 for ident in layout.get(room.slot_id, [])):
        from terralocal.server.domain import building_workshop_staffed as staffed

        return staffed.synthesize(ctx, recipe, times, state, rooms, room, staffing, prior, definition)
    for value in definition["debits"]:
        if ctx.balance(value["id"]) < value["count"]:
            raise DomainError("INSUFFICIENT_ITEM", "加工所需原料或龙门币不足", 400)
    row = m.BuildingWorkshopCraft(
        id=str(uuid.uuid4()),
        account_id=ctx.account_id,
        sequence=len(prior) + 1,
        uid=state.uid,
        data_hash=catalog.data_hash,
        catalog_hash=catalog.hash,
        formula_id=formula_id,
        times=times,
        processed_at=ctx.now,
        room_cut=len(rooms),
        staff_cut=len(staffing),
        room_version_id=room.id,
        staff_version_id=staffing[-1].id if staffing else None,
        event_id=str(uuid.uuid4()),
        definition=definition,
    )
    ctx.session.add(
        m.DomainEvent(
            id=row.event_id,
            account_id=ctx.account_id,
            event_type=EVENT,
            occurred_at=ctx.now,
            payload=payload(row),
        )
    )
    ctx.session.flush()
    ctx.session.add(row)
    ctx.consume(definition["debits"])
    result = definition["response"]["results"]
    ctx.change_item(result["id"], result["count"])
    ctx.session.flush()
    history(ctx)
    from terralocal.server.domain.workshop_missions import record as record_missions

    record_missions(ctx, row)
    return definition["response"]


def preflight(data, path):
    if not path.is_file():
        return
    from terralocal.server.domain import building_diy as diy
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = (
            db.execute("SELECT version_num FROM alembic_version").fetchone()
            if "alembic_version" in tables
            else None
        )
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_WORKSHOP_REVISION)
        if declared and m.BuildingWorkshopCraft.__tablename__ not in tables:
            raise ValueError("加工数据库版本缺少声明的收据表")

        def rows(entity):
            if entity.__tablename__ not in tables:
                return []
            columns = "id,uid" if entity is m.Account else "*"
            params = (EVENT, DECOMPOSED, staff.CHANGED, morale.CHANGED, diy.SAVED) if entity is m.DomainEvent else ()
            where = " WHERE event_type IN (" + ",".join("?" for _ in params) + ")" if params else ""
            json_fields = {
                column.name for column in entity.__table__.columns if isinstance(column.type, m.JSON)
            }
            values = []
            for row in db.execute("SELECT " + columns + " FROM " + entity.__tablename__ + where, params):
                value = dict(row)
                for key in json_fields:
                    value[key] = json.loads(value[key])
                values.append(SimpleNamespace(**value))
            return values

        try:
            records, events = rows(m.BuildingWorkshopCraft), rows(m.DomainEvent)
            actual_events = [row for row in events if row.event_type in EVENTS]
            if not records and not actual_events:
                return
            if not declared:
                raise bad()
            accounts = {row.id: row for row in rows(m.Account)}
            states = {row.account_id: row for row in rows(m.NativeBuildingAccount)}
            rooms, staffing = rows(m.BuildingRoomVersion), rows(m.BuildingStaffVersion)
            diy_records = rows(m.BuildingDiyVersion)
            lookup = {
                m.DomainEvent: {row.id: row for row in events},
                m.Operator: {row.id: row for row in rows(m.Operator)},
                m.BuildingMoraleVersion: {row.id: row for row in rows(m.BuildingMoraleVersion)},
            }
            for account_id in {row.account_id for row in records + actual_events}:
                owner = accounts.get(account_id)
                if owner is None:
                    raise bad()
                validate(
                    data,
                    account_id,
                    owner.uid,
                    states.get(account_id),
                    [row for row in rooms if row.account_id == account_id],
                    [row for row in staffing if row.account_id == account_id],
                    [row for row in records if row.account_id == account_id],
                    lambda entity, key: lookup[entity].get(key),
                    [row.id for row in actual_events if row.account_id == account_id],
                    diy_records=[row for row in diy_records if row.account_id == account_id],
                )
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as error:
            raise ValueError("加工来源或收据不匹配；启动未修改保存") from error
