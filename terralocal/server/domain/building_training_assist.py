"""Player transactions for source-bound training on the shared base/AP clock."""

import copy
import uuid
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m


def active(ctx):
    return bool(ctx.rows(m.TrainingAssistVersion))


def current_binding(room, records):
    if not records:
        return {"slot_id": room.slot_id, "trainee_id": room.trainee_id} if room and room.trainee_id is not None else None
    last = max(records, key=lambda row: row.sequence)
    value = journal.binding(last)
    if (room is None or room.account_id != last.account_id or room.uid != last.uid
            or room.data_hash != last.data_hash or room.slot_id != value["slot_id"]
            or room.trainee_id != value["trainee_id"]):
        raise journal.bad()
    return value


def history(ctx):
    records = ctx.rows(m.TrainingAssistVersion)
    last, references = journal.validate(ctx.data, ctx.session.get(m.Account, ctx.account_id), records,
        ctx.rows(m.TrainingAssistJob), ctx.session.get, jobs=ctx.rows(m.TrainingJob))
    events = set(ctx.session.scalars(select(m.DomainEvent.id).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == journal.EVENT)))
    if references != events:
        raise journal.bad()
    current_binding(ctx.session.get(m.NativeTrainingRoom, ctx.account_id), records)
    return last


def _point(ctx):
    morale.reconcile(ctx)
    last, root = morale.history(ctx)
    if last is None:
        raise DomainError("TRAINING_ASSIST_AP_REQUIRED", "训练协助需要已保存的基建及干员心情来源", 409)
    point, frame = cursor.read(ctx, last, root)
    return last, point, frame


def due_from_head(data, head, get, job_id):
    """Recover the exact finish from the last positive-work input boundary."""
    seen = set()
    while head is not None:
        if head.id in seen or not state.enabled(head.definition.get("production")):
            raise journal.bad()
        seen.add(head.id)
        bound = head.definition["bindings"]["training"]
        if type(bound) is not dict or bound.get("job_id") != job_id:
            raise journal.bad()
        station = state._station(head.definition["production"]["training_context"]["station"], data=data)
        if station.work is None:
            raise journal.bad()
        if station.work.remaining_work > 0:
            return journal.deadline(data, head)
        head = get(m.BuildingMoraleVersion, head.previous_id) if head.previous_id else None
    raise journal.bad()


def validate_job(data, room, job, paid, get):
    journal.validate_job(data, paid, job, get)
    if job.state == "RUNNING":
        point = get(m.BuildingMoraleCursor, room.account_id)
        head = get(m.BuildingMoraleVersion, point.version_id) if point is not None else None
        if head is None or head.account_id != room.account_id:
            raise journal.bad()
        expected = due_from_head(data, head, get, job.id)
        if job.due_at != expected:
            raise journal.bad()
        return {}
    event = get(m.DomainEvent, job.completion_event_id)
    if event is None or type(event.payload) is not dict:
        raise journal.bad()
    version = get(m.TrainingAssistVersion, journal._uuid(event.payload.get("assist_version_id")))
    if (version is None or version.origin != "COMPLETE" or version.account_id != job.account_id
            or version.observed_at != job.completed_at):
        raise journal.bad()
    before, _, _ = journal.validate_version(data, version, get)
    if before.definition["bindings"]["training"]["job_id"] != job.id:
        raise journal.bad()
    if job.due_at != due_from_head(data, before, get, job.id):
        raise journal.bad()
    return {"assist_version_id": version.id}


def refresh_eta(ctx, head):
    """Update only derived integer deadlines after a committed input boundary."""
    if not state.enabled(head.definition.get("production")):
        return
    bound = head.definition["bindings"]["training"]
    job = ctx.session.get(m.TrainingJob, bound["job_id"]) if bound["job_id"] is not None else None
    if job is None or job.state != "RUNNING":
        return
    paid = ctx.session.get(m.TrainingAssistJob, job.id)
    if paid is None:
        raise journal.bad()
    journal.validate_job(ctx.data, paid, job, ctx.session.get)
    due = due_from_head(ctx.data, head, ctx.session.get, job.id)
    job.due_at = due
    matches = ctx.session.scalars(select(m.OperatorSkill).where(
        m.OperatorSkill.operator_id == job.operator_id, m.OperatorSkill.skill_id == job.skill_id)).all()
    if len(matches) != 1 or matches[0].mastery != job.initial_level:
        raise journal.bad()
    skill = matches[0]
    skill.training_complete_at = due
    ctx.session.flush()


