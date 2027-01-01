"""Audited single-room mastery training. Instructor effects are not approximated."""
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operators import check_condition
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

PREPARED = "TrainingRoomPrepared"
STARTED = "SkillMasteryStarted"
COMPLETED = "SkillMasteryCompleted"
LINKED = "TrainingRoomLinked"
EVENTS = {PREPARED, LINKED, STARTED, COMPLETED}
MAX_TIME = 253_402_300_799


def _bad():
    return DomainError("TRAINING_STATE", "训练来源或保存状态不匹配，请保留原保存", 503)


def _int(value, minimum=0, maximum=MAX_TIME):
    if type(value) is not int or not minimum <= value <= maximum:
        raise _bad()
    return value


def configured(data):
    return getattr(data, "training_catalog", None)


def _catalog(ctx):
    source = configured(ctx.data)
    if source is None:
        raise DomainError("TRAINING_UNAVAILABLE", "当前数据没有已匹配的训练室目录", 501)
    return source


def _payload(job):
    due = (job.definition['assistance']['initial_due_at'] if 'assistance' in job.definition
        else job.started_at + job.definition['duration'])
    return {"job_id": job.id, "operator_id": job.operator_id, "skill_index": job.skill_index,
            "target_level": job.target_level, "definition_hash": job.definition_hash, "due_at": due}


def _event(get, ident, name, account_id, at, payload):
    row = get(m.DomainEvent, ident)
    if (row is None or row.account_id != account_id or row.event_type != name
            or type(row.occurred_at) is not int or row.occurred_at != at
            or not same_json_value(row.payload, {"value": 1, **payload})):
        raise _bad()


