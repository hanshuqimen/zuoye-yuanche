"""Versioned base-AP trajectories. Skill composition and natural initialization remain separate."""
import copy
import json
import sqlite3
import uuid
from contextlib import closing
from fractions import Fraction
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_production_state as production_state
from terralocal.server.domain import building_zero_normalization as zero_normalization
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_state import TRANSPORT
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-base-morale-trajectory-v1'
CHANGED = 'BuildingMoraleVersionAppended'
# Traffic rooms remain in construction bindings but have no worker/AP state.
# Preserve the older synthetic marker as well as the matched physical kinds.
NON_STAFF_ROOMS = TRANSPORT | {'TRANSPORT'}
# These are explicit preparation policies, not claims about a retail account.
POLICY = {'scope': 'base-only', 'new_operator_ap': 'explicit-zero',
          'new_facility': 'inactive-until-declared', 'skill_effects_included': False}


def _bad():
    return DomainError('BUILDING_MORALE_HISTORY_INVALID', '基建心情来源、余额或版本记录不匹配', 503)


def _source(data):
    rules = getattr(data, 'building_morale_rules', None)
    if rules is None:
        raise DomainError('BUILDING_MORALE_UNAVAILABLE', '当前版本缺少完整基础心情定义', 501)
    return rules


def _int(value, low=0, high=253_402_300_799):
    if type(value) is not int or not low <= value <= high:
        raise _bad()
    return value


def _pack(frame):
    result = copy.deepcopy(frame)
    for worker in result['workers'].values():
        value = Fraction(worker['ap'])
        worker['ap'] = {'numerator': value.numerator, 'denominator': value.denominator}
    return result


def _unpack(rules, raw):
    frame = copy.deepcopy(raw)
    for worker in frame['workers'].values():
        value = worker['ap']
        if (type(value) is not dict or set(value) != {'numerator', 'denominator'}
                or type(value['numerator']) is not int or value['numerator'] < 0
                or type(value['denominator']) is not int or value['denominator'] < 1):
            raise _bad()
        worker['ap'] = Fraction(value['numerator'], value['denominator'])
    frame = maths.normalise(rules, frame)
    if not same_json_value(_pack(frame), raw):
        raise _bad()
    return frame


def _inactive(kind):
    return {'DORMITORY': 'REST', 'WORKSHOP': 'INSTANT', 'TRAINING': 'TRAINEE'}.get(kind, 'STOPPED')


def _member(source, op, frozen=None):
    if op.current_template is not None and frozen is None:
        raise DomainError('BUILDING_MORALE_TEMPLATE_UNVERIFIED', '形态心情需要独立的资格和技能规则', 501)
    phase, level = (op.evolve_phase, op.level) if frozen is None else (frozen['phase'], frozen['level'])
    buffs = source.active_buffs(op.char_id, phase=phase, level=level)
    expected = {'char_id': op.char_id, 'phase': phase, 'level': level, 'template': None,
                'buff_ids': [row['buffId'] for row in buffs]}
    if frozen is not None and not same_json_value(frozen, expected):
        raise _bad()
    return expected


def _at(records, cut):
    _int(cut, 0, len(records))
    return records[:cut]


