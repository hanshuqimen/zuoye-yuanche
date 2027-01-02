"""Append-only ordinary-room placement transactions; morale and effects are separate."""
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

CHANGED = 'BuildingStaffLayoutChanged'
SCHEMA = 'building-staff-layout-v1'


def _bad():
    return DomainError('BUILDING_STAFF_STATE', '基建进驻来源或保存状态不匹配，请保留原保存', 503)


def _source(data):
    source = getattr(data, 'building_staff_catalog', None)
    if source is None:
        raise DomainError('BUILDING_STAFF_UNAVAILABLE', '当前数据没有匹配的进驻目录', 501)
    return source


def _int(value, low=0, high=253_402_300_799):
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _positions(source, room, positions):
    capacity = source.capacity(room.room_id, room.level)
    if type(positions) is not list or len(positions) > capacity:
        raise DomainError('BUILDING_STAFF_CAPACITY', '进驻名单超过当前房间等级人数', 409)
    if any(type(value) is not int or value != -1 and not 1 <= value <= 2_147_483_647 for value in positions):
        raise DomainError('BUILDING_STAFF_OPERATOR', '进驻干员必须为持有实例或-1空位', 409)
    selected = [value for value in positions if value != -1]
    if len(selected) != len(set(selected)):
        raise DomainError('BUILDING_STAFF_DUPLICATE', '同一干员不能占多个位置', 409)
    return [*positions, *([-1] * (capacity - len(positions)))]


def _normalise(source, rooms, layout):
    if type(layout) is not dict:
        raise _bad()
    result, used = {}, set()
    for slot, positions in sorted(layout.items()):
        room = rooms.get(slot)
        if room is None or room.room_id == 'TRAINING':
            raise _bad()
        positions = _positions(source, room, positions)
        selected = {value for value in positions if value != -1}
        if selected & used:
            raise _bad()
        used.update(selected)
        if selected:
            result[slot] = positions
    return result


def _transition(source, rooms, previous, room, origin, command):
    layout = _normalise(source, rooms, previous)
    if type(command) is not dict:
        raise _bad()
    if origin == 'ASSIGN':
        if room.room_id == 'TRAINING' or set(command) != {'positions'}:
            raise _bad()
        positions = _positions(source, room, command['positions'])
        if len(command['positions']) != len(positions):
            raise _bad()
        selected = {value for value in positions if value != -1}
    elif origin == 'TRAINING_RELEASE':
        if room.room_id != 'TRAINING' or set(command) != {'operator_id'}:
            raise _bad()
        selected = {_int(command['operator_id'], 1)}
        if not selected & {ident for positions in layout.values() for ident in positions}:
            raise _bad()
    else:
        raise _bad()
    for slot, values in layout.items():
        layout[slot] = [-1 if ident in selected else ident for ident in values]
    if origin == 'ASSIGN':
        layout[room.slot_id] = positions
    return _normalise(source, rooms, layout)


def _members(source, layout, rooms, account_id, get, frozen=None):
    members = {}
    for slot, positions in layout.items():
        for ident in positions:
            if ident == -1:
                continue
            op = get(m.Operator, ident)
            if op is None or op.account_id != account_id:
                raise DomainError('BUILDING_STAFF_OWNERSHIP', '进驻名单含未持有干员', 409)
            if frozen is None:
                if op.current_template is not None:
                    raise DomainError('BUILDING_STAFF_TEMPLATE_UNVERIFIED', '形态进驻尚缺独立规则依据', 501)
                phase, level, template = op.evolve_phase, op.level, None
            else:
                value = frozen[str(ident)]
                if type(value) is not dict or set(value) != {'char_id', 'phase', 'level', 'template', 'buff_ids'}:
                    raise _bad()
                if value['char_id'] != op.char_id or value['template'] is not None:
                    raise _bad()
                phase, level, template = value['phase'], value['level'], value['template']
            buffs = source.active_buffs(op.char_id, phase=phase, level=level, room_id=rooms[slot].room_id)
            members[str(ident)] = {'char_id': op.char_id, 'phase': phase, 'level': level,
                'template': template, 'buff_ids': [buff['buffId'] for buff in buffs]}
    if frozen is not None and (type(frozen) is not dict or set(frozen) != set(members)):
        raise _bad()
    return members


