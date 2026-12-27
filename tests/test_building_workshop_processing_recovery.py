"""Full saved-plan validation, strict JSON types and bounded internal materialization."""

import copy
import json

import pytest
from pydantic import ValidationError
from workshop_processing_fixture import data, frame, qualifications

from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.building_workshop import Synthesis


def saved(source):
    plan = processing.plan(
        source,
        frame(),
        qualifications(),
        "w",
        "build",
        2,
        trace=[{"success": 0, "outcome": 4}, {"success": 9, "outcome": None}],
    )
    return json.loads(json.dumps(plan.definition()))


def test_complete_json_plan_replays_without_invoking_the_random_generator(monkeypatch):
    source = data()
    original = saved(source)
    before = copy.deepcopy(original)

    def forbidden(upper):
        raise AssertionError("saved-plan replay must not draw fresh random tickets")

    monkeypatch.setattr(processing.secrets, "randbelow", forbidden)
    assert processing.replay(source, original).definition() == original
    assert original == before


@pytest.mark.parametrize(
    "damage",
    [
        "schema",
        "extra",
        "policy",
        "data-version",
        "skill-version",
        "recipe-version",
        "worker-id",
        "active-buff",
        "probability",
        "ap-debit",
        "gross-debit",
        "primary",
        "secondary",
        "inventory-delta",
        "frame-after",
        "noncanonical-ap",
        "bool-ap",
        "wrong-qualification",
        "invalid-ticket",
        "non-dict",
    ],
)
def test_corrupt_complete_plan_is_rejected_instead_of_trusting_stored_derived_fields(damage):
    source = data()
    value = saved(source)
    if damage == "schema":
        value["schema"] = "other"
    elif damage == "extra":
        value["extra"] = 1
    elif damage == "policy":
        value["policy"]["native_consumption_verified"] = True
    elif damage == "data-version":
        value["data_hash"] = "other"
    elif damage == "skill-version":
        value["skill_catalog_hash"] = "other"
    elif damage == "recipe-version":
        value["workshop_catalog_hash"] = "other"
    elif damage == "worker-id":
        value["worker_id"] = "2"
    elif damage == "active-buff":
        value["active_buff_ids"] = []
    elif damage == "probability":
        value["probability"]["numerator"] += 1
    elif damage == "ap-debit":
        value["ap_debit"]["numerator"] += 1
    elif damage == "gross-debit":
        value["gross_debits"][0]["count"] -= 1
    elif damage == "primary":
        value["primary"]["count"] += 1
    elif damage == "secondary":
        value["secondary"][0]["id"] = "crafted"
    elif damage == "inventory-delta":
        value["inventory_delta"]["4001"] = 0
    elif damage == "frame-after":
        value["frame_after"]["workers"]["1"]["ap"]["numerator"] += 1
    elif damage == "noncanonical-ap":
        value["frame_before"]["workers"]["1"]["ap"]["numerator"] *= 2
        value["frame_before"]["workers"]["1"]["ap"]["denominator"] *= 2
    elif damage == "bool-ap":
        value["frame_before"]["workers"]["1"]["ap"]["denominator"] = True
    elif damage == "wrong-qualification":
        value["qualifications"]["1"]["phase"] = 20
    elif damage == "invalid-ticket":
        value["trace"][0]["success"] = 50
    else:
        value = []
    before = copy.deepcopy(value)
    with pytest.raises(DomainError) as raised:
        processing.replay(source, value)
    assert raised.value.code == "BUILDING_WORKSHOP_PROCESSING_INVALID"
    assert raised.value.status == 503 and value == before


def test_materialization_limit_rejects_oversized_batch_before_randomness():
    draws = []
    with pytest.raises(DomainError) as raised:
        processing.plan(
            data(),
            frame(),
            qualifications(),
            "w",
            "build",
            processing.MAX_STEPS + 1,
            randbelow=lambda upper: draws.append(upper) or 0,
        )
    assert raised.value.code == "BUILDING_WORKSHOP_BATCH_LIMIT" and not draws


def test_player_request_cannot_supply_internal_tickets_or_qualification_fields():
    for extra in ("trace", "randbelow", "qualifications", "ap_debit"):
        with pytest.raises(ValidationError):
            Synthesis.model_validate({"formulaId": "build", "times": 1, extra: []})