def _validated(data, room, jobs, get, skill_get, legacy_rooms, assignments):
    if room is None:
        if jobs:
            raise _bad()
        return set()
    source = configured(data)
    owner = get(m.Account, room.account_id)
    if source is None or owner is None or room.uid != owner.uid or room.data_hash != source.data_hash:
        raise _bad()
    _int(room.created_at)
    _int(room.last_observed_at, room.created_at)
    linked_versions, linked_at_version = None, None
    if type(room.definition) is dict and "building_version_id" in room.definition:
        from terralocal.server.domain.training_rooms import chain

        linked_versions = chain(data, room, get)
        expected_room = linked_versions[room.definition["building_version_id"]]["definition"]
        link = get(m.DomainEvent, room.preparation_event_id)
        if link is None or type(link.payload) is not dict:
            raise _bad()
        linked_at_version = linked_versions[link.payload["building_version_id"]]
        linked_definition = linked_at_version["definition"]
        if (linked_at_version["version"].completed_at > room.created_at
                or linked_at_version["until"] is not None and room.created_at > linked_at_version["until"]):
            raise _bad()
        _event(get, room.preparation_event_id, LINKED, room.account_id, room.created_at,
            {"slot_id": room.slot_id, "building_version_id": linked_definition["building_version_id"],
             "definition_hash": fingerprint(linked_definition)})
    else:
        expected_room = source.room(room.slot_id, room.level)
        if type(room.definition) is not dict or set(room.definition) != set(expected_room) | {"preparation"}:
            raise _bad()
        provenance = room.definition["preparation"]
        if type(provenance) is not str or not provenance.strip() or len(provenance) > 500:
            raise _bad()
        expected_room["preparation"] = provenance
        _event(get, room.preparation_event_id, PREPARED, room.account_id, room.created_at,
            {"slot_id": room.slot_id, "level": room.level, "definition_hash": room.definition_hash,
             "preparation": provenance})
    if (type(room.level) is not int or room.level != expected_room["level"]
            or not same_json_value(room.definition, expected_room) or room.definition_hash != fingerprint(expected_room)):
        raise _bad()
    if (any(r.room_id == room.slot_id or r.room_type == "TRAINING" for r in legacy_rooms)
            or any(r.room_id == room.slot_id for r in assignments)):
        raise _bad()  # Legacy rooms need an explicit adoption path, never silent conversion.
    if room.trainee_id is not None:
        op = get(m.Operator, _int(room.trainee_id, 1))
        if op is None or op.account_id != room.account_id:
            raise _bad()
        if any(r.operator_id == op.id or r.room_id == room.slot_id for r in assignments):
            raise _bad()
    references = {room.preparation_event_id}
    running, intervals, targets = [], [], set()
    for job in jobs:
        if (job.account_id != room.account_id or job.uid != room.uid or job.data_hash != room.data_hash
                or job.room_slot != room.slot_id or job.state not in {"RUNNING", "COMPLETED"}
                or type(job.id) is not str or str(uuid.UUID(job.id)) != job.id):
            raise _bad()
        op = get(m.Operator, _int(job.operator_id, 1))
        if op is None or op.account_id != room.account_id or op.char_id != job.char_id:
            raise _bad()
        expected = source.skill(job.char_id, _int(job.skill_index, 0, 2), _int(job.initial_level, 0, 2))
        job_room = expected_room
        if linked_versions is not None:
            bound = linked_versions[job.definition["building_version_id"]]
            job_room = bound["definition"]
            if (bound["version"].sequence < linked_at_version["version"].sequence
                    or job.started_at < bound["version"].completed_at
                    or bound["until"] is not None and (job.state != "COMPLETED" or job.completed_at > bound["until"]
                                                       or job.due_at > bound["until"])):
                raise _bad()
            expected["building_version_id"] = job_room["building_version_id"]
        expected["room_definition_hash"] = fingerprint(job_room)
        paid = get(m.TrainingAssistJob, job.id)
        if paid is not None and paid.mode == 'NEW':
            from terralocal.server.domain.building_training_journal import job_schema

            version = get(m.TrainingAssistVersion, paid.version_id)
            if version is None:
                raise _bad()
            expected['assistance'] = {'schema': job_schema(version.definition['context']), 'source_version_id': paid.version_id,
                'initial_due_at': paid.initial_due_at}
        if (job.skill_id != expected["skill_id"] or _int(job.target_level, 1, 3) != expected["target_level"]
                or job.target_level > job_room["specialization_limit"] or not same_json_value(job.definition, expected)
                or job.definition_hash != fingerprint(expected)):
            raise _bad()
        skill = skill_get(op.id, job.skill_id)
        if skill is None or _int(skill.mastery, 0, 3) < job.initial_level:
            raise _bad()
        _int(job.started_at, room.created_at)
        _int(job.due_at, job.started_at + 1)
        _int(job.last_observed_at, job.started_at, room.last_observed_at)
        completion_source = {}
        if paid is not None:
            from terralocal.server.domain.building_training_assist import validate_job

            completion_source = validate_job(data, room, job, paid, get)
        elif job.due_at != job.started_at + expected["duration"]:
            raise _bad()
        if (op.skill_level != 7 or op.evolve_phase < 2
                or not check_condition(op, expected["source"]["unlockCond"])):
            raise _bad()
        target = (op.id, job.skill_id, job.target_level)
        if target in targets:
            raise _bad()
        targets.add(target)
        _event(get, job.start_event_id, STARTED, room.account_id, job.started_at, _payload(job))
        references.add(job.start_event_id)
        if job.state == "RUNNING":
            if (room.trainee_id != op.id or skill.mastery != job.initial_level
                    or skill.training_complete_at != job.due_at or job.last_observed_at >= job.due_at
                    or job.completed_at is not None or job.completion_event_id is not None):
                raise _bad()
            running.append(job)
        else:
            _int(job.completed_at, job.due_at, room.last_observed_at)
            if skill.mastery < job.target_level or job.last_observed_at != job.completed_at:
                raise _bad()
            _event(get, job.completion_event_id, COMPLETED, room.account_id, job.completed_at,
                   {**_payload(job), "completed_at": job.due_at, **completion_source})
            references.add(job.completion_event_id)
        intervals.append((job.started_at, job.completed_at if job.state == "COMPLETED" else MAX_TIME))
    if len(running) > 1 or len(references) != 1 + len(jobs) + sum(j.state == "COMPLETED" for j in jobs):
        raise _bad()
    for op_id, skill_id, _ in targets:
        active = next((j for j in running if j.operator_id == op_id and j.skill_id == skill_id), None)
        if skill_get(op_id, skill_id).training_complete_at != (active.due_at if active else None):
            raise _bad()
    intervals.sort()
    if any(later[0] < earlier[1] for earlier, later in zip(intervals, intervals[1:])):
        raise _bad()
    return references