def _definition(source, room, origin, command, rooms, previous, account_id, get, frozen=None):
    layout = _transition(source, rooms, previous, room, origin, command)
    return {'schema': SCHEMA, 'data_hash': source.data_hash, 'catalog_hash': source.hash,
        'source_slot_id': room.slot_id, 'source_room_version_id': room.id,
        'source_room_definition_hash': room.definition_hash, 'command': command, 'layout': layout,
        'members': _members(source, layout, rooms, account_id, get, frozen)}


def _payload(row):
    return {'value': 1, 'staff_version_id': row.id, 'sequence': row.sequence,
        'after_version_sequence': row.after_version_sequence, 'room_version_id': row.room_version_id,
        'previous_id': row.previous_id, 'origin': row.origin, 'definition_hash': row.definition_hash}


def validate(data, state, rooms, records, get):
    if not records:
        return {}, set()
    if state is None:
        raise _bad()
    source = _source(data)
    ordered_rooms = sorted(rooms, key=lambda r: r.sequence)
    ordered = sorted(records, key=lambda r: _int(r.sequence, 1))
    if [r.sequence for r in ordered] != list(range(1, len(ordered) + 1)):
        raise _bad()
    layout, current, cursor, previous, previous_cut, at, references = {}, {}, 0, None, len(state.definition['rooms']), state.created_at, set()
    for row in ordered:
        if (str(uuid.UUID(row.id)) != row.id or row.account_id != state.account_id or row.uid != state.uid
                or row.data_hash != state.data_hash or row.catalog_hash != source.hash
                or row.previous_id != previous):
            raise _bad()
        cut = _int(row.after_version_sequence, previous_cut, len(rooms))
        _int(row.assigned_at, at, state.last_observed_at)
        while cursor < cut:
            room = ordered_rooms[cursor]
            current[room.slot_id] = room
            cursor += 1
        room = current.get(row.definition['source_slot_id'])
        if (room is None or room.id != row.room_version_id or room.completed_at > row.assigned_at
                or ordered_rooms[cut - 1].started_at > row.assigned_at
                or cut < len(rooms) and ordered_rooms[cut].started_at < row.assigned_at):
            raise _bad()
        definition = _definition(source, room, row.origin, row.definition['command'], current, layout,
                                 state.account_id, get, row.definition['members'])
        if not same_json_value(row.definition, definition) or row.definition_hash != fingerprint(definition):
            raise _bad()
        event = get(m.DomainEvent, row.event_id)
        if (event is None or event.account_id != state.account_id or event.event_type != CHANGED
                or type(event.occurred_at) is not int or event.occurred_at != row.assigned_at
                or not same_json_value(event.payload, _payload(row)) or event.id in references):
            raise _bad()
        references.add(event.id)
        layout, previous, previous_cut, at = definition['layout'], row.id, cut, row.assigned_at
    for room in ordered_rooms[cursor:]:
        current[room.slot_id] = room
    layout = _normalise(source, current, layout)
    training = get(m.NativeTrainingRoom, state.account_id)
    if training is not None and training.trainee_id in {ident for values in layout.values() for ident in values}:
        raise _bad()
    return layout, references


def prefix_layouts(data, state, rooms, records, get, cuts):
    """Validate one complete history, then derive monotone historical layouts.

    Every referenced row/member/event is replayed by validate on this call.
    Cuts select earlier views of that checked graph; they are not validity
    witnesses and no result is reused between calls or transactions.
    """
    cuts = list(cuts)
    if not cuts:
        return []
    ordered_rooms = sorted(rooms, key=lambda row: row.sequence)
    ordered = sorted(records, key=lambda row: row.sequence)
    previous_room, previous_staff = 0, 0
    for room_cut, staff_cut in cuts:
        _int(room_cut, 1, len(ordered_rooms))
        _int(staff_cut, 0, len(ordered))
        if room_cut < previous_room or staff_cut < previous_staff:
            raise _bad()
        previous_room, previous_staff = room_cut, staff_cut
    validate(data, state, ordered_rooms[:previous_room], ordered[:previous_staff], get)
    if not previous_staff:
        return [{} for _ in cuts]
    source, layouts = _source(data), []
    for room_cut, staff_cut in cuts:
        if not staff_cut:
            layouts.append({})
            continue
        last = ordered[staff_cut - 1]
        _int(last.after_version_sequence, 0, room_cut)
        current = {row.slot_id: row for row in ordered_rooms[:room_cut]}
        layout = _normalise(source, current, last.definition['layout'])
        training = get(m.NativeTrainingRoom, state.account_id)
        if training is not None and training.trainee_id in {ident for values in layout.values() for ident in values}:
            raise _bad()
        layouts.append(layout)
    return layouts


