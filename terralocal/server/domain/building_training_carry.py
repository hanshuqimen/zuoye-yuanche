"""Exact one-lesson carry state; placement, clock evidence and payment stay external.

This module never creates a paid job or changes a saved skill. Its immutable
state is intended for a version-bound joint-clock and transaction journal.
"""

import uuid
from dataclasses import dataclass, replace
from fractions import Fraction

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training_carry import CarryCatalog
from terralocal.server.gamedata.building_training_skills import ratio
from terralocal.server.json_values import same_json_value

SCHEMA = "building-training-carry-state-v1"
MAX = 253_402_300_799


def bad(message="训练继承状态、角色或单次训练来源不匹配"):
    return DomainError("TRAINING_CARRY_STATE_INVALID", message, 409)


def _number(value, *, positive=False):
    if type(value) not in (int, Fraction) or not (0 < value <= MAX if positive else 0 <= value <= MAX):
        raise bad()
    return Fraction(value)


def _ident(value):
    if (
        type(value) is not str
        or not value.isascii()
        or not value.isdigit()
        or str(int(value)) != value
        or not 1 <= int(value) <= 2_147_483_647
    ):
        raise bad()


def _uuid(value):
    try:
        if type(value) is not str or str(uuid.UUID(value)) != value:
            raise bad()
    except (ValueError, AttributeError) as error:
        raise bad() from error


@dataclass(frozen=True)
class Pair:
    slot_id: str
    trainer_id: str
    trainee_id: str
    char_id: str
    phase: int
    level: int
    rule_id: str

    def identity(self):
        return self.slot_id, self.trainer_id, self.trainee_id, self.char_id, self.rule_id

    def definition(self):
        return {
            name: getattr(self, name)
            for name in ("slot_id", "trainer_id", "trainee_id", "char_id", "phase", "level", "rule_id")
        }


@dataclass(frozen=True)
class Lesson:
    job_id: str
    trainee_id: str
    standard_work: Fraction

    def definition(self):
        return {
            "job_id": self.job_id,
            "trainee_id": self.trainee_id,
            "standard_work": ratio(self.standard_work),
        }


@dataclass(frozen=True)
class State:
    pair: Pair | None = None
    lesson: Lesson | None = None
    phase: str = "IDLE"
    elapsed: Fraction = Fraction(0)
    initial_credit: Fraction = Fraction(0)
    credit_rule_id: str | None = None
    generation: int = 0
    starts: int = 0


def validate(source, state):
    if type(source) is not CarryCatalog or type(state) is not State:
        raise bad()
    if (
        type(state.phase) is not str
        or state.phase not in {"IDLE", "RUNNING", "FINISHED"}
        or type(state.generation) is not int
        or not 0 <= state.generation <= MAX
        or type(state.starts) is not int
        or not 0 <= state.starts <= MAX
    ):
        raise bad()
    elapsed, credit = _number(state.elapsed), _number(state.initial_credit)
    pair = state.pair
    if pair is not None:
        if type(pair) is not Pair or type(pair.slot_id) is not str or not pair.slot_id:
            raise bad()
        _ident(pair.trainer_id)
        _ident(pair.trainee_id)
        _, rule_id = source.active_buffs(pair.char_id, phase=pair.phase, level=pair.level)
        if pair.trainer_id == pair.trainee_id or rule_id != pair.rule_id or rule_id is None:
            raise bad()
        if elapsed > source.rules[rule_id].assisted_seconds:
            raise bad()
    elif elapsed:
        raise bad()
    lesson = state.lesson
    if lesson is None:
        if state.phase != "IDLE" or elapsed or credit or state.credit_rule_id is not None or state.starts:
            raise bad()
    else:
        if (
            type(lesson) is not Lesson
            or state.phase == "IDLE"
            or not state.starts
            or type(lesson.job_id) is not str
        ):
            raise bad()
        _uuid(lesson.job_id)
        _ident(lesson.trainee_id)
        standard = _number(lesson.standard_work, positive=True)
        if state.credit_rule_id is None:
            if credit:
                raise bad()
        elif (
            type(state.credit_rule_id) is not str
            or state.credit_rule_id not in source.rules
            or credit != standard * source.rules[state.credit_rule_id].initial_progress
        ):
            raise bad()
        if (
            pair is not None
            and (state.phase == "RUNNING" or elapsed)
            and pair.trainee_id != lesson.trainee_id
        ):
            raise bad()
    return state


def ready(source, state):
    validate(source, state)
    return state.pair is not None and state.elapsed >= source.rules[state.pair.rule_id].assisted_seconds


def rebind(source, state, pair):
    validate(source, state)
    if pair is not None and type(pair) is not Pair:
        raise bad()
    unchanged = (
        state.pair is None
        and pair is None
        or state.pair is not None
        and pair is not None
        and state.pair.identity() == pair.identity()
    )
    result = replace(
        state,
        pair=pair,
        elapsed=state.elapsed if unchanged else Fraction(0),
        generation=state.generation if unchanged else state.generation + 1,
    )
    return validate(source, result)