def history(ctx):
    room = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    jobs = ctx.rows(m.TrainingJob)
    if room is None and not jobs:
        orphan = ctx.session.scalar(select(m.DomainEvent.id).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS)).limit(1))
        if orphan is not None:
            raise _bad()
        return None, [], {}
    skills = {(s.operator_id, s.skill_id): s for s in ctx.session.scalars(
        select(m.OperatorSkill).join(m.Operator).where(m.Operator.account_id == ctx.account_id))}
    try:
        if type(room.definition) is dict and "building_version_id" in room.definition:
            from terralocal.server.domain.building_construction import history as construction_history

            construction_history(ctx)
        expected = _validated(ctx.data, room, jobs, ctx.session.get,
                              lambda op, skill: skills.get((op, skill)),
                              ctx.rows(m.BuildingRoom), ctx.rows(m.BuildingOperatorAssignment))
        actual = set(ctx.session.scalars(select(m.DomainEvent.id).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS))))
        if actual != expected:
            raise _bad()
    except (DomainError, KeyError, TypeError, ValueError, AttributeError) as error:
        raise _bad() from error
    return room, jobs, skills


def _emit(ctx, name, **payload):
    ctx.emit(name, **payload)
    ctx.session.flush()
    key = "job_id" if "job_id" in payload else "definition_hash"
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == name, m.DomainEvent.payload[key].as_string() == payload[key])).all()
    if len(events) != 1:
        raise _bad()
    return events[0].id


def link_constructed(ctx, version):
    """Explicit command linkage; never adopt an independent legacy prepared room."""
    from terralocal.server.domain.training_rooms import definition

    owner = ctx.session.get(m.Account, ctx.account_id)
    _, expected = definition(ctx.data, version.id, ctx.session.get, account_id=ctx.account_id,
                             uid=owner.uid, slot_id=version.slot_id)
    slot = ctx.session.get(m.NativeBuildingSlot, (ctx.account_id, version.slot_id))
    if slot is None or slot.current_version != version.id:
        raise _bad()
    room = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    if room is None:
        if ctx.rows(m.TrainingJob):
            raise _bad()
        digest = fingerprint(expected)
        event = _emit(ctx, LINKED, slot_id=version.slot_id, building_version_id=version.id, definition_hash=digest)
        room = m.NativeTrainingRoom(account_id=ctx.account_id, uid=owner.uid, data_hash=version.data_hash,
            slot_id=version.slot_id, level=version.level, trainee_id=None, created_at=ctx.now, last_observed_at=ctx.now,
            preparation_event_id=event, definition=expected, definition_hash=digest)
        ctx.session.add(room)
    else:
        if (type(room.definition) is not dict or room.definition.get("building_version_id") != version.previous_id
                or room.slot_id != version.slot_id or room.trainee_id is not None):
            raise DomainError("TRAINING_CONSTRUCTION_CONFLICT", "训练室需完成训练并移出学员后再升级", 409)
        _clock(ctx, room)
        room.level, room.definition, room.definition_hash = version.level, expected, fingerprint(expected)
        room.last_observed_at = ctx.now
    ctx.session.flush()
    return room