def _frame(rules, rooms, staff, diy, bindings, statuses, members, balances):
    if type(bindings) is not dict or set(bindings) != {'room_cut', 'staff_cut', 'diy_cut', 'training'}:
        raise _bad()
    current = {row.slot_id: row for row in _at(rooms, bindings['room_cut'])}
    furniture = {row.slot_id: row for row in _at(diy, bindings['diy_cut'])}
    assignments = _at(staff, bindings['staff_cut'])
    layout = assignments[-1].definition['layout'] if assignments else {}
    positions, facilities = {}, {}
    if type(statuses) is not dict:
        raise _bad()
    for slot, room in current.items():
        if room.room_id in NON_STAFF_ROOMS:
            continue
        if room.room_id not in rules.capacities:
            raise DomainError('BUILDING_MORALE_ROOM_UNVERIFIED', '当前设施缺少基础心情规则', 501)
        comfort = 0
        if room.room_id == 'DORMITORY' and slot in furniture:
            comfort = min(rules.global_comfort_limit, rules.comfort_limits[room.level - 1],
                          furniture[slot].definition['comfort_raw'])
        if slot not in statuses:
            raise _bad()
        facilities[slot] = {'kind': room.room_id, 'level': room.level, 'comfort': comfort, 'status': statuses[slot]}
    if set(statuses) != set(facilities):
        raise _bad()
    for slot, assigned in layout.items():
        for index, ident in enumerate(assigned):
            if ident == -1:
                continue
            if str(ident) in positions:
                raise _bad()
            positions[str(ident)] = (slot, index)
    training = bindings['training']
    if training is not None:
        from terralocal.server.domain import building_training_journal as journal

        if type(training) is dict and training.get('schema') == journal.BINDING_SCHEMA:
            roles = journal.positions(training)
            slot = training['slot_id']
        else:
            if type(training) is not dict or set(training) != {'slot_id', 'trainee_id'}:
                raise _bad()
            slot, ident = training['slot_id'], _int(training['trainee_id'], 1, 2_147_483_647)
            roles = {str(ident): (slot, 1)}
        if slot not in facilities or facilities[slot]['kind'] != 'TRAINING' or set(roles) & set(positions):
            raise _bad()
        positions.update(roles)
    if set(balances) != set(members) or not set(positions) <= set(members):
        raise _bad()
    workers = {ident: {'char_id': member['char_id'], 'slot_id': positions.get(ident, ('', -1))[0],
        'index': positions.get(ident, ('', -1))[1], 'ap': balances[ident]} for ident, member in members.items()}
    return maths.normalise(rules, {'rooms': facilities, 'workers': workers})


def _payload(row):
    return {'value': 1, 'morale_version_id': row.id, 'sequence': row.sequence, 'previous_id': row.previous_id,
            'origin': row.origin, 'definition_hash': row.definition_hash}


def _definition(bindings, frame, members, reason, command=None, *, data=None, production=None, staff_steps=None):
    value = {'schema': SCHEMA, 'policy': dict(POLICY), 'reason': reason, 'bindings': copy.deepcopy(bindings),
             'frame': _pack(frame), 'members': copy.deepcopy(members), 'command': command or {}}
    if production is not None:
        if production_state.is_skilled(production):
            from terralocal.server.domain.building_skill_state import with_members

            production = with_members(data, production, members)
        result = (production_state.normalize(data, frame, production, staff_steps=staff_steps)
            if staff_steps is not None else production_state.normalize(data, frame, production))
        trajectory, policy = production_state.descriptor(result.production)
        value.update(schema=trajectory, policy=dict(policy),
                     frame=_pack(result.frame), production=result.production)
    return value


def _validate_normal_form(data, frame, value):
    normalized = production_state.forecast(data, frame, value['production'], 0)
    if (not same_json_value(_pack(normalized.frame), value['frame'])
            or not same_json_value(normalized.production, value['production'])):
        raise _bad()


