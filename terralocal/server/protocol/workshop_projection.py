"""REA-declared CostFormula field for the bound specified-material consumer only."""

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError


def snapshot(ctx):
    last, root = morale.history(ctx)
    if last is None or not source.selection_enabled(last.definition.get("production")):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    predicted = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    catalog, skills = source.selection_source(ctx.data), source.source(ctx.data)
    frame = predicted.frame
    qualified = predicted.production["workshop_context"]["qualifications"]
    result = {}
    for slot, room in frame["rooms"].items():
        if room["kind"] != "WORKSHOP":
            continue
        workers = [(ident, value) for ident, value in frame["workers"].items() if value["slot_id"] == slot]
        if len(workers) > 1:
            raise DomainError("BUILDING_WORKSHOP_PROJECTION_INVALID", "加工站预览人数与实际设施不匹配", 503)
        formulas = set()
        if workers and workers[0][1]["ap"] > ctx.data.building_morale_rules.tired_threshold:
            ident, worker = workers[0]
            member = qualified[ident]
            buffs = skills.staff.active_buffs(worker["char_id"], phase=member["phase"], level=member["level"], room_id="WORKSHOP")
            for buff in buffs:
                if buff["buffId"] not in catalog.rules:
                    continue
                for formula in catalog.rules[buff["buffId"]].formula_ids:
                    if catalog.quote(buff["buffId"], formula)["selected"]:
                        recipe = catalog.workshop.recipe(formula)
                        terms = skills.terms(worker["char_id"], phase=member["phase"], level=member["level"], recipe=recipe, selection=catalog,
                            family=source.family_source(ctx.data) if source.family_enabled(predicted.production) else None,
                            environment=source.environment_source(ctx.data) if source.environment_enabled(predicted.production) else None,
                            frame=frame if source.environment_enabled(predicted.production) or source.r6_enabled(predicted.production) else None,
                            outcome=source.outcome_source(ctx.data) if source.outcome_enabled(predicted.production) else None,
                            original_cost=source.original_cost_source(ctx.data) if source.original_cost_enabled(predicted.production) else None,
                            r6=source.r6_source(ctx.data) if source.r6_enabled(predicted.production) else None,
                            qualifications={key: {name: value[name] for name in ('phase', 'level')} for key, value in qualified.items()}
                                if source.r6_enabled(predicted.production) else None,
                            bonus=source.bonus_source(ctx.data) if source.bonus_enabled(predicted.production) else None)
                        if terms.ap_cost != recipe.ap_cost - catalog.display_factor:
                            raise DomainError("BUILDING_WORKSHOP_PROJECTION_INVALID", "指定材料预览与实际加工成本不一致", 503)
                        formulas.add(formula)
        result[slot] = {"formulaIds": sorted(formulas), "reduction": catalog.display_factor} if formulas else None
    return result


def bonus_snapshot(ctx):
    """Project only the adopted bank and owned characters; observation never initializes it."""
    from terralocal.server.persistence import models as m

    last, root = morale.history(ctx)
    if last is None or not source.bonus_enabled(last.definition.get("production")):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    predicted = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    bank = source.bonus_source(ctx.data).validate(predicted.production["workshop_context"]["bonus"])
    owned = {row.char_id for row in ctx.rows(m.Operator)}
    return {char_id: counters for char_id, counters in bank.items() if char_id in owned}