def prepare_room(ctx, slot_id, level, *, preparation, actor="local-gm"):
    """Explicit local GM preparation, not material/labor/electricity construction."""
    source = _catalog(ctx)
    if ctx.session.get(m.NativeBuildingAccount, ctx.account_id) is not None:
        raise DomainError("TRAINING_VERSIONED_BASE", "已有版本基建需要明确的训练室接续，不能另行覆盖", 409)
    room, jobs, _ = history(ctx)
    if room is not None or jobs:
        raise DomainError("TRAINING_ROOM_EXISTS", "此账号已有明确绑定的训练室，不能覆盖", 409)
    if type(preparation) is not str or not preparation.strip() or len(preparation) > 500:
        raise DomainError("TRAINING_PREPARATION_REQUIRED", "本地准备训练室必须记录具体依据")
    if (any(r.room_id == slot_id or r.room_type == "TRAINING" for r in ctx.rows(m.BuildingRoom))
            or any(r.room_id == slot_id for r in ctx.rows(m.BuildingOperatorAssignment))):
        raise DomainError("TRAINING_ROOM_CONFLICT", "已有基建房间需要显式接续，不能覆盖", 409)
    definition = {**source.room(slot_id, level), "preparation": preparation}
    digest = fingerprint(definition)
    event = _emit(ctx, PREPARED, slot_id=slot_id, level=level, definition_hash=digest, preparation=preparation)
    room = m.NativeTrainingRoom(account_id=ctx.account_id, uid=ctx.session.get(m.Account, ctx.account_id).uid,
        data_hash=source.data_hash, slot_id=slot_id, level=level, trainee_id=None,
        created_at=ctx.now, last_observed_at=ctx.now, preparation_event_id=event,
        definition=definition, definition_hash=digest)
    ctx.session.add(room)
    ctx.session.add(m.AuditLog(actor=actor, account_id=ctx.account_id, action="training-room-prepare",
        detail={"slot_id": slot_id, "level": level, "preparation": preparation}, created_at=ctx.now))
    ctx.session.flush()
    return {"roomSlotId": slot_id}


def _clock(ctx, room):
    _int(ctx.now)
    if ctx.now < room.last_observed_at:
        raise DomainError("TRAINING_CLOCK_REWOUND", "训练记录已观察到更晚时间，回调期间不能改动计划", 409)


def _room(ctx):
    _catalog(ctx)
    room, jobs, skills = history(ctx)
    if room is None:
        if ctx.session.get(m.NativeBuildingAccount, ctx.account_id) is not None:
            from terralocal.server.domain.building_construction import _account

            _, _, _, _, current = _account(ctx)
            versions = [version for version in current.values() if version.room_id == "TRAINING"]
            if len(versions) == 1:
                link_constructed(ctx, versions[0])
                room, jobs, skills = history(ctx)
        if room is None:
            raise DomainError("TRAINING_ROOM_REQUIRED", "尚无已建造或明确本地准备的训练室", 409)
    _clock(ctx, room)
    return room, jobs, skills


def assign(ctx, slot_id, positions):
    room, jobs, _ = _room(ctx)
    if slot_id != room.slot_id or type(positions) is not list or len(positions) > 2:
        raise DomainError("TRAINING_ASSIGNMENT_INVALID", "此接口当前只支持已绑定训练室的两位进驻", 409)
    if any(type(ident) is not int or ident != -1 and ident < 1 for ident in positions):
        raise DomainError("TRAINING_ASSIGNMENT_INVALID", "进驻干员必须是持有实例或-1空位")
    selected = [ident for ident in positions if ident != -1]
    if len(selected) != len(set(selected)):
        raise DomainError("TRAINING_DUPLICATE_OPERATOR", "同一干员不能占两个训练室位置", 409)
    owned = {ident: ctx.operator(ident) for ident in selected}
    from terralocal.server.domain import building_control_training_state as control_training
    from terralocal.server.domain import building_training_assist as assist

    if assist.active(ctx) or positions and positions[0] != -1 or control_training.active(ctx):
        return assist.assign(ctx, room, positions, owned)
    trainee = positions[1] if len(positions) > 1 and positions[1] != -1 else None
    if any(job.state == "RUNNING" for job in jobs) and trainee != room.trainee_id:
        raise DomainError("TRAINING_TRAINEE_LOCKED", "训练中的学员不能移出或替换", 409)
    if trainee is not None:
        op = owned[trainee]
        character = ctx.data.character(op.char_id)
        if ctx.data.rarity(character) < 3 or not any(s.get("levelUpCostCond") for s in character["skills"]):
            raise DomainError("TRAINING_TRAINEE_INELIGIBLE", "该干员没有可训练的专精技能", 409)
        if any(r.operator_id == op.id for r in ctx.rows(m.BuildingOperatorAssignment)):
            raise DomainError("TRAINING_WORKER_CONFLICT", "该干员已进驻其他房间，不能静默调动", 409)
    from terralocal.server.domain.building_staffing import release_for_training

    release_for_training(ctx, room.slot_id, trainee)
    room.trainee_id, room.last_observed_at = trainee, ctx.now
    return {}