def history(ctx, *, base=None):
    from terralocal.server.domain import building_construction as building

    if base is None:
        state, _, rooms, current = building.history(ctx)
    else:
        state, rooms, current = base
    records = ctx.rows(m.BuildingStaffVersion)
    try:
        layout, references = validate(ctx.data, state, rooms, records, ctx.session.get)
        actual = set(ctx.session.scalars(select(m.DomainEvent.id).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == CHANGED)))
        if references != actual:
            raise _bad()
    except (DomainError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise _bad() from error
    return state, rooms, current, records, layout


def _append(ctx, slot_id, origin, command):
    from terralocal.server.domain import building_construction as building

    building._account(ctx)
    building.reconcile(ctx)
    state, rooms, current, records, previous = history(ctx)
    room = current.get(slot_id)
    if room is None:
        raise DomainError('BUILDING_STAFF_ROOM_REQUIRED', '进驻舱位尚无已建房间', 409)
    source = _source(ctx.data)
    definition = _definition(source, room, origin, command, current, previous, ctx.account_id, ctx.session.get)
    last = max(records, key=lambda r: r.sequence) if records else None
    if (same_json_value(definition['layout'], previous)
            and same_json_value(definition['members'], last.definition['members'] if last else {})):
        return False
    row = m.BuildingStaffVersion(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=state.uid,
        data_hash=state.data_hash, catalog_hash=source.hash, sequence=len(records) + 1,
        after_version_sequence=len(rooms), room_version_id=room.id,
        previous_id=last.id if last else None,
        origin=origin, assigned_at=ctx.now, definition=definition, definition_hash=fingerprint(definition))
    ctx.emit(CHANGED, **{k: v for k, v in _payload(row).items() if k != 'value'})
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == CHANGED, m.DomainEvent.payload['staff_version_id'].as_string() == row.id)).all()
    if len(events) != 1:
        raise _bad()
    row.event_id = events[0].id
    ctx.session.add(row)
    ctx.session.flush()
    history(ctx)
    return True


def assign(ctx, slot_id, positions):
    from terralocal.server.domain import building_construction as building
    from terralocal.server.domain import building_training as training

    _, _, _, _, current = building._account(ctx)
    room = current.get(slot_id)
    if room is None:
        raise DomainError('BUILDING_STAFF_ROOM_REQUIRED', '进驻舱位尚无已建房间', 409)
    if room.room_id == 'TRAINING':
        raise DomainError('BUILDING_STAFF_TRAINING_ROUTE', '训练进驻需沿用独立训练事务', 409)
    positions = _positions(_source(ctx.data), room, positions)
    selected = {ident for ident in positions if ident != -1}
    for ident in selected:
        ctx.operator(ident)
    from terralocal.server.domain.building_training_assist import release_for_assignment

    release_for_assignment(ctx, selected)
    training_room = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    if training_room is not None and training_room.trainee_id in selected:
        training.assign(ctx, training_room.slot_id, [-1, -1])
    _append(ctx, slot_id, 'ASSIGN', {'positions': positions})
    return {}


