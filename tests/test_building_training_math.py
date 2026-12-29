"""Training completion, mid-plan changes and AP boundaries with exact arithmetic."""

import copy
from fractions import Fraction

import pytest
from training_skills_fixture import UNIT, data, groups, instructor, tables

from terralocal.server.domain import building_training_math as training
from terralocal.server.domain.errors import DomainError


def forecast(*, catalog=None, member=None, work=260, seconds=500, rate=-1, target=1):
    return training.advance(data().catalog if catalog is None else catalog, trainee_char_id="student",
        target_level=target, instructor=instructor() if member is None else member,
        remaining_work=work, seconds=seconds, base_ap_rate=rate)


def test_completion_charges_only_working_time_and_preserves_inputs():
    member = instructor()
    before = copy.deepcopy(member)
    result = forecast(member=member)
    assert result.remaining_work == 0 and result.completed_after == result.worked_seconds == 200
    assert result.idle_seconds == 300 and result.instructor_ap == 24 * UNIT - 200
    assert len(result.segments) == 1 and result.segments[0].terms.speed == Fraction(13, 10)
    assert member == before


def test_without_assistant_work_continues_at_one_and_has_no_AP():
    result = training.advance(data().catalog, trainee_char_id="student", target_level=1,
        instructor=None, remaining_work=260, seconds=300, base_ap_rate=0)
    assert result.completed_after == 260 and result.idle_seconds == 40 and result.instructor_ap is None


def test_fatigue_and_zero_are_distinct_boundaries_before_training_finishes():
    result = forecast(member=instructor(ap=110))
    assert [segment.duration for segment in result.segments] == [100, 10, 120]
    assert [segment.terms.speed for segment in result.segments] == [Fraction(13, 10), 1, 1]
    assert [segment.ap_after for segment in result.segments] == [10, 0, 0]
    assert result.completed_after == 230 and result.idle_seconds == 270


def test_additional_cost_stops_at_fatigue_but_base_cost_continues():
    values = tables()
    groups(values, [("dual", 0, 1)])
    result = forecast(catalog=data(values).catalog, member=instructor(ap=110), work=155)
    first, second, third = result.segments
    assert first.duration == 50 and first.ap_rate == -2 and first.work_after == Fraction(155, 2)
    assert second.duration == 10 and second.ap_rate == -1 and second.ap_after == 0
    assert third.ap_rate == 0 and result.completed_after == Fraction(255, 2)


def test_zero_base_rate_keeps_threshold_balance_after_extra_cost_turns_off():
    values = tables()
    groups(values, [("dual", 0, 1)])
    result = forecast(catalog=data(values).catalog, member=instructor(ap=110), work=310, rate=0)
    assert [segment.duration for segment in result.segments] == [100, 155]
    assert result.instructor_ap == 10 and result.completed_after == 255


def test_inactive_plan_consumes_no_AP_even_over_long_offline_time():
    result = forecast(member=instructor(ap=UNIT), work=0, seconds=7 * 86400)
    assert result.completed_after == 0 and result.instructor_ap == UNIT
    assert result.worked_seconds == 0 and result.idle_seconds == 7 * 86400 and result.segments == ()


def test_fractional_completion_and_fatigue_do_not_round_or_gain_work():
    result = forecast(member=instructor(ap=Fraction(21, 2)), work=2, seconds=5)
    assert result.segments[0].duration == Fraction(1, 2)
    assert result.segments[0].work_after == Fraction(27, 20)
    assert result.completed_after == Fraction(37, 20)
    assert result.instructor_ap == Fraction(173, 20)


def test_split_observations_are_equivalent_without_restarting_progress_or_restoring_AP():
    catalog, member = data().catalog, instructor(ap=110)
    whole = forecast(catalog=catalog, member=member, work=260, seconds=180)
    first = forecast(catalog=catalog, member=member, work=260, seconds=Fraction(333, 7))
    second = forecast(catalog=catalog, member={**member, "ap": first.instructor_ap},
        work=first.remaining_work, seconds=180 - Fraction(333, 7))
    assert (whole.remaining_work, whole.instructor_ap) == (second.remaining_work, second.instructor_ap)
    assert first.worked_seconds + second.worked_seconds == 180


def test_replacing_assistant_and_external_base_rate_preserves_completed_work():
    catalog = data().catalog
    first = forecast(catalog=catalog, member=instructor(), work=500, seconds=100)
    old_ap = first.instructor_ap
    second = forecast(catalog=catalog, member=instructor(phase=1), work=first.remaining_work,
        seconds=100, rate=Fraction(-1, 2))
    assert first.remaining_work == 370 and second.remaining_work == 190
    assert old_ap == 24 * UNIT - 100 and second.instructor_ap == 24 * UNIT - 50


@pytest.mark.parametrize("field,value", [("remaining_work", True), ("remaining_work", 0.5),
    ("remaining_work", -1), ("seconds", True), ("seconds", -1), ("seconds", 0.5),
    ("base_ap_rate", True), ("base_ap_rate", 0.5), ("base_ap_rate", 1)])
def test_invalid_time_or_base_rate_is_rejected(field, value):
    args = {"trainee_char_id": "student", "target_level": 1, "instructor": instructor(),
        "remaining_work": 100, "seconds": 50, "base_ap_rate": -1}
    args[field] = value
    with pytest.raises(DomainError):
        training.advance(data().catalog, **args)


def test_absent_assistant_cannot_consume_a_fabricated_AP_balance():
    with pytest.raises(DomainError):
        training.advance(data().catalog, trainee_char_id="student", target_level=1,
            instructor=None, remaining_work=100, seconds=50, base_ap_rate=-1)


def test_late_zero_horizon_validates_identity_without_advancing_or_mutating():
    member = instructor(ap=10)
    result = forecast(member=member, seconds=0)
    assert result.remaining_work == 260 and result.instructor_ap == 10 and not result.segments
    assert result.completed_after is None
