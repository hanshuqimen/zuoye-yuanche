"""A validated training work item for the existing joint base/AP clock.

This pure consumer has no authority to assign operators, debit mastery materials
or update a saved skill. Those require separate version-bound transactions.
"""

from dataclasses import dataclass, replace
from fractions import Fraction

from terralocal.server.domain import building_training_carry as carry
from terralocal.server.domain.building_training_carry import State as CarryState
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_training import catalog as training_catalog
from terralocal.server.gamedata.building_training_skills import ratio

SCHEMA = "building-training-joint-work-v1"
CARRY_SCHEMA = "building-training-joint-work-v2"
GROUP_SCHEMA = "building-training-joint-work-v3"
WORLDLY_SCHEMA = "building-training-joint-work-v4"


def bad(message="训练共同时间轴的位置、工作量或技能来源不匹配"):
    return DomainError("BUILDING_TRAINING_CLOCK_INPUT", message, 409)


@dataclass(frozen=True)
class Work:
    skill_index: int
    initial_level: int
    remaining_work: Fraction

    def definition(self):
        return {"skill_index": self.skill_index, "initial_level": self.initial_level,
            "remaining_work": ratio(self.remaining_work)}


@dataclass(frozen=True)
class Station:
    slot_id: str
    trainer_id: str | None
    trainee_id: str | None
    work: Work | None
    carry: CarryState | None = None
    groups: bool = False
    worldly: bool = False

    def definition(self, *, data=None):
        result = {"schema": SCHEMA, "slot_id": self.slot_id, "trainer_id": self.trainer_id,
            "trainee_id": self.trainee_id, "work": self.work.definition() if self.work is not None else None}
        if self.carry is not None:
            result.update(schema=CARRY_SCHEMA, carry=carry.pack(carry_source(data), self.carry))
        if self.groups:
            result.update(schema=GROUP_SCHEMA, carry=carry.pack(carry_source(data), self.carry) if self.carry is not None else None)
        if self.worldly:
            result.update(schema=WORLDLY_SCHEMA, groups=self.groups,
                carry=carry.pack(carry_source(data), self.carry) if self.carry is not None else None)
        return result


def _ident(value):
    if value is None:
        return
    if (type(value) is not str or not value.isascii() or not value.isdigit() or str(int(value)) != value
            or not 1 <= int(value) <= 2_147_483_647):
        raise bad()


def source(data):
    result = getattr(data, "building_training_skill_catalog", None)
    if result is None:
        raise DomainError("BUILDING_TRAINING_SOURCE_REQUIRED", "训练共同时间轴缺少独立技能目录", 501)
    return result


def carry_source(data):
    result = getattr(data, "building_training_carry_catalog", None)
    if result is None or result.ordinary.hash != source(data).hash:
        raise DomainError("BUILDING_TRAINING_CARRY_SOURCE", "训练继承需要同版独立完整技能来源", 501)
    return result


def group_source(data):
    result = getattr(data, "building_training_group_catalog", None)
    if result is None or result.ordinary.hash != source(data).hash:
        raise DomainError("BUILDING_TRAINING_GROUP_SOURCE", "群体训练需要同版独立术语及成员来源", 501)
    return result


def worldly_source(data):
    result = getattr(data, 'building_worldly_catalog', None)
    if result is None or result.ordinary.hash != source(data).hash:
        raise DomainError('BUILDING_TRAINING_WORLDLY_SOURCE', '烟火训练需要同版完整依赖来源', 501)
    return result


def assistant_source(data, member, *, groups=False, carrying=False, worldly=False):
    if worldly and member is not None and worldly_source(data).handles_training(**member):
        return worldly_source(data)
    if groups and member is not None and group_source(data).handles(**member):
        return group_source(data)
    return carry_source(data) if carrying else source(data)


def pair(data, station, members):
    catalog = carry_source(data)
    if station.trainer_id is None or station.trainee_id is None:
        return None
    member = members[station.trainer_id]
    if station.worldly and worldly_source(data).handles_training(**member):
        worldly_source(data).active_buffs(**member)
        return None  # This assistant cannot accumulate another operator's carry.
    if station.groups and group_source(data).handles(**member):
        group_source(data).active_buffs(**member)
        return None  # A group effect never accumulates another operator's carry.
    _, rule = catalog.active_buffs(**member)
    return (carry.Pair(station.slot_id, station.trainer_id, station.trainee_id,
        member["char_id"], member["phase"], member["level"], rule) if rule is not None else None)


