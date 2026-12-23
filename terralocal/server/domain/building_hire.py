"""Office adoption, durable tag-refresh debits and graph admission.

All state changes use the caller's account transaction. Refresh randomness is
the established local recruitment policy, not an official probability claim.
"""
import copy
import json
import secrets
import sqlite3
import uuid
from contextlib import closing
from fractions import Fraction
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_hire_state as hire
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

EVENT = 'BuildingRecruitTagsRefreshed'


def refresh_event(data, event_id, *, get, account_id, at):
    from terralocal.server.domain import recruitment

    try:
        if type(event_id) is not str or str(uuid.UUID(event_id)) != event_id:
            raise hire.bad()
        row = get(m.DomainEvent, event_id)
        if row is None or row.account_id != account_id or row.event_type != EVENT or row.occurred_at != at:
            raise hire.bad()
        value = row.payload
        if (type(value) is not dict or set(value) != {'value', 'refresh_id', 'office_slot', 'recruit_slot',
                'previous_tags', 'tags', 'seed', 'policy', 'catalog_hash', 'data_hash'}
                or type(value['value']) is not int or value['value'] != 1
                or type(value['refresh_id']) is not str or str(uuid.UUID(value['refresh_id'])) != value['refresh_id']
                or type(value['office_slot']) is not str or not value['office_slot'] or len(value['office_slot']) > 32
                or type(value['recruit_slot']) is not int or not 0 <= value['recruit_slot'] < 4
                or value['policy'] != recruitment.POLICY or value['catalog_hash'] != hire.source(data).hash
                or value['data_hash'] != data.manifest['hash']):
            raise hire.bad()
        config = data.recruitment
        for key in ('previous_tags', 'tags'):
            tags = value[key]
            if (type(tags) is not list or len(tags) != 5 or len(set(tags)) != 5
                    or any(type(tag) is not int or tag not in config.tags for tag in tags)):
                raise hire.bad()
        if not same_json_value(recruitment.fresh_tags(config, value['seed']), value['tags']):
            raise hire.bad()
        return value
    except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise hire.bad() from error


def validate_links(records, event_ids):
    expected = set()
    for row in records:
        command = row.definition.get('command') if type(row.definition) is dict else None
        if type(command) is not dict or 'hire' not in command:
            continue
        action = command['hire']
        if type(action) is dict and action.get('op') == 'REFRESH':
            ident = action.get('event_id')
            if (set(command) != {'hire'} or set(action) != {'op', 'event_id'} or type(ident) is not str
                    or ident in expected or not production.is_hire(row.definition.get('production'))):
                raise hire.bad()
            expected.add(ident)
    if expected != set(event_ids):
        raise hire.bad()


def _commit(ctx, last, point, frame, action):
    projected = skills.hire_action(ctx.data, frame, point.production, action,
        get=ctx.session.get, account_id=ctx.account_id, at=ctx.now)
    last = morale._freeze_observation(ctx, last, point, frame)
    value = morale._definition(last.definition['bindings'], projected.frame, last.definition['members'],
        last.definition['reason'], {'hire': copy.deepcopy(action)}, data=ctx.data, production=projected.production)
    morale._append(ctx, last, 'INPUTS', value)
    morale.history(ctx)
    return {}


def adopt(ctx, *, reason):
    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_manufacture_labor as labor
    from terralocal.server.domain import building_power_math as charging
    from terralocal.server.domain import building_power_state as power
    from terralocal.server.persistence.migrations import BUILDING_HIRE_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_HIRE_REVISION):
        raise DomainError('BUILDING_HIRE_SCHEMA_REQUIRED', '办公室联络轨迹需要先完成数据库迁移', 503)
    last, point, frame = manufacture._point(ctx)
    if production.is_hire(point.production):
        raise DomainError('BUILDING_HIRE_ALREADY_ADOPTED', '已有联络轨迹不能重新采用或重填余额', 409)
    if production.is_power(point.production):
        return _commit(ctx, last, point, frame,
            {'op': 'ADOPT', 'reason': reason, 'catalog_hash': hire.source(ctx.data).hash})
    # The first shared charging source and office source are adopted together;
    # an old base-only office worker need not enter an invalid intermediate v5.
    construction.reconcile(ctx)
    source, state, slots, rooms, _ = construction._account(ctx)
    debit_cut = len(ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(labor.EVENTS))).all())
    context = power.pack(ctx.data, charging.Battery(state.labor_value, Fraction(state.labor_progress),
        source.capacity([row.slot_id for row in slots])), room_cut=len(rooms),
        clearing_cut=len(ctx.rows(m.BuildingSlotClearing)), debit_cut=debit_cut)
    action = {'op': 'ADOPT_OFFICE', 'reason': reason, 'context': context, 'office_catalog_hash': hire.source(ctx.data).hash}
    projected = skills.adopt_power(ctx.data, frame, point.production, last.definition['members'], action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], projected.frame, last.definition['members'],
        last.definition['reason'], {'power': action}, data=ctx.data, production=projected.production)
    morale._append(ctx, last, 'INPUTS', definition)
    morale.history(ctx)
    return {}


