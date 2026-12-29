"""Atomic positive-budget fixed-skill crafts, cross-bound to immutable AP inputs."""

import copy
import uuid

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = "building-workshop-staffed-receipt-v1"
SELECTED_SCHEMA = "building-workshop-staffed-receipt-v2"
FAMILY_SCHEMA = "building-workshop-staffed-receipt-v3"
ENVIRONMENT_SCHEMA = "building-workshop-staffed-receipt-v4"
OUTCOME_SCHEMA = "building-workshop-staffed-receipt-v5"
ORIGINAL_COST_SCHEMA = "building-workshop-staffed-receipt-v6"
R6_SCHEMA = "building-workshop-staffed-receipt-v7"
BONUS_SCHEMA = "building-workshop-staffed-receipt-v8"
POLICY = {
    "scope": "fixed-skills-positive-full-budget",
    "payment": "gross-inputs-before-output",
    "ap": "same-account-transaction-and-immutable-v8-input",
    "rolls": "internal-once-replay-from-bound-plan",
    "additional": "per-success-processing-order-compatibility-policy",
    "recoverCost": "zero-without-supported-recovery-effect",
    "native_consumption_verified": False,
}
SELECTED_POLICY = {**POLICY, "scope": "fixed-and-specified-positive-full-budget"}
FAMILY_POLICY = {**POLICY, "scope": "fixed-and-material-probability-with-explicit-optional-cost-selection"}
ENVIRONMENT_POLICY = {**POLICY, "scope": "exact-dorm-environment-with-explicit-optional-material-sources"}
OUTCOME_POLICY = {**POLICY, "scope": "specified-T3-outcomes-with-explicit-optional-prior-sources"}
ORIGINAL_COST_POLICY = {**POLICY, "scope": "original-cost-probability-with-explicit-optional-prior-sources"}
R6_POLICY = {**POLICY, "scope": "qualified-R6-condition-with-explicit-optional-prior-sources"}
BONUS_POLICY = {**POLICY, "scope": "independent-counters-with-explicit-optional-prior-sources"}


def _uuid(value):
    if type(value) is not str:
        raise workshop.bad()
    try:
        if str(uuid.UUID(value)) != value:
            raise workshop.bad()
    except ValueError as error:
        raise workshop.bad() from error
    return value


def definition(base, plan, before_id, after_id):
    flags = processing.features(plan)
    selected, family, environment, outcome, original_cost, r6, bonus = [flags[name] for name in (
        "selection", "family", "environment", "outcome", "original_cost", "r6", "bonus")]
    return {
        "schema": BONUS_SCHEMA if bonus else R6_SCHEMA if r6 else ORIGINAL_COST_SCHEMA if original_cost else OUTCOME_SCHEMA if outcome else ENVIRONMENT_SCHEMA if environment else FAMILY_SCHEMA if family else SELECTED_SCHEMA if selected else SCHEMA,
        "mode": "STAFFED",
        "policy": dict(BONUS_POLICY if bonus else R6_POLICY if r6 else ORIGINAL_COST_POLICY if original_cost else OUTCOME_POLICY if outcome else ENVIRONMENT_POLICY if environment else FAMILY_POLICY if family else SELECTED_POLICY if selected else POLICY),
        "data_hash": base["data_hash"],
        "catalog_hash": base["catalog_hash"],
        "room_ids": copy.deepcopy(base["room_ids"]),
        "stages": copy.deepcopy(base["stages"]),
        "before_morale_id": before_id,
        "after_morale_id": after_id,
        "processing": copy.deepcopy(plan),
        "debits": copy.deepcopy(plan["gross_debits"]),
        "response": {
            "results": copy.deepcopy(plan["primary"]),
            "additional": copy.deepcopy(plan["secondary"]),
            "recoverCost": 0,
        },
    }


def _project_after(data, plan, before):
    if processing.features(plan)["bonus"]:
        before = source.replace_bonus(data, before, plan["bonus_before"], plan["bonus_after"])
    return production.normalize(data, morale._unpack(data.building_morale_rules, plan["frame_after"]), before)


