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
    """Bind old qualifications before saving a newly learned material effect."""
    if (not workshop.enabled(point.production) and getattr(ctx.data, "building_workshop_environment_catalog", None) is None
            and getattr(ctx.data, "building_workshop_outcome_catalog", None) is None
            and getattr(ctx.data, "building_workshop_original_cost_catalog", None) is None
            and getattr(ctx.data, "building_r6_conditions_catalog", None) is None
            and getattr(ctx.data, "building_workshop_bonus_catalog", None) is None):
        return None
    extensions = [
        (getattr(ctx.data, "building_workshop_selection_catalog", None), workshop.selection_enabled,
            "ADOPT_SELECTION", "selection_catalog_hash"),
        (getattr(ctx.data, "building_workshop_family_catalog", None), workshop.family_enabled,
            "ADOPT_FAMILY", "family_catalog_hash"),
        (getattr(ctx.data, "building_workshop_environment_catalog", None), workshop.environment_enabled,
            "ADOPT_ENVIRONMENT", "environment_catalog_hash"),
        (getattr(ctx.data, "building_workshop_outcome_catalog", None), workshop.outcome_enabled,
            "ADOPT_OUTCOME", "outcome_catalog_hash"),
        (getattr(ctx.data, "building_workshop_original_cost_catalog", None), workshop.original_cost_enabled,
            "ADOPT_ORIGINAL_COST", "original_cost_catalog_hash"),
        (getattr(ctx.data, "building_r6_conditions_catalog", None), workshop.r6_enabled,
            "ADOPT_R6", "r6_catalog_hash"),
        (getattr(ctx.data, "building_workshop_bonus_catalog", None), workshop.bonus_enabled,
            "ADOPT_BONUS", "bonus_catalog_hash"),
    ]
    active = set()
    for ident, worker in frame["workers"].items():
        room = frame["rooms"].get(worker["slot_id"])
        if room is None or room["kind"] not in {"WORKSHOP", "DORMITORY", "CONTROL", "HIRE", "MANUFACTURE", "MEETING"}:
            continue
        op = ctx.operator(int(ident))
        buffs = workshop.source(ctx.data).staff.active_buffs(op.char_id, phase=op.evolve_phase, level=op.level, room_id=room["kind"])
        active.update(buff["buffId"] for buff in buffs)
    adopted = False
    environment = getattr(ctx.data, "building_workshop_environment_catalog", None)
    needs_environment = environment is not None and bool(active.intersection(environment.rules.keys() | environment.dorm_rules.keys()))
    outcome = getattr(ctx.data, "building_workshop_outcome_catalog", None)
    needs_outcome = outcome is not None and bool(active.intersection(outcome.rules))
    original_cost = getattr(ctx.data, "building_workshop_original_cost_catalog", None)
    needs_original_cost = original_cost is not None and bool(active.intersection(original_cost.rules))
    r6 = getattr(ctx.data, "building_r6_conditions_catalog", None)
    needs_r6 = r6 is not None and bool(active.intersection(r6.rules))
    bonus = getattr(ctx.data, "building_workshop_bonus_catalog", None)
    needs_bonus = bonus is not None and bool(active.intersection(bonus.rules))
    if not workshop.enabled(point.production):
        if not (needs_environment or needs_outcome or needs_original_cost or needs_r6 or needs_bonus) or not skills.is_state(point.production):
            return None
        last = _append_adoption(ctx, last, point, frame, {"op": "ADOPT", "reason": "Current member gains an environmental skill",
            "catalog_hash": workshop.source(ctx.data).hash})
        point, frame = cursor.read(ctx, last, morale._unpack(ctx.data.building_morale_rules, last.definition["frame"]))
        adopted = True
    for catalog, enabled, operation, key in extensions:
        known = catalog.rules.keys() | getattr(catalog, "dorm_rules", {}).keys() if catalog is not None else set()
        if catalog is None or enabled(point.production) or not active.intersection(known):
            continue
        action = {"op": operation, "reason": "Current workshop member gains a material effect",
            "catalog_hash": workshop.source(ctx.data).hash, key: catalog.hash}
        last = _append_adoption(ctx, last, point, frame, action)
        point, frame = cursor.read(ctx, last, morale._unpack(ctx.data.building_morale_rules, last.definition["frame"]))
        adopted = True
    return last if adopted else None