def current(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_hire(last.definition.get('production')):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    projected = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    return SimpleNamespace(version=last, point=point, at=at, frame=projected.frame, production=projected.production)


def initialize_new(ctx):
    records = ctx.rows(m.BuildingMoraleVersion)
    if not records or not production.is_hire(max(records, key=lambda row: row.sequence).definition.get('production')):
        return False
    point = current(ctx)
    missing = [slot for slot, row in hire.unpack(ctx.data, point.production['hire_context']).items() if row['pool'] is None]
    for slot in sorted(missing):
        last, observed, frame = manufacture._point(ctx)
        rooms = [row for row in ctx.rows(m.BuildingRoomVersion) if row.slot_id == slot]
        latest = max(rooms, key=lambda row: row.sequence)
        _commit(ctx, last, observed, frame, {'op': 'INITIALIZE', 'slot_id': slot, 'source_id': latest.id})
    return bool(missing)


def refresh_tags(ctx, slot_id):
    from terralocal.server.domain import recruitment

    if type(slot_id) is not int or not 0 <= slot_id < 4:
        raise DomainError('INVALID_RECRUIT_SLOT', '公招槽位应为0至3的整数', 400)
    slot = recruitment.slot_for(ctx, slot_id, {'IDLE'})
    last, point, frame = manufacture._point(ctx)
    if not production.is_hire(point.production):
        raise DomainError('BUILDING_HIRE_ADOPTION_REQUIRED', '标签刷新需要已采用的办公室联络来源', 409)
    offices = hire.unpack(ctx.data, point.production['hire_context'])
    if len(offices) != 1:
        raise DomainError('BUILDING_HIRE_REQUIRED', '当前账号需要唯一的已初始化办公室', 409)
    office = next(iter(offices))
    hire.debit(ctx.data, point.production['hire_context'], office)  # Validate availability before choosing tags.
    last = morale._freeze_observation(ctx, last, point, frame)
    seed, marker = secrets.randbits(63), str(uuid.uuid4())
    tags = recruitment.fresh_tags(ctx.data.recruitment, seed)
    ctx.emit(EVENT, refresh_id=marker, office_slot=office, recruit_slot=slot_id,
        previous_tags=list(slot.available_tags), tags=tags, seed=seed, policy=recruitment.POLICY,
        catalog_hash=hire.source(ctx.data).hash, data_hash=ctx.data.manifest['hash'])
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == EVENT, m.DomainEvent.payload['refresh_id'].as_string() == marker)).all()
    if len(events) != 1:
        raise hire.bad()
    slot.available_tags = list(tags)
    return _commit(ctx, last, point, frame, {'op': 'REFRESH', 'event_id': events[0].id})


def inspect(ctx):
    point = current(ctx)
    if point is None:
        return {'adopted': False, 'catalog': hire.source(ctx.data).definition(), 'nativeAcceptanceVerified': False}
    return {'adopted': True, 'catalog': hire.source(ctx.data).definition(), 'projectedAt': point.at,
        'policy': dict(skills.HIRE_POLICY), 'context': copy.deepcopy(point.production['hire_context']),
        'frame': morale._pack(point.frame), 'nativeAcceptanceVerified': False}


def preflight(data, path):
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import BUILDING_HIRE_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        records = [SimpleNamespace(account_id=row['account_id'], definition=json.loads(row['definition']))
            for row in db.execute('SELECT account_id,definition FROM building_morale_versions')] if 'building_morale_versions' in tables else []
        events = list(db.execute('SELECT id,account_id FROM domain_events WHERE event_type=?', (EVENT,))) if 'domain_events' in tables else []
        cursor_columns = ({row[1] for row in db.execute('PRAGMA table_info(building_morale_cursors)')}
                          if 'building_morale_cursors' in tables else set())
        cursors = [json.loads(row[0]) for row in db.execute('SELECT production FROM building_morale_cursors')
                   if row[0] is not None] if 'production' in cursor_columns else []
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_HIRE_REVISION)
        if (events or any(production.is_hire(row.definition.get('production')) for row in records)
                or any(production.is_hire(value) for value in cursors)) and not declared:
            raise ValueError('办公室联络来源未由数据库版本声明')
        try:
            for account in {row.account_id for row in records} | {row['account_id'] for row in events}:
                validate_links([row for row in records if row.account_id == account],
                               [row['id'] for row in events if row['account_id'] == account])
        except (DomainError, TypeError, ValueError, KeyError, AttributeError) as error:
            raise ValueError('办公室联络刷新事件与轨迹引用不匹配') from error