def start(ctx, skill_index):
    room, jobs, skills = _room(ctx)
    if any(job.state == "RUNNING" for job in jobs):
        raise DomainError("TRAINING_ALREADY_RUNNING", "同一时间只能进行一个专精训练", 409)
    if room.trainee_id is None:
        raise DomainError("TRAINING_TRAINEE_REQUIRED", "请先进驻待训练干员", 409)
    op = ctx.operator(room.trainee_id)
    if op.current_template is not None:
        raise DomainError("TRAINING_TEMPLATE_PENDING", "形态专精训练尚缺独立接口依据", 501)
    character = ctx.data.character(op.char_id)
    if op.evolve_phase < 2 or op.skill_level != 7:
        raise DomainError("TRAINING_UNLOCK_REQUIRED", "专精需要精英二且通用技能等级七", 409)
    if type(skill_index) is not int or not 0 <= skill_index < len(character["skills"]):
        raise DomainError("TRAINING_SKILL_INVALID", "训练技能序号无效")
    skill = skills.get((op.id, character["skills"][skill_index]["skillId"]))
    if skill is None:
        raise _bad()
    if skill.training_complete_at is not None:
        raise DomainError("TRAINING_LEGACY_PLAN", "此技能已有未绑定来源的训练时间，不能覆盖", 409)
    definition = {**_catalog(ctx).skill(op.char_id, skill_index, skill.mastery),
                  "room_definition_hash": room.definition_hash}
    if "building_version_id" in room.definition:
        definition["building_version_id"] = room.definition["building_version_id"]
    if definition["target_level"] > room.definition["specialization_limit"]:
        raise DomainError("TRAINING_ROOM_LEVEL_REQUIRED", "训练室等级不支持此专精阶段", 409)
    if not check_condition(op, definition["source"]["unlockCond"]):
        raise DomainError("TRAINING_UNLOCK_REQUIRED", "干员未达到此阶段专精的解锁条件", 409)
    due = _int(ctx.now + definition["duration"], ctx.now + 1)
    if any(j.operator_id == op.id and j.skill_id == skill.skill_id and j.target_level == definition["target_level"] for j in jobs):
        raise _bad()
    from terralocal.server.domain import building_training_assist as assist

    if not assist.active(ctx):
        from terralocal.server.domain import building_control_training_state as control_training

        if control_training.active(ctx):
            assist.ensure(ctx, room)
    if assist.active(ctx):
        return assist.start(ctx, room, op, skill, definition)
    ctx.consume(definition["source"]["levelUpCost"])
    job = m.TrainingJob(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=room.uid, data_hash=room.data_hash,
        room_slot=room.slot_id, operator_id=op.id, char_id=op.char_id, skill_id=skill.skill_id,
        skill_index=skill_index, initial_level=skill.mastery, target_level=definition["target_level"],
        started_at=ctx.now, due_at=due, last_observed_at=ctx.now, state="RUNNING", completed_at=None,
        start_event_id="", completion_event_id=None, definition=definition, definition_hash=fingerprint(definition))
    job.start_event_id = _emit(ctx, STARTED, **_payload(job))
    ctx.session.add(job)
    skill.training_complete_at = due
    room.last_observed_at = ctx.now
    ctx.session.flush()
    return {}