def assign_native(ctx, slot_id, positions):
    """Keep training's existing transaction; ordinary rooms require an explicit AP source."""
    from terralocal.server.domain import building_construction as building
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.domain import building_training as training

    state, _, _, current = building.history(ctx)
    if state is None:
        return training.assign(ctx, slot_id, positions)
    room = current.get(slot_id)
    if room is None:
        raise DomainError('BUILDING_STAFF_ROOM_REQUIRED', '进驻舱位尚无已建房间', 409)
    if room.room_id == 'TRAINING':
        return training.assign(ctx, slot_id, positions)
    if room.room_id not in _source(ctx.data).rooms:
        raise DomainError('BUILDING_STAFF_ROOM_UNVERIFIED', '此房间类型尚无已接通的普通进驻规则', 501)
    last, _ = morale.history(ctx)
    if last is None:
        raise DomainError('BUILDING_MORALE_PREPARATION_REQUIRED', '普通进驻需要已有明确的干员心情余额和设施状态', 501)
    if room.room_id == 'CONTROL':
        from terralocal.server.domain import building_control_group_adoption as groups
        from terralocal.server.domain import building_control_group_state as group_state
        from terralocal.server.domain import building_control_lda_adoption as control_lda
        from terralocal.server.domain import building_control_lda_state as control_lda_state
        from terralocal.server.domain import building_control_trade_adoption as control_trade
        from terralocal.server.domain import building_control_trade_state as control_trade_state
        from terralocal.server.domain import building_control_training_adoption as control_training
        from terralocal.server.domain import building_control_training_state as control_training_state

        if not control_lda_state.enabled(last.definition.get('production')):
            positions = _positions(_source(ctx.data), room, positions)
            members = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
                for op in [ctx.operator(ident)]]
            if control_lda.needed(ctx.data, members):
                control_lda.adopt(ctx, reason='Ordinary control assignment binds whole LDA all/extra recovery: ' + slot_id)
                last, _ = morale.history(ctx)
        from terralocal.server.domain import building_control_support_adoption as control_support
        from terralocal.server.domain import building_control_support_state as control_support_state

        if not control_support_state.enabled(last.definition.get('production')):
            positions = _positions(_source(ctx.data), room, positions)
            incoming = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
                for op in [ctx.operator(ident)]]
            if control_support.needed(ctx.data, incoming):
                control_support.adopt(ctx, reason='Ordinary control assignment binds whole meeting/companion support: ' + slot_id)
                last, _ = morale.history(ctx)
        if not control_trade_state.enabled(last.definition.get('production')):
            positions = _positions(_source(ctx.data), room, positions)
            members = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
                for op in [ctx.operator(ident)]]
            if control_trade.needed(ctx.data, members):
                control_trade.adopt(ctx, reason='Ordinary control assignment binds complete Karlan trade: ' + slot_id)
                last, _ = morale.history(ctx)
        if not group_state.enabled(last.definition.get('production')):
            positions = _positions(_source(ctx.data), room, positions)
            members = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
                for op in [ctx.operator(ident)]]
            if groups.needed(ctx.data, members):
                groups.adopt(ctx, reason='Ordinary control assignment binds complete group AP: ' + slot_id)
                last, _ = morale.history(ctx)
        source = getattr(ctx.data, 'building_control_training_catalog', None)
        if source is not None and not control_training_state.enabled(last.definition.get('production')):
            positions = _positions(_source(ctx.data), room, positions)
            if any(buff in source.rules for ident in positions if ident != -1 for op in [ctx.operator(ident)]
                    for buff in source.active(op.char_id, phase=op.evolve_phase, level=op.level)):
                control_training.adopt(ctx, reason='Control assignment binds the complete mastery and LGD source: ' + slot_id)
                last, _ = morale.history(ctx)
    from terralocal.server.domain import building_worldly_adoption as worldly
    from terralocal.server.domain import building_worldly_state as worldly_state

    if not worldly_state.enabled(last.definition.get('production')):
        positions = _positions(_source(ctx.data), room, positions)
        members = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
            for op in [ctx.operator(ident)]]
        if worldly.needed(ctx.data, members):
            worldly.adopt(ctx, reason='Ordinary assignment binds the complete Worldly AP consumer: ' + slot_id)
            last, _ = morale.history(ctx)
    if room.room_id in {'WORKSHOP', 'DORMITORY'}:
        positions = _positions(_source(ctx.data), room, positions)
    if room.room_id in {'CONTROL', 'WORKSHOP', 'HIRE', 'MANUFACTURE', 'MEETING'}:
        from terralocal.server.domain import building_production_state as production
        from terralocal.server.domain import building_workshop_adoption as workshop
        from terralocal.server.domain import building_workshop_state as workshop_state

        r6 = getattr(ctx.data, 'building_r6_conditions_catalog', None)
        if r6 is not None:
            positions = _positions(_source(ctx.data), room, positions)
            needed = any(buff['buffId'] in r6.rules for ident in positions if ident != -1
                for op in [ctx.operator(ident)]
                for buff in _source(ctx.data).active_buffs(op.char_id, phase=op.evolve_phase, level=op.level, room_id=room.room_id))
            if needed:
                if not production.is_skilled(last.definition.get('production')):
                    raise DomainError('BUILDING_R6_ADOPTION_REQUIRED', 'R6进驻需要已绑定的联合技能来源', 501)
                if not workshop_state.enabled(last.definition['production']):
                    workshop.adopt(ctx, reason='Ordinary R6 assignment binds the shared consumer base: ' + slot_id)
                last, _ = morale.history(ctx)
                if not workshop_state.r6_enabled(last.definition['production']):
                    workshop.adopt(ctx, reason='Ordinary R6 assignment binds complete shared conditions: ' + slot_id, r6=True)
                last, _ = morale.history(ctx)
    if room.room_id == 'DORMITORY' and any(ident != -1 for ident in positions):
        from terralocal.server.domain import building_dorm_single_adoption as dorm
        from terralocal.server.domain import building_dorm_single_state as dorm_state

        if not dorm_state.enabled(last.definition.get('production')):
            incoming = [(op.char_id, op.evolve_phase, op.level, room.room_id) for ident in positions if ident != -1
                for op in [ctx.operator(ident)]]
            if dorm.needed(ctx.data, incoming):
                dorm.adopt(ctx, reason='Ordinary dorm assignment binds future complete single/own recovery: ' + slot_id)
                last, _ = morale.history(ctx)
        from terralocal.server.domain import building_production_state as production
        from terralocal.server.domain import building_workshop_adoption as workshop
        from terralocal.server.domain import building_workshop_state as workshop_state

        environment = getattr(ctx.data, 'building_workshop_environment_catalog', None)
        needs_environment = environment is not None and any(
            buff['buffId'] in environment.dorm_rules for ident in positions if ident != -1
            for buff in _source(ctx.data).active_buffs(ctx.operator(ident).char_id,
                phase=ctx.operator(ident).evolve_phase, level=ctx.operator(ident).level, room_id='DORMITORY'))
        if needs_environment:
            if not production.is_skilled(last.definition.get('production')):
                raise DomainError('BUILDING_DORM_ENVIRONMENT_ADOPTION_REQUIRED', '条件宿舍恢复需要已绑定的联合技能来源', 501)
            if not workshop_state.enabled(last.definition['production']):
                workshop.adopt(ctx, reason='Ordinary dorm assignment binds conditional recovery base: ' + slot_id)
            last, _ = morale.history(ctx)
            if not workshop_state.environment_enabled(last.definition['production']):
                workshop.adopt(ctx, reason='Ordinary dorm assignment binds conditional recovery: ' + slot_id, environment=True)
    if room.room_id == 'WORKSHOP' and any(ident != -1 for ident in positions):
        from terralocal.server.domain import building_production_state as production
        from terralocal.server.domain import building_workshop_adoption as workshop
        from terralocal.server.domain import building_workshop_state as workshop_state

        if (production.is_skilled(last.definition.get('production'))
                and getattr(ctx.data, 'building_workshop_skill_catalog', None) is not None
                and not workshop_state.enabled(last.definition['production'])):
            workshop.adopt(ctx, reason='Ordinary workshop assignment adopts the fixed instant consumer: ' + slot_id)
        active = set()
        for ident in positions:
            if ident == -1:
                continue
            op = ctx.operator(ident)
            active.update(buff['buffId'] for buff in _source(ctx.data).active_buffs(
                op.char_id, phase=op.evolve_phase, level=op.level, room_id='WORKSHOP'))
        extensions = [
            ('building_workshop_selection_catalog', workshop_state.selection_enabled, 'selection'),
            ('building_workshop_family_catalog', workshop_state.family_enabled, 'family'),
            ('building_workshop_environment_catalog', workshop_state.environment_enabled, 'environment'),
            ('building_workshop_outcome_catalog', workshop_state.outcome_enabled, 'outcome'),
            ('building_workshop_original_cost_catalog', workshop_state.original_cost_enabled, 'original_cost'),
            ('building_workshop_bonus_catalog', workshop_state.bonus_enabled, 'bonus'),
        ]
        for attribute, enabled, flag in extensions:
            last, _ = morale.history(ctx)
            catalog = getattr(ctx.data, attribute, None)
            if (catalog is not None and workshop_state.enabled(last.definition.get('production'))
                    and not enabled(last.definition['production']) and active.intersection(catalog.rules)):
                workshop.adopt(ctx, reason='Ordinary workshop assignment binds material effect: ' + slot_id, **{flag: True})
    return assign(ctx, slot_id, positions)


