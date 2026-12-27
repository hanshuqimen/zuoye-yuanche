"""Exact AP, gross debits, weighted output and internal-ticket replay without save writes."""

import copy
import json
from collections import Counter
from fractions import Fraction
from types import SimpleNamespace

import pytest
from workshop_processing_fixture import UNIT, add_buff, data, frame, qualifications, tables

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain.errors import DomainError


def result(source=None, state=None, *, times=1, trace=None, recipe="build", qualified=None, randbelow=None):
    return processing.plan(
        data() if source is None else source,
        frame() if state is None else state,
        qualifications() if qualified is None else qualified,
        "w",
        recipe,
        times,
        trace=trace,
        randbelow=randbelow,
    )


def test_generated_results_are_saved_once_and_replay_exactly_without_drawing_again(monkeypatch):
    source, state, qualified = data(), frame(), qualifications()
    before = copy.deepcopy((state, qualified))
    stream, uppers = iter([0, 0, 9, 8, 4]), []

    def draw(upper):
        uppers.append(upper)
        return next(stream)

    monkeypatch.setattr(processing.secrets, "randbelow", draw)
    created = result(source, state, times=3, qualified=qualified)
    saved = json.loads(json.dumps(created.definition()))
    assert uppers == [50, 5, 50, 50, 5]
    assert saved["trace"] == [
        {"success": 0, "outcome": 0},
        {"success": 9, "outcome": None},
        {"success": 8, "outcome": 4},
    ]
    assert saved["secondary"] == [
        {"id": "secondary", "type": "MATERIAL", "count": 1},
        {"id": "material", "type": "MATERIAL", "count": 2},
    ]
    assert saved["gross_debits"] == [
        {"id": "material", "type": "MATERIAL", "count": 6},
        {"id": "4001", "type": "GOLD", "count": 21},
    ]
    assert saved["inventory_delta"] == {"4001": -21, "crafted": 3, "material": -4, "secondary": 1}
    assert saved["ap_debit"] == {"numerator": 6 * UNIT, "denominator": 1}
    after = morale._unpack(source.building_morale_rules, saved["frame_after"])
    assert after["workers"]["1"]["ap"] == 18 * UNIT
    assert after["workers"]["2"] == state["workers"]["2"]
    saved["trace"] = json.loads(json.dumps(saved["trace"]))
    assert result(source, state, times=3, trace=saved["trace"]).definition() == created.definition()
    assert uppers == [50, 5, 50, 50, 5] and (state, qualified) == before
    saved["frame_after"]["workers"].clear()
    assert created.definition()["frame_after"]["workers"]


def test_exhaustive_success_tickets_match_exact_rational_probability():
    source = data()
    outcomes = [
        result(source, trace=[{"success": ticket, "outcome": 0 if ticket < 9 else None}]).definition()[
            "secondary"
        ]
        for ticket in range(50)
    ]
    assert sum(bool(value) for value in outcomes) == 9


def test_all_weighted_tickets_select_the_declared_counts_and_both_interval_edges():
    source = data()
    outcomes = [
        result(source, trace=[{"success": 0, "outcome": ticket}]).definition()["secondary"][0]
        for ticket in range(5)
    ]
    assert Counter(value["id"] for value in outcomes) == {"secondary": 2, "material": 3}
    assert [value["count"] for value in outcomes] == [1, 1, 2, 2, 2]


def test_last_sufficient_craft_may_end_at_zero_and_unrelated_worker_ap_is_preserved():
    source, state = data(), frame(4 * UNIT)
    saved = result(source, state, times=2, trace=[{"success": 49, "outcome": None}] * 2).definition()
    after = morale._unpack(source.building_morale_rules, saved["frame_after"])
    assert after["workers"]["1"]["ap"] == 0 and state["workers"]["1"]["ap"] == 4 * UNIT
    assert after["workers"]["2"] == state["workers"]["2"]


def test_control_hourly_discount_does_not_reduce_instant_processing_cost():
    state = frame()
    state["rooms"]["c"] = {"kind": "CONTROL", "level": 1, "status": "WORKING", "comfort": 0}
    state["workers"]["2"].update(slot_id="c", index=0)
    saved = result(state=state, trace=[{"success": 49, "outcome": None}]).definition()
    assert saved["ap_debit"] == {"numerator": 2 * UNIT, "denominator": 1}
    assert saved["frame_before"]["workers"]["2"] == saved["frame_after"]["workers"]["2"]