def validate_receipt(data, row, room, current, layout, get):
    """Check both ends without recursively validating the entire AP/workshop history."""
    try:
        value = row.definition
        catalog = workshop.source(data)
        if row.data_hash != catalog.data_hash or row.catalog_hash != catalog.hash:
            raise workshop.bad()
        plan = processing.replay(data, value["processing"]).definition()
        flags = processing.features(plan)
        declared_room = plan["frame_before"]["rooms"].get(room.slot_id)
        if (
            declared_room is None
            or declared_room["kind"] != "WORKSHOP"
            or declared_room["level"] != room.level
        ):
            raise workshop.bad()
        before, after = [
            get(m.BuildingMoraleVersion, _uuid(value[name]))
            for name in ("before_morale_id", "after_morale_id")
        ]
        if before is None or after is None:
            raise workshop.bad()
        for endpoint in (before, after):
            if (
                endpoint.account_id != row.account_id
                or endpoint.uid != row.uid
                or endpoint.data_hash != row.data_hash
                or endpoint.observed_at != row.processed_at
                or endpoint.catalog_hash != data.building_morale_rules.hash
                or endpoint.definition["schema"] != source.TRAJECTORY_SCHEMA
                or endpoint.definition_hash != fingerprint(endpoint.definition)
                or not source.enabled(endpoint.definition.get("production"))
            ):
                raise workshop.bad()
            event = get(m.DomainEvent, endpoint.event_id)
            if (
                event is None
                or event.account_id != row.account_id
                or event.event_type != morale.CHANGED
                or event.occurred_at != row.processed_at
                or not same_json_value(event.payload, morale._payload(endpoint))
            ):
                raise workshop.bad()
        if (
            after.previous_id != before.id
            or any(check(before.definition["production"]) != flags[name] for name, check in (
                ("selection", source.selection_enabled), ("family", source.family_enabled),
                ("environment", source.environment_enabled), ("outcome", source.outcome_enabled),
                ("original_cost", source.original_cost_enabled), ("r6", source.r6_enabled), ("bonus", source.bonus_enabled)))
            or after.sequence != before.sequence + 1
            or after.origin != "INPUTS"
            or after.definition["command"] != {"workshop": {"op": "PROCESS", "craft_id": row.id}}
            or before.definition["bindings"]["room_cut"] != row.room_cut
            or before.definition["bindings"]["staff_cut"] != row.staff_cut
            or not same_json_value(before.definition["bindings"], after.definition["bindings"])
            or not same_json_value(before.definition["members"], after.definition["members"])
            or before.definition["reason"] != after.definition["reason"]
            or room.id != row.room_version_id
            or plan["slot_id"] != room.slot_id
            or plan["formula_id"] != row.formula_id
            or plan["times"] != row.times
            or [ident for ident in layout.get(room.slot_id, []) if ident != -1] != [int(plan["worker_id"])]
            or not same_json_value(plan["frame_before"], before.definition["frame"])
        ):
            raise workshop.bad()
        qualified = {
            ident: {key: member[key] for key in ("phase", "level")}
            for ident, member in before.definition["members"].items()
        }
        if not same_json_value(plan["qualifications"], qualified):
            raise workshop.bad()
        declared = value["stages"]
        if type(declared) is not list:
            raise workshop.bad()
        stages = {entry["stage_id"]: entry for entry in declared}
        if len(stages) != len(declared):
            raise workshop.bad()
        base = workshop.quote(
            workshop.source(data), workshop.source(data).recipe(row.formula_id), row.times, current, stages
        )
        if not same_json_value(value, definition(base, plan, before.id, after.id)):
            raise workshop.bad()
        predicted = _project_after(data, plan, before.definition["production"])
        if not same_json_value(
            morale._pack(predicted.frame), after.definition["frame"]
        ) or not same_json_value(predicted.production, after.definition["production"]):
            raise workshop.bad()
        event = get(m.DomainEvent, row.event_id)
        if (
            event is None
            or event.account_id != row.account_id
            or event.event_type != workshop.EVENT
            or event.occurred_at != row.processed_at
            or not same_json_value(event.payload, workshop.payload(row))
        ):
            raise workshop.bad()
        return plan, predicted
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
        raise workshop.bad() from error


def apply_command(data, previous, row, frame, rooms, *, get):
    command = row.definition["command"]["workshop"]
    if (
        get is None
        or type(command) is not dict
        or set(command) != {"op", "craft_id"}
        or command["op"] != "PROCESS"
        or not source.enabled(previous.definition.get("production"))
    ):
        raise workshop.bad()
    craft = get(m.BuildingWorkshopCraft, _uuid(command["craft_id"]))
    if (
        craft is None
        or craft.account_id != row.account_id
        or craft.uid != row.uid
        or craft.processed_at != row.observed_at
        or craft.definition["before_morale_id"] != previous.id
        or craft.definition["after_morale_id"] != row.id
    ):
        raise workshop.bad()
    current = workshop._rooms(
        sorted(rooms, key=lambda value: value.sequence)[: row.definition["bindings"]["room_cut"]]
    )
    room = workshop._room(current)
    layout = {
        room.slot_id: [
            int(ident) for ident, worker in frame["workers"].items() if worker["slot_id"] == room.slot_id
        ]
    }
    plan, expected = validate_receipt(data, craft, room, current, layout, get)
    if not same_json_value(plan["frame_before"], morale._pack(frame)):
        raise workshop.bad()
    return expected