def validate(data, base, rooms, staff, diy, records, get):
    if not records:
        return None, set()
    if base is None:
        raise _bad()
    rules, source = _source(data), data.building_staff_catalog
    rooms, staff, diy = [sorted(values, key=lambda r: r.sequence) for values in (rooms, staff, diy)]
    ordered = sorted(records, key=lambda r: _int(r.sequence, 1))
    if [row.sequence for row in ordered] != list(range(1, len(ordered) + 1)):
        raise _bad()
    from terralocal.server.domain import building_dorm_single_state as dorm

    if any(type(row.definition) is dict and dorm.enabled(row.definition.get('production')) for row in ordered):
        from terralocal.server.domain import building_staffing as staffing

        staffing.validate(data, base, rooms, staff, get)
    previous, previous_frame, references = None, None, set()
    for row in ordered:
        value = row.definition
        joint = production_state.is_joint(value)
        if (str(uuid.UUID(row.id)) != row.id or row.account_id != base.account_id or row.uid != base.uid
                or row.data_hash != base.data_hash or row.catalog_hash != rules.hash
                or row.previous_id != (previous.id if previous else None)
                or type(value) is not dict or set(value) != {'schema', 'policy', 'reason', 'bindings', 'frame', 'members', 'command'} | ({'production'} if joint else set())
                or value['schema'] != (production_state.descriptor(value['production'])[0] if joint else SCHEMA)
                or not same_json_value(value['policy'], production_state.descriptor(value['production'])[1] if joint else POLICY)
                or type(value['reason']) is not str or not value['reason'].strip() or len(value['reason']) > 500
                or type(value['members']) is not dict or type(value['command']) is not dict
                or row.definition_hash != fingerprint(value)):
            raise _bad()
        _int(row.observed_at, previous.observed_at if previous else base.created_at)
        frame = _unpack(rules, value['frame'])
        if joint:
            if production_state.is_skilled(value['production']):
                from terralocal.server.domain.building_skill_state import context

                if not same_json_value(value['production']['skill_context'], context(data, value['members'])):
                    raise _bad()
                if (production_state.is_power(value['production'])
                        and value['production']['power_context']['room_cut'] != value['bindings']['room_cut']):
                    raise _bad()
        for ident, member in value['members'].items():
            if ident not in frame['workers']:
                raise _bad()
            op = get(m.Operator, int(ident))
            if op is None or op.account_id != base.account_id:
                raise _bad()
            _member(source, op, member)
        bindings = value['bindings']
        statuses = {slot: room['status'] for slot, room in frame['rooms'].items()}
        canonical = _frame(rules, rooms, staff, diy, bindings, statuses, value['members'],
                           {ident: worker['ap'] for ident, worker in frame['workers'].items()})
        if not same_json_value(_pack(canonical), value['frame']):
            raise _bad()
        from terralocal.server.domain.building_training_journal import validate_bound_state

        validate_bound_state(data, row, get)
        for name, entries, at in (('room_cut', rooms, 'started_at'), ('staff_cut', staff, 'assigned_at'), ('diy_cut', diy, 'saved_at')):
            cut = bindings[name]
            minimum = previous.definition['bindings'][name] if previous else 0
            _int(cut, minimum, len(entries))
            if (cut and getattr(entries[cut - 1], at) > row.observed_at
                    or cut < len(entries) and getattr(entries[cut], at) < row.observed_at):
                raise _bad()
            if previous and row.origin == 'INPUTS' and any(getattr(item, at) != row.observed_at for item in entries[minimum:cut]):
                raise _bad()
        if previous is None:
            if row.origin != 'PREPARE' or value['command'] or joint:
                raise _bad()
        else:
            old = previous.definition
            if value['reason'] != old['reason'] or row.origin == 'PREPARE':
                raise _bad()
            if joint:
                from terralocal.server.domain.building_production_validation import step

                with zero_normalization.capture(data) as evidence:
                    expected = step(data, previous, previous_frame, row, rooms, staff, diy,
                        get=evidence.reader(get))
                    normalized_already = evidence.matches(data, frame, value['production'])
                if not normalized_already:
                    _validate_normal_form(data, frame, value)
            elif production_state.is_joint(old):
                raise _bad()
            elif row.origin == 'OBSERVE':
                expected = maths.advance(rules, previous_frame, row.observed_at - previous.observed_at).frame
                if (row.observed_at == previous.observed_at or value['command']
                        or not same_json_value(bindings, old['bindings'])
                        or not same_json_value(value['members'], old['members'])):
                    raise _bad()
            elif row.origin in {'INPUTS', 'ACTIVITY'}:
                if row.observed_at != previous.observed_at:
                    raise _bad()
                aps = {ident: previous_frame['workers'][ident]['ap'] if ident in previous_frame['workers'] else Fraction(0)
                       for ident in value['members']}
                if not set(old['members']) <= set(value['members']):
                    raise _bad()
                prior_status = {slot: prior['status'] for slot, prior in previous_frame['rooms'].items()}
                expected_status = {slot: prior_status[slot] if slot in previous_frame['rooms']
                    and room['kind'] == previous_frame['rooms'][slot]['kind'] else _inactive(room['kind'])
                    for slot, room in frame['rooms'].items()}
                if row.origin == 'ACTIVITY':
                    changes = value['command'].get('states')
                    if (set(value['command']) != {'states'} or type(changes) is not dict or not changes
                            or not set(changes) <= set(expected_status) or not same_json_value(bindings, old['bindings'])
                            or not same_json_value(value['members'], old['members'])):
                        raise _bad()
                    expected_status.update(changes)
                elif value['command']:
                    raise _bad()
                expected = _frame(rules, rooms, staff, diy, bindings, expected_status, value['members'], aps)
                if same_json_value(value, old):
                    raise _bad()
            else:
                raise _bad()
            if not same_json_value(_pack(expected), value['frame']):
                raise _bad()
        event = get(m.DomainEvent, row.event_id)
        if (event is None or event.account_id != row.account_id or event.event_type != CHANGED
                or type(event.occurred_at) is not int or event.occurred_at != row.observed_at
                or not same_json_value(event.payload, _payload(row)) or event.id in references):
            raise _bad()
        references.add(event.id)
        previous, previous_frame = row, frame
    return previous_frame, references