def relocate(data, station, trainer_id, trainee_id, members):
    updated = replace(station, trainer_id=trainer_id, trainee_id=trainee_id)
    if station.carry is not None:
        updated = replace(updated, carry=carry.rebind(carry_source(data), station.carry, pair(data, updated, members)))
    return updated


def enable_carry(data, station, members, *, job_id=None):
    """Explicit adoption starts at zero; old elapsed time is never backfilled."""
    if station.carry is not None:
        raise bad("训练继承消费者已经启用")
    catalog = carry_source(data)
    meter = carry.rebind(catalog, carry.State(), pair(data, station, members))
    if station.work is not None:
        raw = standard(data).skill(members[station.trainee_id]["char_id"],
            station.work.skill_index, station.work.initial_level)
        meter = carry.begin(catalog, meter, carry.Lesson(job_id, station.trainee_id, Fraction(raw["duration"])))
        if station.work.remaining_work == 0:
            meter = carry.finish(catalog, meter, job_id, remaining_work=0)
    elif job_id is not None:
        raise bad()
    return replace(station, carry=meter)


def enable_groups(data, station):
    """Adopt only at a replayable zero-time boundary; keep all paid work."""
    if station.groups:
        raise bad("训练群体消费者已经启用")
    group_source(data)
    return replace(station, groups=True)


def enable_worldly(data, station):
    if station.worldly:
        raise bad('训练烟火消费者已经启用')
    worldly_source(data)
    return replace(station, worldly=True)


def begin(data, station, *, job_id, skill_index, initial_level, standard_work):
    if station.work is not None:
        raise bad("训练计划未关闭，不能重复开训")
    meter = station.carry
    credit = Fraction(0)
    if meter is not None:
        meter = carry.begin(carry_source(data), meter,
            carry.Lesson(job_id, station.trainee_id, Fraction(standard_work)))
        credit = meter.initial_credit
    return replace(station, work=Work(skill_index, initial_level, Fraction(standard_work) - credit), carry=meter)


def standard(data):
    result = getattr(data, "training_catalog", None) or training_catalog(data)
    if result is None or result.data_hash != source(data).data_hash:
        raise DomainError("BUILDING_TRAINING_CLOCK_SOURCE", "训练工作量缺少同版标准材料/时长来源", 503)
    return result


def bind(data, station, members, room_level):
    """Validate source/qualification inputs without inventing an AP frame."""
    if (type(station) is not Station or type(station.slot_id) is not str
            or type(station.groups) is not bool or type(station.worldly) is not bool):
        raise bad()
    _ident(station.trainer_id)
    _ident(station.trainee_id)
    if station.trainer_id is not None and station.trainer_id == station.trainee_id:
        raise bad("同一持有实例不能同时训练和协助")
    for ident in (station.trainer_id, station.trainee_id):
        if ident is None:
            continue
        qualification = members.get(ident) if type(members) is dict else None
        if (type(qualification) is not dict or set(qualification) != {"char_id", "phase", "level"}
                or type(qualification["phase"]) is not int or type(qualification["level"]) is not int):
            raise bad("训练资格需要明确整数阶段和等级")
        data.building_staff_catalog.validate_qualification(**qualification)
    skills, morale = source(data), data.building_morale_rules
    if station.groups:
        group_source(data)
    if station.worldly:
        worldly_source(data)
    if (skills.data_hash != morale.data_hash or skills.display_factor != morale.display_factor
            or skills.tired_threshold != morale.tired_threshold):
        raise DomainError("BUILDING_TRAINING_CLOCK_SOURCE", "训练和心情不是同版来源", 503)
    if station.trainer_id is not None:
        member = members[station.trainer_id]
        assistant_source(data, member, groups=station.groups, carrying=station.carry is not None,
            worldly=station.worldly).active_buffs(**member)
    if station.carry is not None:
        carry.validate(carry_source(data), station.carry)
        if station.carry.pair != pair(data, station, members):
            raise bad("训练继承累计没有绑定当前双方及完整资格")
    room = standard(data).room(station.slot_id, room_level)
    if station.work is None:
        if station.carry is not None and station.carry.phase == "RUNNING":
            raise bad()
        return station
    if type(station.work) is not Work or station.trainee_id is None:
        raise bad()
    work, ident = station.work, station.trainee_id
    definition = standard(data).skill(members[ident]["char_id"], work.skill_index, work.initial_level)
    if (type(work.remaining_work) not in (int, Fraction) or not 0 <= work.remaining_work <= definition["duration"]
            or definition["target_level"] > room["specialization_limit"]):
        raise bad("训练剩余工作量或目标专精阶段不在匹配来源内")
    qualification = members[ident]
    condition = definition["source"]["unlockCond"]
    phase = condition["phase"]
    if type(phase) is str and phase in {"PHASE_0", "PHASE_1", "PHASE_2"}:
        phase = int(phase[-1])
    if (qualification["phase"] < 2
            or (qualification["phase"], qualification["level"]) < (phase, condition["level"])):
        raise bad("学员未达到匹配的精英二专精资格")
    if station.carry is not None:
        meter = station.carry
        if (meter.lesson is None or meter.lesson.trainee_id != station.trainee_id
                or meter.lesson.standard_work != definition["duration"]
                or meter.phase != ("RUNNING" if work.remaining_work else "FINISHED")
                or work.remaining_work + meter.initial_credit > definition["duration"]):
            raise bad("训练继承的任务、初始工作量或完成状态不匹配")
    return replace(station, work=replace(work, remaining_work=Fraction(work.remaining_work)))