def synthesize(ctx, recipe, times, state, rooms, room, staffing, prior, base):
    last, _ = morale.history(ctx)
    if last is None or not source.enabled(last.definition.get("production")):
        raise DomainError("BUILDING_WORKSHOP_ADOPTION_REQUIRED", "进驻加工需要已绑定的第8版心情来源", 501)
    last, point, frame = manufacture._point(ctx)
    if ctx.now < point.observed_at:
        raise DomainError("BUILDING_WORKSHOP_CLOCK_REWOUND", "加工时间早于已观察的心情来源", 409)
    qualified = {
        ident: {key: member[key] for key in ("phase", "level")}
        for ident, member in last.definition["members"].items()
    }
    assigned = [value for value in frame["workers"].values() if value["slot_id"] == room.slot_id]
    if len(assigned) != 1:
        raise workshop.bad()
    worker_id = next(ident for ident, value in frame["workers"].items() if value["slot_id"] == room.slot_id)
    selected = source.selection_enabled(point.production)
    family = source.family_enabled(point.production)
    environment = source.environment_enabled(point.production)
    outcome = source.outcome_enabled(point.production)
    original_cost = source.original_cost_enabled(point.production)
    r6 = source.r6_enabled(point.production)
    bonus = source.bonus_enabled(point.production)
    terms = source.source(ctx.data).terms(assigned[0]["char_id"], **qualified[worker_id], recipe=recipe,
        selection=source.selection_source(ctx.data) if selected else None,
        family=source.family_source(ctx.data) if family else None,
        environment=source.environment_source(ctx.data) if environment else None, frame=frame if environment or r6 else None,
        outcome=source.outcome_source(ctx.data) if outcome else None,
        original_cost=source.original_cost_source(ctx.data) if original_cost else None,
        r6=source.r6_source(ctx.data) if r6 else None, qualifications=qualified if r6 else None,
        bonus=source.bonus_source(ctx.data) if bonus else None)
    gross = [
        {"id": value.item_id, "type": value.item_type, "count": value.count * times} for value in recipe.costs
    ]
    if terms.gold_cost:
        gross.append({"id": "4001", "type": "GOLD", "count": terms.gold_cost * times})
    for value in gross:
        if ctx.balance(value["id"]) < value["count"]:
            raise DomainError("INSUFFICIENT_ITEM", "加工所需原料或龙门币不足", 400)
    plan = processing.plan(ctx.data, frame, qualified, room.slot_id, recipe.id, times,
        selection=selected, family=family, environment=environment, outcome=outcome, original_cost=original_cost, r6=r6,
        bonus=bonus, bonus_state=point.production["workshop_context"]["bonus"] if bonus else None).definition()
    last = morale._freeze_observation(ctx, last, point, frame)
    after_id = str(uuid.uuid4())
    row = m.BuildingWorkshopCraft(
        id=str(uuid.uuid4()),
        account_id=ctx.account_id,
        sequence=len(prior) + 1,
        uid=state.uid,
        data_hash=workshop.source(ctx.data).data_hash,
        catalog_hash=workshop.source(ctx.data).hash,
        formula_id=recipe.id,
        times=times,
        processed_at=ctx.now,
        room_cut=len(rooms),
        staff_cut=len(staffing),
        room_version_id=room.id,
        staff_version_id=staffing[-1].id if staffing else None,
        event_id=str(uuid.uuid4()),
        definition=definition(base, plan, last.id, after_id),
    )
    ctx.session.add(
        m.DomainEvent(
            id=row.event_id,
            account_id=ctx.account_id,
            event_type=workshop.EVENT,
            occurred_at=ctx.now,
            payload=workshop.payload(row),
        )
    )
    ctx.session.flush()
    ctx.session.add(row)
    ctx.consume(plan["gross_debits"])
    ctx.rewards([plan["primary"], *plan["secondary"]])
    projected = _project_after(ctx.data, plan, point.production)
    value = morale._definition(
        last.definition["bindings"],
        projected.frame,
        last.definition["members"],
        last.definition["reason"],
        {"workshop": {"op": "PROCESS", "craft_id": row.id}},
        data=ctx.data,
        production=projected.production,
    )
    morale._append(ctx, last, "INPUTS", value, version_id=after_id)
    ctx.session.flush()
    morale.history(ctx)
    workshop.history(ctx)
    from terralocal.server.domain.workshop_missions import record as record_missions

    record_missions(ctx, row)
    return row.definition["response"]