def _capture(ctx, old, *, states=None, balances=None, allow_new_zero=False):
    from terralocal.server.domain import building_staffing as staffing

    base, rooms, current, staff, _ = staffing.history(ctx)
    if base is None:
        raise DomainError('BUILDING_MORALE_BASE_REQUIRED', '心情保存需要明确的基建来源', 409)
    diy = ctx.rows(m.BuildingDiyVersion)
    trainee = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    from terralocal.server.domain.building_training_assist import current_binding

    bindings = {'room_cut': len(rooms), 'staff_cut': len(staff), 'diy_cut': len(diy),
        'training': current_binding(trainee, ctx.rows(m.TrainingAssistVersion))}
    rules, source = _source(ctx.data), ctx.data.building_staff_catalog
    members = {str(op.id): _member(source, op) for op in ctx.rows(m.Operator)}
    before = _unpack(rules, old['frame']) if old else {'rooms': {}, 'workers': {}}
    statuses = states if states is not None else {slot: before['rooms'][slot]['status']
        if slot in before['rooms'] and room.room_id == before['rooms'][slot]['kind'] else _inactive(room.room_id)
        for slot, room in current.items() if room.room_id not in NON_STAFF_ROOMS}
    if balances is None:
        balances = {ident: before['workers'][ident]['ap'] if ident in before['workers'] else Fraction(0) for ident in members}
    elif allow_new_zero:
        if not set(balances) <= set(members):
            raise _bad()
        balances = {ident: balances.get(ident, Fraction(0)) for ident in members}
    frame = _frame(rules, sorted(rooms, key=lambda r: r.sequence), sorted(staff, key=lambda r: r.sequence),
                   sorted(diy, key=lambda r: r.sequence), bindings, statuses, members, balances)
    return base, bindings, frame, members


