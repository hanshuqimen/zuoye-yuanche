"""Append explicit v8 input adoption without refilling AP or resetting any live consumer."""

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_workshop_state as workshop
from terralocal.server.domain.errors import DomainError


def adopt(ctx, *, reason):
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if not revision_at_least(stamp, BUILDING_WORKSHOP_REVISION):
        raise DomainError("BUILDING_WORKSHOP_SCHEMA_REQUIRED", "加工消费者需要先完成对应存档迁移", 503)
    last, point, frame = manufacture._point(ctx)
    if workshop.enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ALREADY_ADOPTED", "加工消费者已采用，不能重填或覆盖", 409)
    action = {"op": "ADOPT", "reason": reason, "catalog_hash": workshop.source(ctx.data).hash}
    projected = skills.workshop_action(ctx.data, frame, point.production, last.definition["members"], action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(
        last.definition["bindings"],
        projected.frame,
        last.definition["members"],
        last.definition["reason"],
        {"workshop": action},
        data=ctx.data,
        production=projected.production,
    )
    morale._append(ctx, last, "INPUTS", definition)
    morale.history(ctx)
    return {}


def inspect(ctx):
    source = workshop.source(ctx.data)
    last, frame = morale.history(ctx)
    adopted = last is not None and workshop.enabled(last.definition.get("production"))
    result = {
        "adopted": adopted,
        "catalogHash": source.hash,
        "fixedSkills": len(source.supported),
        "unsupportedSkills": len(source.unsupported),
        "staffedSynthesisImplemented": True,
        "supportedProcessingScope": 'fixed-skills-positive-full-budget',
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