def begin(source, state, lesson):
    validate(source, state)
    if type(lesson) is not Lesson:
        raise bad()
    if state.phase == "RUNNING" or state.lesson is not None and state.lesson.job_id == lesson.job_id:
        raise bad("训练任务正在进行或重复使用上一次任务身份")
    credit_rule = state.pair.rule_id if ready(source, state) else None
    credit = (
        _number(lesson.standard_work, positive=True) * source.rules[credit_rule].initial_progress
        if credit_rule is not None
        else Fraction(0)
    )
    result = replace(
        state,
        lesson=lesson,
        phase="RUNNING",
        elapsed=Fraction(0),
        initial_credit=credit,
        credit_rule_id=credit_rule,
        starts=state.starts + 1,
    )
    return validate(source, result)


def advance(source, state, duration, *, assisting):
    validate(source, state)
    duration = _number(duration)
    if type(assisting) is not bool:
        raise bad("累计时段必须有明确的协助状态，不能默认有资格")
    if not assisting or state.phase != "RUNNING" or state.pair is None:
        return state
    elapsed = min(source.rules[state.pair.rule_id].assisted_seconds, state.elapsed + duration)
    return validate(source, replace(state, elapsed=elapsed))


def finish(source, state, job_id, *, remaining_work):
    validate(source, state)
    if (
        state.lesson is None
        or state.lesson.job_id != job_id
        or _number(remaining_work) != 0
        or state.phase not in {"RUNNING", "FINISHED"}
    ):
        raise bad("只有当前训练工作量归零后才能关闭这次累计")
    return validate(source, replace(state, phase="FINISHED"))


def pack(source, state):
    validate(source, state)
    return {
        "schema": SCHEMA,
        "data_hash": source.data_hash,
        "ordinary_catalog_hash": source.ordinary.hash,
        "carry_catalog_hash": source.hash,
        "pair": state.pair.definition() if state.pair is not None else None,
        "lesson": state.lesson.definition() if state.lesson is not None else None,
        "phase": state.phase,
        "elapsed": ratio(state.elapsed),
        "initial_credit": ratio(state.initial_credit),
        "credit_rule_id": state.credit_rule_id,
        "generation": state.generation,
        "starts": state.starts,
    }


def _ratio(value):
    if (
        type(value) is not dict
        or set(value) != {"numerator", "denominator"}
        or type(value["numerator"]) is not int
        or type(value["denominator"]) is not int
        or value["numerator"] < 0
        or value["denominator"] < 1
    ):
        raise bad()
    result = Fraction(**value)
    if ratio(result) != value:
        raise bad("累计时长必须为明确的规范精确分数")
    return result


def unpack(source, value):
    try:
        if (
            type(value) is not dict
            or set(value)
            != {
                "schema",
                "data_hash",
                "ordinary_catalog_hash",
                "carry_catalog_hash",
                "pair",
                "lesson",
                "phase",
                "elapsed",
                "initial_credit",
                "credit_rule_id",
                "generation",
                "starts",
            }
            or value["schema"] != SCHEMA
            or value["data_hash"] != source.data_hash
            or value["ordinary_catalog_hash"] != source.ordinary.hash
            or value["carry_catalog_hash"] != source.hash
        ):
            raise bad()
        pair, lesson = value["pair"], value["lesson"]
        if pair is not None:
            if type(pair) is not dict or set(pair) != {
                "slot_id",
                "trainer_id",
                "trainee_id",
                "char_id",
                "phase",
                "level",
                "rule_id",
            }:
                raise bad()
            pair = Pair(**pair)
        if lesson is not None:
            if type(lesson) is not dict or set(lesson) != {"job_id", "trainee_id", "standard_work"}:
                raise bad()
            lesson = Lesson(lesson["job_id"], lesson["trainee_id"], _ratio(lesson["standard_work"]))
        return validate(
            source,
            State(
                pair,
                lesson,
                value["phase"],
                _ratio(value["elapsed"]),
                _ratio(value["initial_credit"]),
                value["credit_rule_id"],
                value["generation"],
                value["starts"],
            ),
        )
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as error:
        raise bad() from error


def apply(source, state, command):
    """Replay explicit journal inputs; their placement/time/payment proof is external."""
    try:
        if type(command) is not dict:
            raise bad()
        operation = command.get("op")
        if operation == "ASSIGN" and set(command) == {"op", "pair"}:
            value = command["pair"]
            if value is not None and (
                type(value) is not dict
                or set(value)
                != {"slot_id", "trainer_id", "trainee_id", "char_id", "phase", "level", "rule_id"}
            ):
                raise bad()
            return rebind(source, state, Pair(**value) if value is not None else None)
        if operation == "START" and set(command) == {"op", "lesson"}:
            value = command["lesson"]
            if type(value) is not dict or set(value) != {"job_id", "trainee_id", "standard_work"}:
                raise bad()
            return begin(
                source, state, Lesson(value["job_id"], value["trainee_id"], _ratio(value["standard_work"]))
            )
        if operation == "ADVANCE" and set(command) == {"op", "duration", "assisting"}:
            return advance(source, state, _ratio(command["duration"]), assisting=command["assisting"])
        if operation == "FINISH" and set(command) == {"op", "job_id", "remaining_work"}:
            return finish(source, state, command["job_id"], remaining_work=_ratio(command["remaining_work"]))
        raise bad("训练继承记录包含未知或不完整的操作")
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError) as error:
        raise bad() from error


def verify(source, before, command, claimed):
    expected = apply(source, before, command)
    unpack(source, claimed)
    if not same_json_value(pack(source, expected), claimed):
        raise bad("训练继承结果与明确的前态、操作和时段不一致")
    return expected