def _append(ctx, room, origin, station, *, job=None, mode=None, initial_due_at=None,
        version_id=None, after_id=None, point=None):
    last, observed, frame = _point(ctx) if point is None else point
    last = morale._freeze_observation(ctx, last, observed, frame)
    previous = max(ctx.rows(m.TrainingAssistVersion), key=lambda row: row.sequence, default=None)
    version_id, after_id = version_id or str(uuid.uuid4()), after_id or str(uuid.uuid4())
    members = last.definition["members"]
    qualifications = skills.context(ctx.data, members)["qualifications"]
    context = state.pack(ctx.data, station, room.level, qualifications)
    value = journal.definition(last.id, after_id, context,
        trainer_id=int(station.trainer_id) if station.trainer_id is not None else None,
        trainee_id=int(station.trainee_id) if station.trainee_id is not None else None,
        job_id=job.id if job is not None else None, room_definition_hash=room.definition_hash, operation=origin)
    row = m.TrainingAssistVersion(id=version_id, account_id=ctx.account_id, uid=room.uid, data_hash=room.data_hash,
        sequence=previous.sequence + 1 if previous else 1, previous_id=previous.id if previous else None,
        origin="ASSIGN" if origin in {"ENABLE_CARRY", "ENABLE_GROUPS", 'ENABLE_WORLDLY'} else origin, observed_at=ctx.now,
        event_id="", definition=value, definition_hash=fingerprint(value))
    ctx.emit(journal.EVENT, **{key: item for key, item in journal.payload(row).items() if key != "value"})
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == journal.EVENT, m.DomainEvent.payload["version_id"].as_string() == row.id)).all()
    if len(events) != 1:
        raise journal.bad()
    row.event_id = events[0].id
    ctx.session.add(row)
    ctx.session.flush()
    if mode is not None:
        if job is None or ctx.session.get(m.TrainingAssistJob, job.id) is not None:
            raise journal.bad()
        frozen = journal.job_definition(ctx.data, job, row, mode=mode, initial_due_at=initial_due_at)
        ctx.session.add(m.TrainingAssistJob(job_id=job.id, account_id=ctx.account_id, uid=room.uid,
            data_hash=room.data_hash, version_id=row.id, mode=mode, adopted_at=ctx.now,
            initial_due_at=initial_due_at, definition=frozen, definition_hash=fingerprint(frozen)))
        ctx.session.flush()
    bound = {**last.definition["bindings"], "training": journal.binding(row)}
    frame = journal.placement_frame(frame, last.definition["bindings"]["training"], bound["training"])
    value = copy.deepcopy(observed.production)
    value["training_context"] = context
    result = production.normalize(ctx.data, frame, value)
    room.trainee_id, room.last_observed_at = bound["training"]["trainee_id"], ctx.now
    definition = morale._definition(bound, result.frame, members, last.definition["reason"],
        {"training": {"version_id": row.id}}, data=ctx.data, production=result.production)
    morale._append(ctx, last, "INPUTS", definition, version_id=after_id)
    return row