def adopt(ctx, *, reason, selection=False, family=False, environment=False, outcome=False, original_cost=False, r6=False, bonus=False):
    if (type(selection) is not bool or type(family) is not bool or type(environment) is not bool
            or type(outcome) is not bool or type(original_cost) is not bool or type(r6) is not bool or type(bonus) is not bool
            or sum((selection, family, environment, outcome, original_cost, r6, bonus)) > 1):
        raise workshop.bad()
    from terralocal.server.persistence.migrations import BUILDING_WORKSHOP_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if not revision_at_least(stamp, BUILDING_WORKSHOP_REVISION):
        raise DomainError("BUILDING_WORKSHOP_SCHEMA_REQUIRED", "加工消费者需要先完成对应存档迁移", 503)
    last, point, frame = manufacture._point(ctx)
    if (selection or family or environment or outcome or original_cost or r6 or bonus) and not workshop.enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ADOPTION_REQUIRED", "先采用原加工消费者再绑定指定材料来源", 409)
    if selection and workshop.selection_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_SELECTION_ALREADY_ADOPTED", "指定材料来源已绑定，不能重填或覆盖", 409)
    if family and workshop.family_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_FAMILY_ALREADY_ADOPTED", "材料概率来源已绑定，不能重填或覆盖", 409)
    if environment and workshop.environment_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ENVIRONMENT_ALREADY_ADOPTED", "宿舍条件来源已绑定，不能重填或覆盖", 409)
    if outcome and workshop.outcome_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_OUTCOME_ALREADY_ADOPTED", "指定副产物来源已绑定，不能重填或覆盖", 409)
    if original_cost and workshop.original_cost_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ORIGINAL_COST_ALREADY_ADOPTED", "原始心情概率条件已绑定，不能重填或覆盖", 409)
    if r6 and workshop.r6_enabled(point.production):
        raise DomainError("BUILDING_R6_ALREADY_ADOPTED", "R6共同条件来源已绑定，不能重填或覆盖", 409)
    if bonus and workshop.bonus_enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_BONUS_ALREADY_ADOPTED", "加工累计已绑定，不能重填或覆盖计数", 409)
    if not selection and not family and not environment and not outcome and not original_cost and not r6 and not bonus and workshop.enabled(point.production):
        raise DomainError("BUILDING_WORKSHOP_ALREADY_ADOPTED", "加工消费者已采用，不能重填或覆盖", 409)
    action = {"op": "ADOPT_BONUS" if bonus else "ADOPT_R6" if r6 else "ADOPT_ORIGINAL_COST" if original_cost else "ADOPT_OUTCOME" if outcome else "ADOPT_ENVIRONMENT" if environment else "ADOPT_FAMILY" if family else "ADOPT_SELECTION" if selection else "ADOPT",
        "reason": reason, "catalog_hash": workshop.source(ctx.data).hash}
    if selection:
        action["selection_catalog_hash"] = workshop.selection_source(ctx.data).hash
    if family:
        action["family_catalog_hash"] = workshop.family_source(ctx.data).hash
    if environment:
        action["environment_catalog_hash"] = workshop.environment_source(ctx.data).hash
    if outcome:
        action["outcome_catalog_hash"] = workshop.outcome_source(ctx.data).hash
    if original_cost:
        action["original_cost_catalog_hash"] = workshop.original_cost_source(ctx.data).hash
    if r6:
        action["r6_catalog_hash"] = workshop.r6_source(ctx.data).hash
    if bonus:
        action["bonus_catalog_hash"] = workshop.bonus_source(ctx.data).hash
    _append_adoption(ctx, last, point, frame, action)
    morale.history(ctx)
    return {}