def release_for_training(ctx, slot_id, operator_id):
    if operator_id is None or not ctx.rows(m.BuildingStaffVersion):
        return False
    _, _, _, _, layout = history(ctx)
    if operator_id not in {ident for positions in layout.values() for ident in positions}:
        return False
    return _append(ctx, slot_id, 'TRAINING_RELEASE', {'operator_id': operator_id})


def construction_guard(ctx, slot_id, room_id, level, *, base=None):
    if not ctx.rows(m.BuildingStaffVersion):
        return
    _, _, _, _, layout = history(ctx, base=base)
    if slot_id in layout:
        capacity = _source(ctx.data).capacity(room_id, level)
        if any(ident != -1 for ident in layout[slot_id][capacity:]):
            raise DomainError('BUILDING_STAFF_CAPACITY', '目标房间人数不足以保留现有进驻', 409)


def inspect(ctx, *, base=None):
    _, _, _, records, layout = history(ctx, base=base)
    latest = max(records, key=lambda r: r.sequence) if records else None
    has_morale = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id) is not None
    return {'available': getattr(ctx.data, 'building_staff_catalog', None) is not None,
        'nativeAssignmentAvailable': has_morale, 'nativeAssignmentVerified': False,
        'baseMoralePersisted': has_morale, 'moraleSupported': False, 'buffEffectsSupported': False,
        'positions': layout, 'qualificationAtAssignment': latest.definition['members'] if latest else {},
        'versions': [{'id': row.id, 'sequence': row.sequence, 'origin': row.origin,
            'roomVersionId': row.room_version_id, 'afterVersionSequence': row.after_version_sequence,
            'previousId': row.previous_id, 'assignedAt': row.assigned_at}
            for row in sorted(records, key=lambda r: r.sequence)]}