def ensure(ctx, room):
    from terralocal.server.domain import building_manufacture as manufacture
    from terralocal.server.domain import building_skills as skilled
    from terralocal.server.domain import building_training as training
    from terralocal.server.persistence.migrations import BUILDING_TRAINING_ASSIST_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    if not revision_at_least(stamp, BUILDING_TRAINING_ASSIST_REVISION):
        raise DomainError("TRAINING_ASSIST_SCHEMA_REQUIRED", "训练协助需要先完成存档迁移", 503)
    last, point, frame = _point(ctx)
    if state.enabled(point.production):
        history(ctx)
        return
    if not production.is_joint(last.definition):
        manufacture.adopt(ctx, reason="Training assignment binds the existing base AP and queues")
        last, point, frame = _point(ctx)
    if not skills.is_state(point.production):
        skilled.adopt(ctx, reason="Training assignment binds complete staff qualifications")
        last, point, frame = _point(ctx)
    _, jobs, _ = training.history(ctx)
    running = next((row for row in jobs if row.state == "RUNNING"), None)
    work = None
    if running is not None:
        remaining = running.due_at - ctx.now
        if remaining <= 0:
            raise DomainError("TRAINING_ASSIST_OLD_JOB_DUE", "旧专精计划需先结算到期结果再接续协助", 409)
        work = clock.Work(running.skill_index, running.initial_level, Fraction(remaining))
        running.last_observed_at = ctx.now
    station = clock.Station(room.slot_id, None, str(room.trainee_id) if room.trainee_id is not None else None, work)
    _append(ctx, room, "ADOPT", station, job=running, mode="LEGACY" if running is not None else None,
        initial_due_at=running.due_at if running is not None else None, point=(last, point, frame))
    morale.history(ctx)
    history(ctx)


def ensure_carry(ctx, room):
    """Add an immutable, zero-retroactivity consumer boundary to old jobs."""
    last, point, frame = _point(ctx)
    old = state._station(point.production["training_context"]["station"], data=ctx.data)
    if old.carry is not None:
        return
    members = skills.context(ctx.data, last.definition["members"])["qualifications"]
    job_id = last.definition["bindings"]["training"]["job_id"]
    job = ctx.session.get(m.TrainingJob, job_id) if job_id is not None else None
    station = clock.enable_carry(ctx.data, old, members, job_id=job_id)
    _append(ctx, room, "ENABLE_CARRY", station, job=job, point=(last, point, frame))
    morale.history(ctx)
    history(ctx)


def ensure_groups(ctx, room):
    """Bind the new source without backfilling past rates or replacing paid jobs."""
    last, point, frame = _point(ctx)
    old = state._station(point.production["training_context"]["station"], data=ctx.data)
    if old.groups:
        return
    job_id = last.definition["bindings"]["training"]["job_id"]
    job = ctx.session.get(m.TrainingJob, job_id) if job_id is not None else None
    _append(ctx, room, "ENABLE_GROUPS", clock.enable_groups(ctx.data, old), job=job, point=(last, point, frame))
    morale.history(ctx)
    history(ctx)


def ensure_worldly(ctx, room):
    from terralocal.server.domain import building_worldly_adoption as adoption
    from terralocal.server.domain import building_worldly_state as worldly

    last, point, frame = _point(ctx)
    if not worldly.enabled(point.production):
        adoption.adopt(ctx, reason='Training Worldly assignment binds complete global AP and recovery')
        last, point, frame = _point(ctx)
    old = state._station(point.production['training_context']['station'], data=ctx.data)
    if old.worldly:
        return
    job_id = last.definition['bindings']['training']['job_id']
    job = ctx.session.get(m.TrainingJob, job_id) if job_id is not None else None
    _append(ctx, room, 'ENABLE_WORLDLY', clock.enable_worldly(ctx.data, old), job=job, point=(last, point, frame))
    morale.history(ctx)
    history(ctx)


def bind_current_worldly(ctx, last, point, frame):
    """Bind the old qualification before a current helper learns this effect."""
    if not state.enabled(point.production) or state.worldly_enabled(point.production):
        return None
    source = getattr(ctx.data, 'building_worldly_catalog', None)
    old = state._station(point.production['training_context']['station'], data=ctx.data)
    if source is None or old.trainer_id is None:
        return None
    op = ctx.operator(int(old.trainer_id))
    member = {'char_id': op.char_id, 'phase': op.evolve_phase, 'level': op.level}
    if not source.handles_training(**member):
        return None
    source.active_buffs(**member)
    job_id = last.definition['bindings']['training']['job_id']
    job = ctx.session.get(m.TrainingJob, job_id) if job_id is not None else None
    row = _append(ctx, ctx.session.get(m.NativeTrainingRoom, ctx.account_id), 'ENABLE_WORLDLY',
        clock.enable_worldly(ctx.data, old), job=job, point=(last, point, frame))
    return ctx.session.get(m.BuildingMoraleVersion, row.definition['after_morale_id'])