def reconcile(ctx):
    from terralocal.server.domain import building_training_assist as assist

    if assist.active(ctx):
        return assist.reconcile(ctx)
    room, jobs, skills = history(ctx)
    if room is None or ctx.now < room.last_observed_at:
        return False
    running = next((job for job in jobs if job.state == "RUNNING"), None)
    if running is None:
        return False
    _int(ctx.now)
    changed = running.last_observed_at != ctx.now
    running.last_observed_at = room.last_observed_at = ctx.now
    if ctx.now >= running.due_at:
        skill = skills[(running.operator_id, running.skill_id)]
        skill.mastery, skill.training_complete_at = running.target_level, None
        running.state, running.completed_at = "COMPLETED", ctx.now
        running.completion_event_id = _emit(ctx, COMPLETED, **_payload(running), completed_at=running.due_at)
        changed = True
    ctx.session.flush()
    return changed


def complete(ctx):
    room, jobs, _ = _room(ctx)
    if not jobs or any(job.state == "RUNNING" for job in jobs):
        raise DomainError("TRAINING_NOT_READY", "尚无到期的专精训练可确认", 409)
    room.last_observed_at = ctx.now
    return {}


def snapshot(ctx):
    room, jobs, _ = history(ctx)
    if room is None:
        return None
    active = next((job for job in jobs if job.state == "RUNNING"), None)
    from terralocal.server.domain import building_training_assist as assist

    assisted = assist.view(ctx) if assist.active(ctx) else None
    at = max(ctx.now, room.last_observed_at) if active else room.last_observed_at
    training = {"buff": {"speed": 0.0, "reduceTimeBd": {"activated": False, "cnt": 0}},
        "lastUpdateTime": at, "trainer": {"state": 0, "charInstId": -1},
        "trainee": {"state": 1 if active else 3 if room.trainee_id is not None else 0,
            "charInstId": room.trainee_id if room.trainee_id is not None else -1,
            "processPoint": float(max(0, active.due_at - at)) if active else 0.0,
            "speed": 1.0, "targetSkill": active.skill_index if active else -1},
        "completeWorkTime": active.due_at if active else -1}
    trainer_id = -1
    if assisted is not None:
        trainer_id = int(assisted.station.trainer_id) if assisted.station.trainer_id is not None else -1
        training['lastUpdateTime'] = assisted.at
        training['trainer'] = {'state': 1 if active and trainer_id != -1 else 3 if trainer_id != -1 else 0,
            'charInstId': trainer_id}
        training['buff']['speed'] = float(assisted.speed - 1)
        training['trainee']['speed'] = float(assisted.speed)
        training['trainee']['processPoint'] = float(assisted.station.work.remaining_work) if assisted.station.work else 0.0
    return {"roomSlots": {room.slot_id: {"level": room.level, "state": 2, "roomId": "TRAINING",
                "charInstIds": [trainer_id, room.trainee_id if room.trainee_id is not None else -1], "completeConstructTime": -1}},
            "rooms": {"TRAINING": {room.slot_id: training}}}