def inspect(ctx):
    source = workshop.source(ctx.data)
    last, frame = morale.history(ctx)
    adopted = last is not None and workshop.enabled(last.definition.get("production"))
    selected = last is not None and workshop.selection_enabled(last.definition.get("production"))
    family = last is not None and workshop.family_enabled(last.definition.get("production"))
    environment = last is not None and workshop.environment_enabled(last.definition.get("production"))
    outcome = last is not None and workshop.outcome_enabled(last.definition.get("production"))
    original_cost = last is not None and workshop.original_cost_enabled(last.definition.get("production"))
    r6 = last is not None and workshop.r6_enabled(last.definition.get("production"))
    bonus = last is not None and workshop.bonus_enabled(last.definition.get("production"))
    selection = getattr(ctx.data, "building_workshop_selection_catalog", None)
    family_catalog = getattr(ctx.data, "building_workshop_family_catalog", None)
    environment_catalog = getattr(ctx.data, "building_workshop_environment_catalog", None)
    outcome_catalog = getattr(ctx.data, "building_workshop_outcome_catalog", None)
    original_cost_catalog = getattr(ctx.data, "building_workshop_original_cost_catalog", None)
    r6_catalog = getattr(ctx.data, "building_r6_conditions_catalog", None)
    bonus_catalog = getattr(ctx.data, "building_workshop_bonus_catalog", None)
    result = {
        "adopted": adopted,
        "catalogHash": source.hash,
        "fixedSkills": len(source.supported),
        "unsupportedSkills": len(source.unsupported),
        "selectionAdopted": selected,
        "materialProbabilityAdopted": family,
        "materialProbabilityRules": len(family_catalog.rules) if family_catalog is not None else 0,
        "materialProbabilityCatalogHash": family_catalog.hash if family_catalog is not None else None,
        "environmentAdopted": environment,
        "environmentRules": len(environment_catalog.rules) if environment_catalog is not None else 0,
        "conditionalDormRecoveryRules": len(environment_catalog.dorm_rules) if environment_catalog is not None else 0,
        "environmentCatalogHash": environment_catalog.hash if environment_catalog is not None else None,
        "specifiedOutcomeAdopted": outcome,
        "specifiedOutcomeRules": len(outcome_catalog.rules) if outcome_catalog is not None else 0,
        "specifiedOutcomeCatalogHash": outcome_catalog.hash if outcome_catalog is not None else None,
        "originalCostProbabilityAdopted": original_cost,
        "originalCostProbabilityRules": len(original_cost_catalog.rules) if original_cost_catalog is not None else 0,
        "originalCostProbabilityCatalogHash": original_cost_catalog.hash if original_cost_catalog is not None else None,
        "r6Adopted": r6,
        "r6Rules": len(r6_catalog.rules) if r6_catalog is not None else 0,
        "r6WorkshopRules": sum(rule.room_type == "WORKSHOP" for rule in r6_catalog.rules.values()) if r6_catalog is not None else 0,
        "r6CatalogHash": r6_catalog.hash if r6_catalog is not None else None,
        "bonusAdopted": bonus,
        "bonusRules": len(bonus_catalog.rules) if bonus_catalog is not None else 0,
        "bonusCatalogHash": bonus_catalog.hash if bonus_catalog is not None else None,
        "specifiedMaterialRules": len(selection.rules) if selection is not None else 0,
        "specifiedCostProjectionImplemented": True,
        "fullWorkshopBuffProjectionImplemented": False,
        "selectionCatalogHash": selection.hash if selection is not None else None,
        "staffedSynthesisImplemented": True,
        "supportedProcessingScope": 'independent-counters-with-optional-prior-sources-positive-full-budget' if bonus
            else 'qualified-R6-conditions-with-optional-prior-sources-positive-full-budget' if r6
            else 'original-cost-probability-with-optional-prior-sources-positive-full-budget' if original_cost
            else 'specified-T3-outcomes-with-optional-prior-sources-positive-full-budget' if outcome
            else 'fixed-with-material-probability-and-optional-cost-selection-positive-full-budget'
            if family and not environment else 'exact-dorm-environment-with-optional-material-sources-positive-full-budget'
            if environment else 'fixed-and-specified-positive-full-budget' if selected else 'fixed-skills-positive-full-budget',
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