def assign(ctx, room, positions, owned):
    from terralocal.server.domain import building_staffing as staffing
    from terralocal.server.domain import building_training as training

    # Unsupported independent sources must fail before trying to adopt AP or
    # placement history; neither missing AP nor a default object substitutes it.
    clock.source(ctx.data)
    trainee = positions[1] if len(positions) > 1 and positions[1] != -1 else None
    trainer = positions[0] if positions and positions[0] != -1 else None
    if trainee is not None:
        character = ctx.data.character(owned[trainee].char_id)
        if ctx.data.rarity(character) < 3 or not any(row.get("levelUpCostCond") for row in character["skills"]):
            raise DomainError("TRAINING_TRAINEE_INELIGIBLE", "该干员没有可训练的专精技能", 409)
    _, jobs, _ = training.history(ctx)
    if any(row.state == "RUNNING" for row in jobs) and trainee != room.trainee_id:
        raise DomainError("TRAINING_TRAINEE_LOCKED", "训练中的学员不能移出或替换", 409)
    ensure(ctx, room)
    last, point, _ = _point(ctx)
    catalog = getattr(ctx.data, "building_training_carry_catalog", None)
    groups = getattr(ctx.data, "building_training_group_catalog", None) if trainer is not None else None
    members = skills.context(ctx.data, last.definition["members"])["qualifications"]
    worldly = getattr(ctx.data, 'building_worldly_catalog', None) if trainer is not None else None
    if trainer is not None and worldly is not None and worldly.handles_training(**members[str(trainer)]):
        worldly.active_buffs(**members[str(trainer)])
        ensure_worldly(ctx, room)
        last, point, _ = _point(ctx)
    elif trainer is not None and groups is not None and groups.handles(**members[str(trainer)]):
        groups.active_buffs(**members[str(trainer)])
        ensure_groups(ctx, room)
        last, point, _ = _point(ctx)
    elif trainer is not None and catalog is not None:
        _, rule_id = catalog.active_buffs(**members[str(trainer)])
        if rule_id is not None and not state.carry_enabled(point.production):
            ensure_carry(ctx, room)
            last, point, _ = _point(ctx)
    old = state._station(point.production["training_context"]["station"], data=ctx.data)
    station = clock.relocate(ctx.data, old, str(trainer) if trainer is not None else None,
        str(trainee) if trainee is not None else None, members)
    state.pack(ctx.data, station, room.level, skills.context(ctx.data, last.definition["members"])["qualifications"])
    if station == old:
        return {}
    for operator_id in owned:
        staffing.release_for_training(ctx, room.slot_id, operator_id)
    morale.refresh(ctx)
    last, point, frame = _point(ctx)
    old = state._station(point.production["training_context"]["station"], data=ctx.data)
    members = skills.context(ctx.data, last.definition["members"])["qualifications"]
    station = clock.relocate(ctx.data, old, station.trainer_id, station.trainee_id, members)
    job_id = last.definition["bindings"]["training"]["job_id"]
    job = ctx.session.get(m.TrainingJob, job_id) if job_id is not None else None
    _append(ctx, room, "ASSIGN", station, job=job, point=(last, point, frame))
    morale.history(ctx)
    training.history(ctx)
    history(ctx)
    return {}


def release_for_assignment(ctx, selected):
    if not active(ctx):
        return False
    room = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    bound = current_binding(room, ctx.rows(m.TrainingAssistVersion))
    if not selected.intersection({bound["trainer_id"], bound["trainee_id"]}):
        return False
    positions = [ident if ident is not None and ident not in selected else -1
        for ident in (bound["trainer_id"], bound["trainee_id"])]
    assign(ctx, room, positions, {ident: ctx.operator(ident) for ident in positions if ident != -1})
    return True


