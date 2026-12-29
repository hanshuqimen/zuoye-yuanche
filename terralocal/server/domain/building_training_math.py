"""Exact training work/AP segment, independent of persistent jobs and base clocks.

The caller supplies an already composed constant base AP rate for this segment.
Changes elsewhere in the base must cut the segment and recompose that rate.
"""

from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_skills import TrainingTerms, ratio

SCHEMA = "building-training-work-ap-segment-v1"


def _fraction(value):
    if type(value) not in (int, Fraction) or not 0 <= value <= 253_402_300_799:
        raise DomainError("TRAINING_ASSIST_CLOCK_INPUT", "训练工作量和时段必须是明确非负精确数值", 409)
    return Fraction(value)


@dataclass(frozen=True)
class Segment:
    duration: Fraction
    work_before: Fraction
    work_after: Fraction
    ap_before: Fraction | None
    ap_after: Fraction | None
    ap_rate: Fraction
    terms: TrainingTerms

    def definition(self):
        return {"duration": ratio(self.duration), "work_before": ratio(self.work_before),
            "work_after": ratio(self.work_after), "ap_before": ratio(self.ap_before) if self.ap_before is not None else None,
            "ap_after": ratio(self.ap_after) if self.ap_after is not None else None,
            "ap_rate": ratio(self.ap_rate), "terms": self.terms.definition()}


@dataclass(frozen=True)
class Forecast:
    remaining_work: Fraction
    instructor_ap: Fraction | None
    worked_seconds: Fraction
    idle_seconds: Fraction
    completed_after: Fraction | None
    segments: tuple[Segment, ...]

    def definition(self):
        return {"schema": SCHEMA, "remaining_work": ratio(self.remaining_work),
            "instructor_ap": ratio(self.instructor_ap) if self.instructor_ap is not None else None,
            "worked_seconds": ratio(self.worked_seconds), "idle_seconds": ratio(self.idle_seconds),
            "completed_after": ratio(self.completed_after) if self.completed_after is not None else None,
            "segments": [segment.definition() for segment in self.segments],
            "external_base_rate": "constant-only-within-caller-selected-segment", "native_consumption_verified": False}


def advance(catalog, *, trainee_char_id, target_level, instructor, remaining_work, seconds, base_ap_rate):
    work, horizon = _fraction(remaining_work), _fraction(seconds)
    if type(base_ap_rate) not in (int, Fraction) or base_ap_rate > 0 or base_ap_rate < -2_000_000_000:
        raise DomainError("TRAINING_ASSIST_AP_RATE", "助手基础心情变化需要明确非正精确速率", 409)
    if instructor is None and base_ap_rate != 0:
        raise DomainError("TRAINING_ASSIST_AP_RATE", "未进驻助手不能存在助手心情消耗", 409)
    catalog.quote(instructor, trainee_char_id=trainee_char_id, target_level=target_level, running=work > 0)
    current = dict(instructor) if instructor is not None else None
    segments, used = [], Fraction(0)
    completed = Fraction(0) if not work else None
    while used < horizon and work:
        terms = catalog.quote(current, trainee_char_id=trainee_char_id, target_level=target_level, running=True)
        ap = Fraction(current["ap"]) if current is not None else None
        rate = (Fraction(base_ap_rate) - terms.additional_ap_per_hour * catalog.display_factor / 3600
                if ap is not None and ap > 0 else Fraction(0))
        duration = min(horizon - used, work / terms.speed)
        if ap is not None and rate < 0:
            duration = min(duration, ap / -rate)
            if ap > catalog.tired_threshold:
                duration = min(duration, (ap - catalog.tired_threshold) / -rate)
        if duration <= 0 or len(segments) >= 4:
            raise DomainError("TRAINING_ASSIST_CLOCK_BOUNDARY", "训练协助计时边界不收敛", 503)
        after_work = work - duration * terms.speed
        after_ap = ap + duration * rate if ap is not None else None
        segments.append(Segment(duration, work, after_work, ap, after_ap, rate, terms))
        used += duration
        work = after_work
        if current is not None:
            current["ap"] = after_ap
        if not work:
            completed = used
    return Forecast(work, Fraction(current["ap"]) if current is not None else None,
        used, horizon - used, completed, tuple(segments))
