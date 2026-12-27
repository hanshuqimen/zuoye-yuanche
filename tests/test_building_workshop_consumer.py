"""Source-bound v8 adoption, legacy separation and persistence with live old consumers."""

import copy
import json

import pytest
from natural_building_fixture import command
from test_social_shop import rows
from workshop_consumer_fixture import make_runtime

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.domain import building_workshop_state as workshop
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def point(runtime):
    return command(runtime, manufacture._point)


@pytest.fixture
def runtime(tmp_path):
    value = make_runtime(tmp_path)
    yield value
    value.database.close()


def test_v8_is_explicit_and_appends_one_input_without_refilling_or_rewriting_old_versions(tmp_path):
    value = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        old, before, frame = point(value)
        old_versions = rows(value)["building_morale_versions"]
        command(value, lambda ctx: adoption.adopt(ctx, reason="One explicit fixed consumer"))
        last, after, updated = point(value)
        assert last.definition["schema"] == workshop.TRAJECTORY_SCHEMA
        assert before.frame == after.frame and frame == updated
        assert {k: v for k, v in after.production.items() if k != "workshop_context"} == before.production
        assert old.definition["schema"] == skills.HIRE_TRAJECTORY_SCHEMA
        saved_versions = rows(value)["building_morale_versions"]
        assert len(saved_versions) == len(old_versions) + 1
        assert [record for record in saved_versions if record[0] != last.id] == old_versions
        assert last.definition["command"]["workshop"]["op"] == "ADOPT"
        assert production.is_joint(last.definition) and production.is_hire(after.production)
        frozen = rows(value)
        with pytest.raises(DomainError) as raised:
            command(value, lambda ctx: adoption.adopt(ctx, reason="Cannot refill"))
        assert raised.value.status == 409 and rows(value) == frozen
    finally:
        value.database.close()


def test_supported_instant_skill_has_no_hourly_drain_and_old_mode_still_rejects_it(runtime):
    _, current, frame = point(runtime)
    forecast = production.forecast(runtime.data, frame, current.production, 100)
    assert forecast.frame["workers"]["3"]["ap"] == 3000
    assert forecast.frame["workers"]["2"]["ap"] < frame["workers"]["2"]["ap"]
    legacy = {
        key: copy.deepcopy(value) for key, value in current.production.items() if key != "workshop_context"
    }
    with pytest.raises(DomainError) as raised:
        production.forecast(runtime.data, frame, legacy, 0)
    assert raised.value.code == "BUILDING_SKILL_RULE_UNAVAILABLE"
    assert "workshop-fixed" in runtime.building_skill_effects_catalog.unsupported


def test_existing_consumers_match_legacy_forecast_and_exact_split_with_unassigned_workshop_baseline(runtime):
    _, current, frame = point(runtime)
    whole = production.forecast(runtime.data, frame, current.production, 100)
    first = production.forecast(runtime.data, frame, current.production, 31)
    split = production.forecast(runtime.data, first.frame, first.production, 69)
    assert split == whole
    legacy = {
        key: copy.deepcopy(value) for key, value in current.production.items() if key != "workshop_context"
    }
    baseline = copy.deepcopy(frame)
    baseline["workers"]["3"].update(slot_id="", index=-1)
    predicted = production.forecast(runtime.data, baseline, legacy, 100)
    assert {
        key: value for key, value in whole.production.items() if key != "workshop_context"
    } == predicted.production
    assert {key: whole.frame["workers"][key] for key in ("1", "2")} == {
        key: predicted.frame["workers"][key] for key in ("1", "2")
    }
    assert skills.details(runtime.data, frame, current.production, 0).policy.endswith("-workshop-v1")


def test_cold_recovery_preserves_v8_complete_user_and_every_table(runtime):
    expected = runtime.sync(runtime._test_token)["user"]
    frozen = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(runtime._test_token)["user"] == expected and rows(cold) == frozen
        assert point(cold)[0].definition["schema"] == workshop.TRAJECTORY_SCHEMA
    finally:
        cold.database.close()


def test_complete_context_is_bound_to_data_catalog_and_all_member_qualifications(runtime):
    _, current, frame = point(runtime)
    ctx = current.production["workshop_context"]
    expected = workshop.context(runtime.data, current.production["skill_context"]["qualifications"])
    assert ctx == expected and ctx["qualifications"]["3"]["level"] == 1
    ctx["qualifications"]["3"]["level"] = 3
    with pytest.raises(DomainError):
        skills.unpack(runtime.data, current.production)
    assert frame["workers"]["3"]["ap"] == 3000


@pytest.mark.parametrize("damage", ["data", "skill", "staff", "policy", "extra", "null", "qualification"])
def test_changed_consumer_context_does_not_silently_normalize_or_drop_fields(runtime, damage):
    _, current, frame = point(runtime)
    altered = copy.deepcopy(current.production)
    ctx = altered["workshop_context"]
    if damage == "data":
        ctx["data_hash"] = "other"
    elif damage == "skill":
        ctx["skill_catalog_hash"] = "other"
    elif damage == "staff":
        ctx["staff_catalog_hash"] = "other"
    elif damage == "policy":
        ctx["policy"]["unknown_active_skills"] = "ignore"
    elif damage == "extra":
        ctx["extra"] = 1
    elif damage == "null":
        altered["workshop_context"] = None
    else:
        ctx["qualifications"].pop("3")
    with pytest.raises(DomainError):
        production.forecast(runtime.data, frame, altered, 0)


def test_growth_rebinds_new_context_and_keeps_earlier_qualification_and_ap(runtime):
    previous, _, before = point(runtime)
    old = copy.deepcopy(previous.definition)

    def grow(ctx):
        ctx.operator(3).level = 3
        ctx.session.flush()
        morale.refresh(ctx)

    command(runtime, grow)
    last, current, frame = point(runtime)
    assert current.production["workshop_context"]["qualifications"]["3"]["level"] == 3
    assert last.definition["members"]["3"]["buff_ids"] == ["workshop-later"]
    assert previous.definition == old and previous.definition["members"]["3"]["level"] == 1
    assert before["workers"]["3"]["ap"] == frame["workers"]["3"]["ap"] == 3000


def test_manufacturing_collection_preserves_context_and_credit_to_old_queue(runtime):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at += 100
    command(runtime, morale.reconcile)
    _, before, _ = point(runtime)
    assert production.unpack(runtime.data, before.production)[0]["output_b"].output > 0
    command(runtime, lambda ctx: manufacture.collect(ctx, ["output_b"]))
    _, after, _ = point(runtime)
    assert after.production["workshop_context"] == before.production["workshop_context"]
    assert production.unpack(runtime.data, after.production)[0]["output_b"].output == 0


@pytest.mark.parametrize("reason", ["", " ", "bad\x00reason", "x" * 501, None])
def test_invalid_adoption_reason_rolls_back_every_table(tmp_path, reason):
    value = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        frozen = rows(value)
        with pytest.raises(DomainError):
            command(value, lambda ctx: adoption.adopt(ctx, reason=reason))
        assert rows(value) == frozen
    finally:
        value.database.close()


def test_full_context_json_roundtrip_is_canonical_and_readonly(runtime):
    _, current, frame = point(runtime)
    frozen = rows(runtime)
    decoded = json.loads(json.dumps(current.production))
    normalized = production.normalize(runtime.data, frame, decoded)
    assert normalized.production == current.production and normalized.frame == frame
    assert rows(runtime) == frozen