def start(ctx, room, op, skill, definition):
    from terralocal.server.domain import building_training as training

    last, point, frame = _point(ctx)
    station = state._station(point.production["training_context"]["station"], data=ctx.data)
    if station.work is not None or station.trainee_id != str(op.id):
        raise journal.bad()
    job_id = str(uuid.uuid4())
    station = clock.begin(ctx.data, station, job_id=job_id, skill_index=definition["skill_index"],
        initial_level=skill.mastery, standard_work=definition["duration"])
    context = state.pack(ctx.data, station, room.level, skills.context(ctx.data, last.definition["members"])["qualifications"])
    candidate = copy.deepcopy(point.production)
    candidate["training_context"] = context
    projected = production.normalize(ctx.data, frame, candidate)
    due = journal.deadline(ctx.data, SimpleNamespace(observed_at=ctx.now,
        definition={"frame": morale._pack(projected.frame), "production": projected.production}))
    version_id, after_id = str(uuid.uuid4()), str(uuid.uuid4())
    definition = {**definition, "assistance": {"schema": journal.job_schema(context), "source_version_id": version_id,
        "initial_due_at": due}}
    ctx.consume(definition["source"]["levelUpCost"])
    job = m.TrainingJob(id=job_id, account_id=ctx.account_id, uid=room.uid, data_hash=room.data_hash,
        room_slot=room.slot_id, operator_id=op.id, char_id=op.char_id, skill_id=skill.skill_id,
        skill_index=definition["skill_index"], initial_level=skill.mastery, target_level=definition["target_level"],
        started_at=ctx.now, due_at=due, last_observed_at=ctx.now, state="RUNNING", completed_at=None,
        start_event_id="", completion_event_id=None, definition=definition, definition_hash=fingerprint(definition))
    job.start_event_id = training._emit(ctx, training.STARTED, **training._payload(job))
    ctx.session.add(job)
    skill.training_complete_at = due
    room.last_observed_at = ctx.now
    ctx.session.flush()
    _append(ctx, room, "START", station, job=job, mode="NEW", initial_due_at=due,
        version_id=version_id, after_id=after_id, point=(last, point, frame))
    morale.history(ctx)
    training.history(ctx)
    history(ctx)
    return {}


def reconcile(ctx):
    from terralocal.server.domain import building_training as training

    room, jobs, trained = training.history(ctx)
    changed = morale.reconcile(ctx)
    last, point, frame = _point(ctx)
    job_id = last.definition["bindings"]["training"]["job_id"]
    if job_id is None:
        return changed
    running = next((row for row in jobs if row.id == job_id and row.state == "RUNNING"), None)
    if running is None:
        raise journal.bad()
    station = state._station(point.production["training_context"]["station"], data=ctx.data)
    changed = changed or running.last_observed_at != ctx.now
    running.last_observed_at = room.last_observed_at = ctx.now
    refresh_eta(ctx, last)
    if station.work.remaining_work > 0:
        ctx.session.flush()
        return changed
    skill = trained[(running.operator_id, running.skill_id)]
    skill.mastery, skill.training_complete_at = running.target_level, None
    running.state, running.completed_at = "COMPLETED", ctx.now
    version_id = str(uuid.uuid4())
    running.completion_event_id = training._emit(ctx, training.COMPLETED, **training._payload(running),
        completed_at=running.due_at, assist_version_id=version_id)
    _append(ctx, room, "COMPLETE", replace(station, work=None), version_id=version_id, point=(last, point, frame))
    training.history(ctx)
    morale.history(ctx)
    history(ctx)
    return True


def view(ctx):
    """Read-only progress at the requested clock; never grant a mastery here."""
    last, root = morale.history(ctx)
    if last is None or not state.enabled(last.definition.get("production")):
        raise journal.bad()
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    projected = skills.details(ctx.data, frame, point.production, at - point.observed_at)
    return SimpleNamespace(at=at, station=projected.training, frame=projected.frame,
        speed=projected.training_terms.speed if projected.training_terms is not None else Fraction(1),
        binding=last.definition["bindings"]["training"])