def inspect(ctx):
    """Read-only management view; showing a due plan does not grant its level."""
    source = configured(ctx.data)
    room, jobs, _ = history(ctx)
    from terralocal.server.domain import building_training_assist as assist

    assisted = assist.view(ctx) if assist.active(ctx) else None
    return {"available": source is not None, "serverTime": ctx.now,
        "slotChoices": sorted(source.slots) if source else [], "maxRoomLevel": len(source.limits) if source else 0,
        "instructorsSupported": assisted is not None, "instructorRulesComplete": False,
        "room": {"slotId": room.slot_id, "level": room.level, "traineeId": room.trainee_id,
                 "trainerId": int(assisted.station.trainer_id) if assisted and assisted.station.trainer_id else None,
                 "preparedAt": room.created_at,
                 "preparation": room.definition.get("preparation", "来自已记录的房间建造"),
                 "buildingVersionId": room.definition.get("building_version_id")} if room else None,
        "jobs": [{"id": job.id, "charId": job.char_id, "operatorId": job.operator_id,
                  "skillIndex": job.skill_index, "initialLevel": job.initial_level, "targetLevel": job.target_level,
                  "state": "DUE" if job.state == "RUNNING" and ctx.now >= job.due_at else job.state,
                  "startedAt": job.started_at, "dueAt": job.due_at, "settledAt": job.completed_at,
                  "remainingSeconds": max(0, job.due_at - max(ctx.now, job.last_observed_at)) if job.state == "RUNNING" else 0}
                 for job in sorted(jobs, key=lambda entry: (entry.started_at, entry.id), reverse=True)]}


def preflight(data, path):
    """Read-only admission before initialize/migration or replacement of a live save."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        managed = {"native_training_rooms", "training_jobs"}
        if not managed <= tables:
            from terralocal.server.persistence.migrations import BUILDING_TRAINING_REVISION, revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            orphan = (db.execute("SELECT 1 FROM domain_events WHERE event_type IN (" + ','.join('?' for _ in EVENTS)
                                 + ") LIMIT 1", tuple(EVENTS)).fetchone()
                      if "domain_events" in tables else None)
            if managed & tables or orphan or version and revision_at_least(version[0], BUILDING_TRAINING_REVISION):
                raise ValueError("训练保存版本缺少绑定或计划表")
            return
        for model in (m.NativeTrainingRoom, m.TrainingJob):
            columns = {r[1] for r in db.execute('PRAGMA table_info("' + model.__tablename__ + '")')}
            if not {c.name for c in model.__table__.columns} <= columns:
                raise ValueError("训练保存表缺少已声明字段")

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.name not in values:
                    raise ValueError("训练保存缺少已声明字段")
                if column.type.__class__.__name__ == "JSON" and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            if model in (m.TrainingAssistVersion, m.TrainingAssistJob) and model.__tablename__ not in tables:
                return None
            columns = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(columns) != len(args):
                raise ValueError("训练引用主键无效")
            query = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in columns)
            row = db.execute(query, args).fetchone()
            return convert(model, row) if row is not None else None

        rooms = {r["account_id"]: convert(m.NativeTrainingRoom, r) for r in db.execute("SELECT * FROM native_training_rooms")}
        jobs = [convert(m.TrainingJob, r) for r in db.execute("SELECT * FROM training_jobs")]
        if (any(type(room.definition) is dict and "building_version_id" in room.definition for room in rooms.values())
                and not {"native_building_accounts", "native_building_slots", "building_room_versions"} <= tables):
            raise ValueError("训练室联结缺少基建版本表")
        expected = set()
        for account in set(rooms) | {j.account_id for j in jobs}:
            def skill_get(op, skill):
                row = db.execute("SELECT * FROM operator_skills WHERE operator_id=? AND skill_id=?", (op, skill)).fetchone()
                return convert(m.OperatorSkill, row) if row is not None else None

            try:
                expected |= _validated(data, rooms.get(account), [j for j in jobs if j.account_id == account], get, skill_get,
                    [convert(m.BuildingRoom, r) for r in db.execute("SELECT * FROM building_rooms WHERE account_id=?", (account,))],
                    [convert(m.BuildingOperatorAssignment, r) for r in db.execute("SELECT * FROM building_assignments WHERE account_id=?", (account,))])
            except (DomainError, KeyError, TypeError, ValueError, AttributeError) as error:
                raise ValueError("训练来源、技能或房间绑定不匹配") from error
        actual = {r[0] for r in db.execute("SELECT id FROM domain_events WHERE event_type IN (" + ','.join('?' for _ in EVENTS)
                                         + ")", tuple(EVENTS))}
        if actual != expected:
            raise ValueError("训练事件集合与来源不一致")
