"""A shared condition snapshot feeds real clock metrics without rewriting the global fixed catalog."""

import copy
from fractions import Fraction

import pytest
from building_r6_fixture import CHARACTERS, IDS, UNIT, data, frame, tables

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_r6_conditions import R6Conditions


def compose(subject, current, qualified, *, formula="made-gold"):
    return effects.compose(subject, current, qualified, {"m": formula} if "m" in current["rooms"] else {},
        workshop_enabled=True, workshop_r6_enabled=True)


def test_joint_metrics_use_one_complete_snapshot(monkeypatch):
    subject = data()
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True)
    old_frame, old_catalog = copy.deepcopy(current), copy.deepcopy(subject.building_skill_effects_catalog.definition)
    calls, original = [], R6Conditions.state

    def snapshot(self, actual_frame, actual_qualified):
        calls.append(1)
        return original(self, actual_frame, actual_qualified)

    monkeypatch.setattr(R6Conditions, "state", snapshot)
    result = compose(subject, current, qualified)
    assert len(calls) == 1 and not result.unsupported
    assert result.rooms["h"].hire_speed == Fraction(9, 20)
    assert result.rooms["m"].manufacture_speed == Fraction(1, 5) and result.rooms["m"].manufacture_capacity == 6
    assert result.rooms["q"].meeting_speed == Fraction(3, 20)
    for key in ("ash", "tachanka", "zima", "istina", "gummy"):
        assert result.ap_rate_delta[IDS[key]] == Fraction(UNIT, 3600) * Fraction(1, 5)
    assert result.ap_rate_delta[IDS["blitz"]] == 0 and current == old_frame
    assert subject.building_skill_effects_catalog.definition == old_catalog


def test_each_student_and_R6_recovery_provider_contributes_to_its_room():
    current, qualified = frame(("ash", "tachanka", "rosa", "zima", "gummy"))
    result = compose(data(), current, qualified)
    for key in ("ash", "tachanka", "rosa", "zima", "gummy"):
        assert result.ap_rate_delta[IDS[key]] == Fraction(UNIT, 3600) * Fraction(7, 20)
    assert result.ap_rate_delta[IDS["outside"]] == 0


def test_four_original_R6_providers_can_make_control_AP_positive():
    values = tables()
    # Preserve the real table's -0.05 displayed AP/hour per active control worker.
    # The inherited instant-processing fixture deliberately has no base reduction.
    factor = 20 * UNIT
    values["building_data"]["manpowerDisplayFactor"] = factor
    values["building_data"]["controlData"]["basicCostBuff"] = -1
    for row in values["building_data"]["chars"].values():
        row["maxManpower"] *= 20
    for row in values["building_data"]["workshopFormulas"].values():
        row["apCost"] *= 20
    subject = data(values)
    current, qualified = frame(("ash", "blitz", "tachanka", "doc"))
    current["workers"][IDS["frost"]].update(slot_id="c", index=4)
    result = compose(subject, current, qualified)
    base = morale.base_rates(subject.building_morale_rules, current)
    hourly = Fraction(factor, 3600)
    for key in ("ash", "blitz", "tachanka", "frost", "doc"):
        assert base[IDS[key]] == -Fraction(3, 4) * hourly
        assert result.ap_rate_delta[IDS[key]] == hourly
        assert base[IDS[key]] + result.ap_rate_delta[IDS[key]] == Fraction(1, 4) * hourly


def test_stopped_consumers_keep_nominal_capacity_and_speed_for_normalization():
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True)
    for slot in ("m", "h", "q"):
        current["rooms"][slot]["status"] = "STOPPED"
    result = compose(data(), current, qualified)
    assert result.rooms["m"].manufacture_capacity == 6 and result.rooms["m"].manufacture_speed == Fraction(1, 5)
    assert result.rooms["h"].hire_speed == Fraction(9, 20) and result.rooms["q"].meeting_speed == Fraction(3, 20)


def test_manufacture_speed_follows_declared_targets_but_capacity_is_independent():
    values = tables()
    values["building_data"]["manufactFormulas"]["authored-chip"] = {
        **copy.deepcopy(values["building_data"]["manufactFormulas"]["made-gold"]),
        "formulaId": "authored-chip", "formulaType": "F_ASC", "buffType": "M_ASC"}
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True)
    result = compose(data(values), current, qualified, formula="authored-chip")
    assert result.rooms["m"].manufacture_speed == 0 and result.rooms["m"].manufacture_capacity == 6


@pytest.mark.parametrize("mode", ["locked", "stopped", "tired"])
def test_no_active_provider_keeps_only_each_consumer_base_effect(mode):
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True,
        phases={"ash": 1, "tachanka": 1} if mode == "locked" else None,
        ap={"ash": 0, "tachanka": 0} if mode == "tired" else None, operating=mode != "stopped")
    result = compose(data(), current, qualified)
    assert result.rooms["h"].hire_speed == Fraction(1, 5)
    assert result.rooms["m"].manufacture_capacity == 0 and result.rooms["m"].manufacture_speed == Fraction(1, 5)
    assert result.rooms["q"].meeting_speed == Fraction(1, 20)


def test_tired_consumers_have_no_skill_benefit_and_do_not_hide_missing_sources():
    current, qualified = frame(("ash", "tachanka", "zima", "istina", "gummy"), consumers=True,
        ap={"blitz": 0, "fuze": 0, "iana": 0})
    result = compose(data(), current, qualified)
    assert result.rooms["h"].hire_speed == 0 and result.rooms["m"].manufacture_capacity == 0
    assert result.rooms["m"].manufacture_speed == 0 and result.rooms["q"].meeting_speed == 0


def test_other_unknown_control_skill_is_not_skipped_as_part_of_the_group():
    values = tables()
    ident = "authored-r6-unrelated-unknown"
    values["building_data"]["buffs"][ident] = {"buffId": ident, "buffName": "Authored unknown", "roomType": "CONTROL",
        "buffCategory": "FUNCTION", "description": "另一种未声明的全局累计效果", "efficiency": 0, "targets": []}
    values["building_data"]["chars"][CHARACTERS["ela"]]["buffChar"] = [{"buffData": [
        {"buffId": ident, "cond": {"phase": 0, "level": 1}}]}]
    current, qualified = frame(("ash", "ela"))
    with pytest.raises(DomainError) as error:
        compose(data(values), current, qualified)
    assert error.value.code == "BUILDING_SKILL_RULE_UNAVAILABLE"


def test_source_is_explicit_and_cross_object_or_cross_version_source_is_rejected():
    subject = data()
    current, qualified = frame(("ash",))
    with pytest.raises(DomainError):
        effects.compose(subject, current, qualified, workshop_enabled=True)
    for other in (data(), data(identity="other-r6-source")):
        subject.building_r6_conditions_catalog = other.building_r6_conditions_catalog
        with pytest.raises(DomainError) as error:
            compose(subject, current, qualified)
        assert error.value.code == "BUILDING_R6_SOURCE_REQUIRED"
    with pytest.raises(DomainError):
        effects.compose(data(), current, qualified, workshop_r6_enabled=True)