def preflight(data, path):
    """Reject missing or inconsistent placement history before migration/restore writes."""
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import BUILDING_STAFF_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        events = (list(db.execute('SELECT * FROM domain_events WHERE event_type=?', (CHANGED,)))
                  if 'domain_events' in tables else [])
        model = m.BuildingStaffVersion
        if model.__tablename__ not in tables:
            if events or version and revision_at_least(version[0], BUILDING_STAFF_REVISION):
                raise ValueError('基建进驻保存缺少已声明的版本表')
            return
        columns = {r[1] for r in db.execute('PRAGMA table_info(building_staff_versions)')}
        if not {c.name for c in model.__table__.columns} <= columns:
            raise ValueError('基建进驻版本表缺少声明字段')

        def convert(entity, raw):
            values = dict(raw)
            for column in entity.__table__.columns:
                if column.type.__class__.__name__ == 'JSON' and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        def rows(entity, account=None):
            if entity.__tablename__ not in tables:
                return []
            query = 'SELECT * FROM "' + entity.__tablename__ + '"'
            return [convert(entity, r) for r in db.execute(query + (' WHERE account_id=?' if account is not None else ''),
                                                         (account,) if account is not None else ())]

        def get(entity, ident):
            if entity.__tablename__ not in tables:
                return None
            keys = list(entity.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(keys) != len(args):
                raise ValueError('基建进驻主键形状不匹配')
            raw = db.execute('SELECT * FROM "' + entity.__tablename__ + '" WHERE ' +
                ' AND '.join('"' + key.name + '"=?' for key in keys), args).fetchone()
            return convert(entity, raw) if raw else None

        records = rows(model)
        if records and (version is None or not revision_at_least(version[0], BUILDING_STAFF_REVISION)):
            raise ValueError('基建进驻记录与较旧数据库版本戳不匹配')
        accounts = {r.account_id for r in records} | {r['account_id'] for r in events}
        try:
            for account in accounts:
                _, references = validate(data, get(m.NativeBuildingAccount, account), rows(m.BuildingRoomVersion, account),
                    [r for r in records if r.account_id == account], get)
                if references != {r['id'] for r in events if r['account_id'] == account}:
                    raise _bad()
        except (DomainError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise ValueError('基建进驻来源或版本记录不匹配') from error
