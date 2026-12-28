"""Realized byproducts consume the same step's counter transition and random trace."""

import copy
from collections import deque

import pytest
from workshop_bonus_player_fixture import OWNER, UNIT, data, frame, tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.domain.errors import DomainError


def plan(subject, *, counts=(39, 79), phase=1, formula="build", times=1, trace=None, **extra):
    return processing.plan(subject, frame(), {"3": {"phase": phase, "level": 1}}, "w", formula, times,
        bonus=True, bonus_state={OWNER: list(counts)}, trace=trace, **extra).definition()


def test_failure_at_threshold_draws_exact_weighted_secondary_and_keeps_remainder():
    subject = data()
    value = plan(subject, trace=[{"success": 9, "outcome": 2}])
    assert value["schema"] == processing.BONUS_SCHEMA
    assert value["probability"] == {"numerator": 1, "denominator": 10}
    assert value["secondary"] == [{"id": "material", "type": "MATERIAL", "count": 2}]
    assert value["bonus_before"] == {OWNER: [39, 79]} and value["bonus_after"] == {OWNER: [3, 79]}
    assert value["bonus_plan"]["steps"][0]["guaranteed"] is True
    assert value["frame_after"]["workers"]["3"]["ap"] == {"numerator": 20 * UNIT, "denominator": 1}
    assert processing.replay(subject, value).definition() == value


def test_natural_success_preserves_pending_guarantee_and_does_not_double_output():
    value = plan(data(), trace=[{"success": 0, "outcome": 0}])
    assert value["bonus_before"] == value["bonus_after"] == {OWNER: [39, 79]}
    assert value["secondary"] == [{"id": "secondary", "type": "MATERIAL", "count": 1}]
    assert value["bonus_plan"]["steps"][0]["guaranteed"] is False


def test_all_natural_rolls_precede_realized_outputs_and_are_replayed_without_reroll():
    subject, tickets, draws = data(), deque([9, 0, 9, 0, 4]), []
    value = plan(subject, counts=(35, 72), times=3, randbelow=lambda upper: draws.append(upper) or tickets.popleft())
    assert draws == [10, 10, 10, 7, 7] and not tickets
    assert value["bonus_after"] == {OWNER: [3, 72]}
    assert [row["guaranteed"] for row in value["bonus_plan"]["steps"]] == [False, False, True]
    assert value["secondary"] == [{"id": "secondary", "type": "MATERIAL", "count": 1},
        {"id": "material", "type": "MATERIAL", "count": 2}]
    assert processing.replay(subject, value).definition() == value


@pytest.mark.parametrize("phase,after,guaranteed", [(0, [39, 79], False), (1, [39, 7], True)])
def test_karma_uses_qualified_second_skill_only(phase, after, guaranteed):
    value = plan(data(), phase=phase, formula="high", trace=[{"success": 9, "outcome": 0 if guaranteed else None}])
    assert value["bonus_after"] == {OWNER: after}
    assert value["bonus_plan"]["steps"][0]["guaranteed"] is guaranteed


@pytest.mark.parametrize("formula,cost", [("build", 4), ("skill", 2), ("chip", 2), ("self", 1), ("high", 8)])
def test_recipe_categories_keep_gross_payment_and_AP_when_guaranteed(formula, cost):
    subject = data()
    value = plan(subject, formula=formula, trace=[{"success": 9, "outcome": 0}])
    recipe = subject.building_workshop_catalog.recipe(formula)
    assert value["unit_ap_cost"] == {"numerator": cost * UNIT, "denominator": 1}
    assert value["gross_debits"][:len(recipe.costs)] == [{"id": row.item_id, "type": row.item_type, "count": row.count}
        for row in recipe.costs]
    assert value["primary"]["count"] == recipe.output.count and len(value["secondary"]) == 1


def test_optional_prior_sources_and_rebinding_preserve_full_bank_without_rewriting_v6():
    subject = data(tables(cause_level=3))
    qualified = {"3": {"char_id": OWNER, "phase": 0, "level": 1}}
    previous = source.context(subject, qualified, selection=True, family=True, environment=True, outcome=True, original_cost=True)
    legacy = processing.plan(subject, frame(), {"3": {"phase": 0, "level": 1}}, "w", "build", 1,
        trace=[{"success": 9, "outcome": None}], selection=True, family=True, environment=True, outcome=True, original_cost=True).definition()
    assert legacy["schema"] == processing.ORIGINAL_COST_SCHEMA
    current = source.context(subject, qualified, selection=True, family=True, environment=True, outcome=True, original_cost=True,
        bonus=True, bonus_state={OWNER: [39, 79]})
    wrapped = {"workshop_context": current}
    assert all(check(wrapped) for check in (source.selection_enabled, source.family_enabled, source.environment_enabled,
        source.outcome_enabled, source.original_cost_enabled, source.bonus_enabled))
    assert not source.r6_enabled(wrapped)
    rebound = source.rebind(subject, current, {"3": {"char_id": OWNER, "phase": 1, "level": 1}})
    assert rebound["bonus"] == current["bonus"] and previous["schema"] == source.ORIGINAL_COST_SCHEMA
    assert processing.replay(subject, legacy).definition() == legacy
    no_effect = plan(subject, phase=0, trace=[{"success": 9, "outcome": None}])
    assert no_effect["bonus_plan"] is None and no_effect["bonus_before"] == no_effect["bonus_after"]


@pytest.mark.parametrize("damage", ["before", "after", "kernel", "bool", "source", "legacy-plan"])
def test_altered_plan_is_rejected_even_with_identical_outputs(damage):
    subject, value = data(), plan(data(), trace=[{"success": 9, "outcome": 0}])
    if damage == "before":
        value["bonus_before"][OWNER][0] = 38
    elif damage == "after":
        value["bonus_after"][OWNER][0] = 2
    elif damage == "kernel":
        value["bonus_plan"]["steps"][0]["changes"][0]["gain"] = 3
    elif damage == "bool":
        value["bonus_plan"]["steps"][0]["guaranteed"] = 1
    elif damage == "source":
        value["bonus_catalog_hash"] = "other"
    else:
        value["schema"] = processing.SCHEMA
    with pytest.raises(DomainError):
        processing.replay(subject, value)


@pytest.mark.parametrize("damage", ["missing-bank", "boolean-bank", "insufficient-AP", "unknown-skill", "missing-pool"])
def test_invalid_counter_or_budget_source_fails_before_any_random_draw(damage):
    values, current = tables(), frame()
    before = {OWNER: [39, 79]}
    if damage == "missing-bank":
        before = None
    elif damage == "boolean-bank":
        before[OWNER][0] = True
    elif damage == "insufficient-AP":
        current["workers"]["3"]["ap"] = UNIT
    elif damage == "unknown-skill":
        add_buff(values, "unknown-counter-skill", "未知效果")
        values["building_data"]["chars"][OWNER]["buffChar"].append({"buffData": [
            {"buffId": "unknown-counter-skill", "cond": {"phase": 0, "level": 1}}]})
    else:
        values["building_data"]["workshopFormulas"]["build"].update(extraOutcomeRate=0, extraOutcomeGroup=[])
    frozen = copy.deepcopy(current)
    with pytest.raises(DomainError):
        processing.plan(data(values), current, {"3": {"phase": 1, "level": 1}}, "w", "build", 1,
            bonus=True, bonus_state=before, randbelow=lambda upper: pytest.fail("Invalid counter input drew randomness"))
    assert current == frozen