def history(ctx, *, check_current=True):
    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_hire as hire
    from terralocal.server.domain import validation_memo as memo

    records = ctx.rows(m.BuildingMoraleVersion)
    office_events = set(ctx.session.scalars(select(m.DomainEvent.id).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == hire.EVENT)))
    hire.validate_links(records, office_events)
    actual = set(ctx.session.scalars(select(m.DomainEvent.id).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == CHANGED)))
    if not records:
        if actual or ctx.session.get(m.BuildingMoraleCursor, ctx.account_id) is not None:
            raise _bad()
        return None, None
    construction.history(ctx)
    base, rooms = ctx.session.get(m.NativeBuildingAccount, ctx.account_id), ctx.rows(m.BuildingRoomVersion)
    staff, diy = ctx.rows(m.BuildingStaffVersion), ctx.rows(m.BuildingDiyVersion)
    proof = memo.value(ctx, 'construction')[4]
    inputs = {'native': base, 'rooms': rooms, 'staff': staff, 'diy': diy, 'records': records,
        'operators': ctx.rows(m.Operator), 'training': ctx.session.get(m.NativeTrainingRoom, ctx.account_id),
        'training_versions': ctx.rows(m.TrainingAssistVersion), 'training_paid': ctx.rows(m.TrainingAssistJob),
        'training_jobs': ctx.rows(m.TrainingJob),
        'cursor': ctx.session.get(m.BuildingMoraleCursor, ctx.account_id), 'events': sorted(actual),
        'office_events': sorted(office_events),
        'construction_witness': memo.witness(ctx, 'construction')}

    def check(get):
        try:
            if proof and same_json_value(proof['morale_records'], memo.snapshot(records)):
                frame, expected = copy.deepcopy(proof['root_frame']), set(proof['morale_references'])
            else:
                frame, expected = validate(ctx.data, base, rooms, staff, diy, records, get)
            last = max(records, key=lambda r: r.sequence)
            if actual != expected:
                raise _bad()
            if check_current:
                _, bindings, current, members = _capture(ctx, last.definition)
                candidate = _definition(bindings, current, members, last.definition['reason'], last.definition['command'],
                    data=ctx.data, production=last.definition.get('production'))
                if not same_json_value(candidate, last.definition):
                    raise _bad()
            return last, frame
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
            raise _bad() from error

    checked = memo.evaluate(ctx, ('morale', check_current), inputs, check)
    return checked[0], copy.deepcopy(checked[1])


def _append(ctx, previous, origin, definition, *, version_id=None):
    if version_id is not None and (type(version_id) is not str or str(uuid.UUID(version_id)) != version_id):
        raise _bad()
    base = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    row = m.BuildingMoraleVersion(id=version_id or str(uuid.uuid4()), account_id=ctx.account_id, uid=base.uid,
        data_hash=base.data_hash, catalog_hash=_source(ctx.data).hash, sequence=previous.sequence + 1 if previous else 1,
        previous_id=previous.id if previous else None, origin=origin, observed_at=ctx.now,
        definition=definition, definition_hash=fingerprint(definition))
    ctx.emit(CHANGED, **{key: value for key, value in _payload(row).items() if key != 'value'})
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == CHANGED, m.DomainEvent.payload['morale_version_id'].as_string() == row.id)).all()
    if len(events) != 1:
        raise _bad()
    row.event_id = events[0].id
    ctx.session.add(row)
    ctx.session.flush()
    from terralocal.server.domain.building_morale_cursor import bind

    bind(ctx, row)
    from terralocal.server.domain.building_training_assist import refresh_eta

    refresh_eta(ctx, row)
    return row


def prepare(ctx, balances, states, *, reason):
    """Explicit audited balances; never initialize morale from a maximum/capacity."""
    if ctx.rows(m.BuildingMoraleVersion):
        raise DomainError('BUILDING_MORALE_ALREADY_PREPARED', '已有心情轨迹不能被重新准备覆盖', 409)
    if type(reason) is not str or not reason.strip() or len(reason) > 500 or type(balances) is not dict or type(states) is not dict:
        raise DomainError('BUILDING_MORALE_PREPARATION_INVALID', '心情准备需要明确余额、设施状态和原因', 409)
    from terralocal.server.domain import building_construction as building

    building.reconcile(ctx)
    try:
        _, bindings, frame, members = _capture(ctx, None, states=states, balances=balances)
    except DomainError as error:
        if error.status == 501:
            raise
        raise DomainError('BUILDING_MORALE_PREPARATION_INVALID', '准备余额或设施状态不匹配，不能自动补齐', 409) from error
    if any(type(value) is not int for value in balances.values()):
        raise DomainError('BUILDING_MORALE_PREPARATION_INVALID', '准备余额必须为明确整数', 409)
    _append(ctx, None, 'PREPARE', _definition(bindings, frame, members, reason))
    history(ctx)
    return {}


def _observe(ctx, last, frame):
    from terralocal.server.domain import building_construction as building
    from terralocal.server.domain.building_morale_cursor import observe

    base = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    building_changed = False
    if base.last_observed_at < ctx.now:
        building_changed = building.reconcile(ctx)
    changed = observe(ctx, last, frame)
    return last, changed or bool(building_changed and production_state.is_power(last.definition.get('production')))