def test_same_item_input_output_and_secondary_keep_gross_payment_independent_of_net_delta():
    saved = result(recipe="self", trace=[{"success": 0, "outcome": 4}]).definition()
    assert saved["gross_debits"] == [{"id": "material", "type": "MATERIAL", "count": 3}]
    assert saved["primary"] == {"id": "material", "type": "MATERIAL", "count": 2}
    assert saved["inventory_delta"] == {"material": 1}


def test_zero_probability_has_no_outcome_draw_and_cannot_replay_a_hidden_outcome():
    values = tables()
    values["building_data"]["workshopFormulas"]["build"]["extraOutcomeRate"] = 0
    source, uppers = data(values), []
    saved = result(source, randbelow=lambda upper: uppers.append(upper) or 0).definition()
    assert saved["secondary"] == [] and saved["trace"] == [{"success": 0, "outcome": None}]
    assert uppers == [1]
    with pytest.raises(DomainError):
        result(source, trace=[{"success": 0, "outcome": 0}])


@pytest.mark.parametrize(
    "trace",
    [
        [],
        [None],
        [{"success": 0}],
        [{"success": 0, "outcome": 0, "extra": 1}],
        [{"success": True, "outcome": 0}],
        [{"success": 0.0, "outcome": 0}],
        [{"success": -1, "outcome": 0}],
        [{"success": 50, "outcome": 0}],
        [{"success": 0, "outcome": None}],
        [{"success": 0, "outcome": True}],
        [{"success": 0, "outcome": -1}],
        [{"success": 0, "outcome": 5}],
        [{"success": 9, "outcome": 0}],
        "not-an-internal-list",
    ],
)
def test_invalid_internal_tickets_are_rejected_without_mutating_inputs(trace):
    state, qualified = frame(), qualifications()
    before = copy.deepcopy((state, qualified))
    with pytest.raises(DomainError) as raised:
        result(state=state, trace=trace, qualified=qualified)
    assert raised.value.code == "BUILDING_WORKSHOP_PROCESSING_INVALID"
    assert (state, qualified) == before


@pytest.mark.parametrize("damage", ["insufficient", "tired", "cross-tired", "zero-cost", "stopped"])
def test_unbound_budget_or_activity_rules_fail_before_any_random_draw(damage):
    values, state = tables(), frame()
    if damage == "insufficient":
        state["workers"]["1"]["ap"] = UNIT
    elif damage == "tired":
        state["workers"]["1"]["ap"] = 0
    elif damage == "cross-tired":
        values["building_data"]["tiredApThreshold"] = 7
        values["building_data"]["workshopFormulas"]["build"]["apCost"] = 1
        state["workers"]["1"]["ap"] = 8
    elif damage == "zero-cost":
        add_buff(values, "probability", "心情消耗为2的配方全部-2心情消耗")
    else:
        state["rooms"]["w"]["status"] = "STOPPED"
    draws = []
    before = copy.deepcopy(state)
    with pytest.raises(DomainError) as raised:
        result(
            data(values),
            state,
            times=2 if damage == "cross-tired" else 1,
            randbelow=lambda upper: draws.append(upper) or 0,
        )
    assert raised.value.status == 501 and not draws and state == before


@pytest.mark.parametrize(
    "damage",
    [
        "bool-count",
        "zero-count",
        "fractional-count",
        "qualification",
        "missing-worker",
        "version",
        "both-random-sources",
    ],
)
def test_invalid_sources_or_inputs_are_not_converted_to_success(damage):
    source, state, qualified, count = data(), frame(), qualifications(), 1
    kwargs = {"trace": [{"success": 49, "outcome": None}]}
    if damage == "bool-count":
        count = True
    elif damage == "zero-count":
        count = 0
    elif damage == "fractional-count":
        count = Fraction(1)
    elif damage == "qualification":
        qualified["1"]["extra"] = 1
    elif damage == "missing-worker":
        state["workers"]["1"].update(slot_id="", index=-1)
    elif damage == "version":
        source.building_morale_rules.data_hash = "another-version"
    else:
        kwargs["randbelow"] = lambda upper: 0
    with pytest.raises(DomainError):
        result(source, state, times=count, qualified=qualified, **kwargs)
    with pytest.raises(DomainError) as raised:
        result(SimpleNamespace(), state)
    assert raised.value.status == 501