def validate(data, frame, qualifications, station):
    if type(station) is not Station:
        raise bad()
    _ident(station.trainer_id)
    _ident(station.trainee_id)
    rooms = {slot: room for slot, room in frame["rooms"].items() if room["kind"] == "TRAINING"}
    if set(rooms) != {station.slot_id}:
        raise bad("训练消费者需要匹配唯一的实际训练室")
    actual = {worker["index"]: ident for ident, worker in frame["workers"].items() if worker["slot_id"] == station.slot_id}
    expected = {index: ident for index, ident in enumerate((station.trainer_id, station.trainee_id)) if ident is not None}
    if actual != expected or any(ident not in qualifications for ident in expected.values()):
        raise bad("训练角色和已绑定的进驻位置不一致")
    members = {}
    for ident in expected.values():
        qualification = qualifications[ident]
        if type(qualification) is not dict or set(qualification) != {"phase", "level"}:
            raise bad()
        members[ident] = {"char_id": frame["workers"][ident]["char_id"], **qualification}
    result = bind(data, station, members, rooms[station.slot_id]["level"])
    if station.groups:
        group_source(data).bind_frame(data.building_morale_rules, frame)
    if station.worldly:
        worldly_source(data).bind(frame, qualifications)
    return result


def running(station):
    return station is not None and station.work is not None and station.work.remaining_work > 0


def normalize(frame, station):
    frame["rooms"][station.slot_id]["status"] = "WORKING" if running(station) else "TRAINEE"


def terms(data, frame, qualifications, station):
    if station.work is None:
        return None
    member = None
    if station.trainer_id is not None:
        worker = frame["workers"][station.trainer_id]
        member = {"char_id": worker["char_id"], **qualifications[station.trainer_id], "ap": worker["ap"]}
    qualification = None if member is None else {key: member[key] for key in ("char_id", "phase", "level")}
    catalog = assistant_source(data, qualification, groups=station.groups, carrying=station.carry is not None,
        worldly=station.worldly)
    worldly = station.worldly and catalog is worldly_source(data)
    grouped = station.groups and catalog is group_source(data)
    if grouped:
        catalog = catalog.bind_frame(data.building_morale_rules, frame)
    quote = catalog.bind(frame, qualifications).quote_training if worldly else catalog.quote
    quoted = quote(member, trainee_char_id=frame["workers"][station.trainee_id]["char_id"],
        target_level=station.work.initial_level + 1, running=running(station))
    # Only the rate component belongs here; the bound carry consumer owns the
    # wall-time meter and the one-time initial credit at the next START.
    return quoted.ordinary_terms if station.carry is not None and not grouped and not worldly else quoted


def rates(data, station, quote, base_rates):
    result = dict(base_rates)
    if station.trainer_id is not None and quote is not None:
        result[station.trainer_id] -= quote.additional_ap_per_hour * source(data).display_factor / 3600
    return result


def advance(station, duration, quote, *, data=None):
    if not running(station):
        return station
    remaining = station.work.remaining_work - duration * quote.speed
    if remaining < 0:
        raise DomainError("BUILDING_TRAINING_CLOCK_BOUNDARY", "训练工作量越过完成边界", 503)
    meter = station.carry
    if meter is not None:
        catalog = carry_source(data)
        meter = carry.advance(catalog, meter, duration, assisting=quote.effective)
        if remaining == 0:
            meter = carry.finish(catalog, meter, meter.lesson.job_id, remaining_work=remaining)
    return replace(station, work=replace(station.work, remaining_work=remaining), carry=meter)
