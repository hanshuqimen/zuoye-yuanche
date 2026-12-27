"""Append explicit v8 input adoption without refilling AP or resetting any live consumer."""

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_workshop_state as workshop
from terralocal.server.domain.errors import DomainError


def _append_adoption(ctx, last, point, frame, action):
    projected = skills.workshop_action(ctx.data, frame, point.production, last.definition["members"], action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(
        last.definition["bindings"], projected.frame, last.definition["members"], last.definition["reason"],
        {"workshop": action}, data=ctx.data, production=projected.production,
    )
    return morale._append(ctx, last, "INPUTS", definition)


def bind_current_selection(ctx, last, point, frame):
    """Bind the old boundary before a current member's newly learned skill is saved."""
    selection = getattr(ctx.data, "building_workshop_selection_catalog", None)
    if selection is None or not workshop.enabled(point.production) or workshop.selection_enabled(point.production):
        return None
    for ident, worker in frame["workers"].items():
        room = frame["rooms"].get(worker["slot_id"])
        if room is None or room["kind"] != "WORKSHOP":
            continue
        op = ctx.operator(int(ident))
        buffs = workshop.source(ctx.data).staff.active_buffs(op.char_id, phase=op.evolve_phase, level=op.level, room_id="WORKSHOP")
        if any(buff["buffId"] in selection.rules for buff in buffs):
            action = {
                "op": "ADOPT_SELECTION", "reason": "Current workshop member gains a specified-material skill",
                "catalog_hash": workshop.source(ctx.data).hash, "selection_catalog_hash": selection.hash,
            }
            return _append_adoption(ctx, last, point, frame, action)
    return None


def adopt(ctx, *, reason, selection=False):
    if type(selection) is not bool:
        raise workshop.bad()
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if not revision_at_least(stamp, BUILDING_WORKSHOP_REVISION):
        raise DomainError("BUILDING_WORKSHOP_SCHEMA_REQUIRED", "加工消费者需要先完成对应存档迁移", 503)
    last, point, frame = manufacture._point(ctx)
    if selection and not workshop.enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ADOPTION_REQUIRED", "先采用原加工消费者再绑定指定材料来源", 409)
    if selection and workshop.selection_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_SELECTION_ALREADY_ADOPTED", "指定材料来源已绑定，不能重填或覆盖", 409)
    if not selection and workshop.enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ALREADY_ADOPTED", "加工消费者已采用，不能重填或覆盖", 409)
    action = {"op": "ADOPT_SELECTION" if selection else "ADOPT", "reason": reason, "catalog_hash": workshop.source(ctx.data).hash}
    if selection:
        action["selection_catalog_hash"] = workshop.selection_source(ctx.data).hash
    _append_adoption(ctx, last, point, frame, action)
    morale.history(ctx)
    return {}


def inspect(ctx):
    source = workshop.source(ctx.data)
    last, frame = morale.history(ctx)
    adopted = last is not None and workshop.enabled(last.definition.get("production"))
    selected = last is not None and workshop.selection_enabled(last.definition.get("production"))
    selection = getattr(ctx.data, "building_workshop_selection_catalog", None)
    result = {
        "adopted": adopted,
        "catalogHash": source.hash,
        "fixedSkills": len(source.supported),
        "unsupportedSkills": len(source.unsupported),
        "selectionAdopted": selected,
        "specifiedMaterialRules": len(selection.rules) if selection is not None else 0,
        "specifiedCostProjectionImplemented": True,
        "fullWorkshopBuffProjectionImplemented": False,
        "selectionCatalogHash": selection.hash if selection is not None else None,
        "staffedSynthesisImplemented": True,
        "supportedProcessingScope": 'fixed-and-specified-positive-full-budget' if selected else 'fixed-skills-positive-full-budget',
        "nativeAcceptanceVerified": False,
    }
    if adopted:
        point, frame = cursor.read(ctx, last, frame)
        at = max(ctx.now, point.observed_at)
        predicted = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
        result.update(
            projectedAt=at,
            context=predicted.production["workshop_context"],
            frame=morale._pack(predicted.frame),
        )
    return result