def _freeze_observation(ctx, last, point, frame):
    """Keep one immutable endpoint when inputs change, rather than one per poll."""
    if point.observed_at != ctx.now:
        raise _bad()
    if last.observed_at == ctx.now:
        return last
    value = copy.deepcopy(last.definition)
    value['frame'], value['command'] = _pack(frame), {}
    if production_state.is_joint(value):
        value['production'] = copy.deepcopy(point.production)
    return _append(ctx, last, 'OBSERVE', value)


def _inputs(value):
    result = {**{key: item for key, item in value.items() if key not in {'frame', 'command'}},
        'frame': {'rooms': value['frame']['rooms'], 'workers': {ident: {
            key: item for key, item in worker.items() if key != 'ap'} for ident, worker in value['frame']['workers'].items()}}}
    if production_state.is_joint(value):
        result = copy.deepcopy(result)
        result['production'] = production_state.input_signature(value['production'])
        for room in result['frame']['rooms'].values():
            if (room['kind'] == 'MANUFACTURE'
                    or production_state.is_trading(value['production']) and room['kind'] == 'TRADING'
                    or production_state.is_hire(value['production']) and room['kind'] == 'HIRE'
                    or production_state.is_meeting(value['production']) and room['kind'] == 'MEETING'
                    or 'training_context' in value['production'] and room['kind'] == 'TRAINING'):
                room['status'] = 'DERIVED'
    return result


def reconcile(ctx):
    last, frame = history(ctx)
    if last is None:
        return False
    _, changed = _observe(ctx, last, frame)
    return changed


def refresh(ctx):
    """Close old inputs before recording changes made at this transaction's time."""
    from terralocal.server.domain.building_morale_cursor import read

    last, frame = history(ctx, check_current=False)
    if last is None:
        return False
    last, observed = _observe(ctx, last, frame)
    point, current_frame = read(ctx, last, frame)
    from terralocal.server.domain import building_control_trade_adoption as control_trade

    adopted_trade = control_trade.bind_current(ctx, last, point, current_frame)
    if adopted_trade is not None:
        last = adopted_trade
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_control_group_adoption as groups

    adopted_groups = groups.bind_current(ctx, last, point, current_frame)
    if adopted_groups is not None:
        last = adopted_groups
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_control_lda_adoption as control_lda

    adopted_lda = control_lda.bind_current(ctx, last, point, current_frame)
    if adopted_lda is not None:
        last = adopted_lda
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_control_support_adoption as control_support

    adopted_support = control_support.bind_current(ctx, last, point, current_frame)
    if adopted_support is not None:
        last = adopted_support
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_worldly_adoption as worldly

    adopted_worldly = worldly.bind_current(ctx, last, point, current_frame)
    if adopted_worldly is not None:
        last = adopted_worldly
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_training_assist as training

    adopted_training = training.bind_current_worldly(ctx, last, point, current_frame)
    if adopted_training is not None:
        last = adopted_training
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_workshop_adoption as workshop

    adopted = workshop.bind_current_selection(ctx, last, point, current_frame)
    if adopted is not None:
        last = adopted
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    from terralocal.server.domain import building_dorm_single_adoption as dorm_adoption
    from terralocal.server.domain import building_dorm_single_state as dorm_state

    adopted_dorm = dorm_adoption.bind_current(ctx, last, point, current_frame)
    if adopted_dorm is not None:
        last = adopted_dorm
        frame = _unpack(_source(ctx.data), last.definition['frame'])
        point, current_frame = read(ctx, last, frame)
        observed = True
    balances = {ident: worker['ap'] for ident, worker in current_frame['workers'].items()}
    _, bindings, after, members = _capture(ctx, last.definition, balances=balances, allow_new_zero=True)
    steps = None
    if dorm_state.enabled(point.production):
        records = sorted(ctx.rows(m.BuildingStaffVersion), key=lambda row: row.sequence)
        steps = dorm_state.staff_steps(records[last.definition['bindings']['staff_cut']:bindings['staff_cut']])
    definition = _definition(bindings, after, members, last.definition['reason'],
        data=ctx.data, production=point.production, staff_steps=steps)
    if same_json_value(_inputs(definition), _inputs(last.definition)):
        return observed
    last = _freeze_observation(ctx, last, point, current_frame)
    _append(ctx, last, 'INPUTS', definition)
    history(ctx)
    return True


