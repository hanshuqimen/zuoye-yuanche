"""Strict counter replay preserves qualification, source and both counter endpoints."""

import copy
import json
from dataclasses import FrozenInstanceError

import pytest
from test_building_workshop_bonus import make
from workshop_bonus_fixture import OWNER, catalog

from terralocal.server.domain import building_workshop_bonus as bonus
from terralocal.server.domain.errors import DomainError


@pytest.mark.parametrize("before", [None, {}, {OWNER: [0]}, {OWNER: [0, 0, 0]}, {OWNER: (0, 0)},
    {OWNER: [True, 0]}, {OWNER: [-1, 0]}, {OWNER: [40, 0]}, {OWNER: [0, 80]}, {OWNER: [0.0, 0]},
    {OWNER: ["0", 0]}, {OWNER: [0, 0], "extra": [0, 0]}])
def test_missing_or_invalid_bank_is_rejected_without_mutating_input(before):
    frozen = copy.deepcopy(before)
    with pytest.raises(DomainError):
        bonus.plan(catalog(), OWNER, phase=1, level=1, formula_id="build", paid_ap_cost=3600,
            before=before, natural_successes=[False])
    assert before == frozen


@pytest.mark.parametrize("successes", [None, [], [0], [1], ["false"], [None], [False] * (bonus.MAX_STEPS + 1)])
def test_unbound_or_non_boolean_rolls_are_not_accepted(successes):
    with pytest.raises(DomainError):
        make(catalog(), (39, 72), successes=successes)


def test_plan_and_returned_bank_are_detached_from_all_callers():
    subject, before, successes = catalog(), {OWNER: [39, 72]}, [False, True]
    result = bonus.plan(subject, OWNER, phase=1, level=1, formula_id="build", paid_ap_cost=3600,
        before=before, natural_successes=successes)
    saved = result.definition()
    assert before == {OWNER: [39, 72]} and successes == [False, True]
    before[OWNER][0] = 0
    successes[0] = True
    altered = result.definition()
    altered["after"][OWNER][0] = 1
    assert result.definition() == saved
    with pytest.raises(FrozenInstanceError):
        result._definition = "{}"
    encoded = json.dumps(saved, ensure_ascii=False)
    assert bonus.replay(subject, json.loads(encoded)).definition() == saved


@pytest.mark.parametrize("damage", ["source", "schema", "qualification", "cost", "units", "before", "after",
    "gain", "guaranteed", "secondary", "natural-flag", "bool-counter", "extra"])
def test_replay_rejects_tampering_even_for_equal_secondary_output(damage):
    subject = catalog()
    value = make(subject, (39, 72))
    if damage == "source":
        value["catalog_hash"] = "other"
    elif damage == "schema":
        value["schema"] = "previous"
    elif damage == "qualification":
        value["quote"]["qualification"]["phase"] = 0
    elif damage == "cost":
        value["quote"]["paid_ap_cost"]["numerator"] += 1
    elif damage == "units":
        value["quote"]["display_units"] = 1
    elif damage in ("before", "after"):
        value[damage][OWNER][0] += 1
    elif damage == "gain":
        value["steps"][0]["changes"][0]["gain"] = 0
    elif damage == "guaranteed":
        value["steps"][0]["guaranteed"] = 1
    elif damage == "secondary":
        value["steps"][0]["produces_secondary"] = False
    elif damage == "natural-flag":
        value["natural_successes"][0] = 0
    elif damage == "bool-counter":
        value["after"][OWNER][0] = True
    else:
        value["arbitrary"] = "unknown"
    with pytest.raises(DomainError):
        bonus.replay(subject, value)


def test_another_data_version_cannot_replay_a_matching_numeric_result():
    value = make(catalog(), (39, 72))
    with pytest.raises(DomainError):
        bonus.replay(catalog(identity="other"), value)