def set_activity(ctx, states):
    from terralocal.server.domain.building_morale_cursor import read

    reconcile(ctx)
    last, root_frame = history(ctx)
    if last is None:
        raise DomainError('BUILDING_MORALE_PREPARATION_REQUIRED', '设施状态需要已准备的明确心情轨迹', 409)
    point, frame = read(ctx, last, root_frame)
    if type(states) is not dict or not states or not set(states) <= set(frame['rooms']):
        raise DomainError('BUILDING_MORALE_ACTIVITY_INVALID', '设施状态必须引用当前明确房间', 409)
    after = copy.deepcopy(frame)
    for slot, state in states.items():
        after['rooms'][slot]['status'] = state
    maths.normalise(_source(ctx.data), after)
    production = point.production
    if production_state.is_joint(last.definition):
        projected = production_state.activity(ctx.data, after, production, states)
        after, production = projected.frame, projected.production
    if same_json_value(_pack(after), _pack(frame)) and same_json_value(production, point.production):
        return {}
    last = _freeze_observation(ctx, last, point, frame)
    value = copy.deepcopy(last.definition)
    value['frame'], value['command'] = _pack(after), {'states': dict(states)}
    if production_state.is_joint(value):
        value['production'] = production
    _append(ctx, last, 'ACTIVITY', value)
    history(ctx)
    return {}


def inspect(ctx):
    from terralocal.server.domain.building_morale_cursor import project, read

    last, root_frame = history(ctx)
    flags = {'prepared': last is not None, 'nativeAvailable': False,
             'skillEffectsIncluded': last is not None and production_state.is_skilled(last.definition.get('production')),
             'naturalInitializationVerified': False}
    if last is None:
        return flags
    point, frame = read(ctx, last, root_frame)
    forecast = project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), point.production)
    return {**flags, 'versionId': last.id, 'sequence': last.sequence, 'observedAt': point.observed_at,
        'wireProjectionAvailable': True, 'wireScope': 'explicit-base-only',
        'versionObservedAt': last.observed_at, 'observationStorage': 'cursor',
        'projectedAt': max(ctx.now, point.observed_at), 'clockBackwards': ctx.now < point.observed_at,
        'policy': copy.deepcopy(last.definition['policy']), 'reason': last.definition['reason'], 'stored': copy.deepcopy(point.frame),
        'production': copy.deepcopy(forecast.production),
        'projected': _pack(forecast.frame),
        'baseRates': {ident: maths.wire_rate_compat(rate) for ident, rate in forecast.rates.items()}}


def preflight(data, path):
    """Check the complete trajectory read-only before startup/restore can migrate anything."""
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import (
        BUILDING_MEETING_COLLECTION_REVISION,
        BUILDING_MORALE_REVISION,
        BUILDING_NATURAL_REVISION,
        BUILDING_POWER_REVISION,
        BUILDING_SKILL_REVISION,
        BUILDING_TRADING_REVISION,
        BUILDING_TRAINING_ASSIST_REVISION,
        BUILDING_WORKSHOP_REVISION,
        revision_at_least,
    )

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        events = list(db.execute('SELECT * FROM domain_events WHERE event_type=?', (CHANGED,))) if 'domain_events' in tables else []
        model = m.BuildingMoraleVersion
        if model.__tablename__ not in tables:
            if events or version and revision_at_least(version[0], BUILDING_MORALE_REVISION):
                raise ValueError('基建心情保存缺少已声明的轨迹表')
            return
        columns = {row[1] for row in db.execute('PRAGMA table_info(building_morale_versions)')}
        if not {column.name for column in model.__table__.columns} <= columns:
            raise ValueError('基建心情轨迹表缺少声明字段')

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
            return [convert(entity, row) for row in db.execute(query + (' WHERE account_id=?' if account is not None else ''),
                                                             (account,) if account is not None else ())]

        def get(entity, ident):
            if entity.__tablename__ not in tables:
                return None
            keys = list(entity.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(keys) != len(args):
                raise ValueError('基建心情主键形状不匹配')
            raw = db.execute('SELECT * FROM "' + entity.__tablename__ + '" WHERE ' +
                ' AND '.join('"' + key.name + '"=?' for key in keys), args).fetchone()
            return convert(entity, raw) if raw else None

        records = rows(model)
        if (any(type(row.definition) is dict and type(row.definition.get('production')) is dict
                and 'training_context' in row.definition['production'] for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_TRAINING_ASSIST_REVISION))):
            raise ValueError('训练协助轨迹尚未由数据库版本声明')
        if (any(type(row.definition) is dict and row.definition.get('schema') == production_state.WORKSHOP_TRAJECTORY_SCHEMA
                for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_WORKSHOP_REVISION))):
            raise ValueError('加工消费者轨迹尚未由数据库版本声明')
        if (any(type(row.definition) is dict and production_state.is_meeting(row.definition.get('production')) for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_MEETING_COLLECTION_REVISION))):
            raise ValueError('会客室采集轨迹尚未由数据库版本声明')
        if (any(type(row.definition) is dict and row.definition.get('schema') == production_state.POWER_TRAJECTORY_SCHEMA for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_POWER_REVISION))):
            raise ValueError('充能联合轨迹尚未由数据库版本声明')
        if (any(type(row.definition) is dict and row.definition.get('schema') == production_state.SKILL_TRAJECTORY_SCHEMA for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_SKILL_REVISION))):
            raise ValueError('技能联合轨迹尚未由数据库版本声明')
        if (any(type(row.definition) is dict and type(row.definition.get('command')) is dict
                and 'natural_ap' in row.definition['command'] for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_NATURAL_REVISION))):
            raise ValueError('首次心情来源尚未由数据库版本声明')
        if records and (version is None or not revision_at_least(version[0], BUILDING_MORALE_REVISION)):
            raise ValueError('基建心情轨迹与较旧数据库版本戳不匹配')
        if (any(type(row.definition) is dict and row.definition.get('schema') == production_state.TRADING_TRAJECTORY_SCHEMA
                for row in records)
                and (version is None or not revision_at_least(version[0], BUILDING_TRADING_REVISION))):
            raise ValueError('贸易联合轨迹尚未由数据库版本声明')
        try:
            for account in {row.account_id for row in records} | {row['account_id'] for row in events}:
                owned = [row for row in records if row.account_id == account]
                _, refs = validate(data, get(m.NativeBuildingAccount, account), rows(m.BuildingRoomVersion, account),
                    rows(m.BuildingStaffVersion, account), rows(m.BuildingDiyVersion, account), owned, get)
                if refs != {row['id'] for row in events if row['account_id'] == account}:
                    raise _bad()
                if owned:
                    # Inputs are additionally matched by current room/staff/DIY cuts and owned roster.
                    last = max(owned, key=lambda row: row.sequence).definition
                    if (last['bindings']['room_cut'] != len(rows(m.BuildingRoomVersion, account))
                            or last['bindings']['staff_cut'] != len(rows(m.BuildingStaffVersion, account))
                            or last['bindings']['diy_cut'] != len(rows(m.BuildingDiyVersion, account))
                            or set(last['members']) != {str(op.id) for op in rows(m.Operator, account)}):
                        raise _bad()
                    for op in rows(m.Operator, account):
                        if not same_json_value(_member(data.building_staff_catalog, op), last['members'][str(op.id)]):
                            raise _bad()
                    room = get(m.NativeTrainingRoom, account)
                    from terralocal.server.domain.building_training_assist import current_binding

                    trainee = current_binding(room, rows(m.TrainingAssistVersion, account))
                    if not same_json_value(trainee, last['bindings']['training']):
                        raise _bad()
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError('基建心情来源、余额或版本记录不匹配') from error
