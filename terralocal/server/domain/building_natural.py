"""Stage-gated base entry and explicit first-ownership AP sources.

Existing prepared bases stay opted out. New first-ownership grants preserve the
historical implicit-zero contract by using a separate, replayable command.
"""
import copy
import json
import sqlite3
import uuid
from contextlib import closing
from fractions import Fraction
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_trading_state as trade_state
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.stage_access import StageAccess
from terralocal.server.gamedata.building_natural import POLICY
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

EVENT = 'BuildingNaturalInitialized'
SCHEMA = 'ordinary-base-natural-source-v1'


def _bad():
    return DomainError('BUILDING_NATURAL_SOURCE_INVALID', '基建初始来源、首次心情或入口记录不匹配', 503)


def _source(data):
    value = getattr(data, 'building_natural_catalog', None)
    if value is None:
        raise DomainError('BUILDING_NATURAL_UNAVAILABLE', '当前数据缺少匹配的普通基建初始来源', 501)
    return value


def _payload(row):
    return {'value': 1, 'source_id': row.id, 'definition_hash': row.definition_hash, 'catalog_hash': row.catalog_hash}


def validate(data, row, get):
    if row is None:
        return None
    source = _source(data)
    value, account = row.definition, get(m.Account, row.account_id)
    if (type(value) is not dict or set(value) != {'schema', 'policy', 'source_id', 'uid', 'data_hash', 'catalog_hash',
            'initialized_at', 'gate', 'base_event_id', 'root_morale_id', 'initial_members'}
            or value['schema'] != SCHEMA or not same_json_value(value['policy'], POLICY)
            or account is None or account.uid != row.uid or row.data_hash != data.manifest['hash']
            or row.catalog_hash != source.hash or str(uuid.UUID(row.id)) != row.id
            or type(row.initialized_at) is not int or not account.created_at <= row.initialized_at <= 253_402_300_799
            or value['source_id'] != row.id or value['uid'] != row.uid or value['data_hash'] != row.data_hash
            or value['catalog_hash'] != row.catalog_hash or value['initialized_at'] != row.initialized_at
            or row.definition_hash != fingerprint(value)):
        raise _bad()
    gate = value['gate']
    if (type(gate) is not dict or set(gate) != {'stage_id', 'stars', 'clear_count'}
            or gate['stage_id'] != source.stage_id or type(gate['stars']) is not int or not 1 <= gate['stars'] <= 3
            or type(gate['clear_count']) is not int or gate['clear_count'] < 1):
        raise _bad()
    event, base = get(m.DomainEvent, row.event_id), get(m.NativeBuildingAccount, row.account_id)
    root = get(m.BuildingMoraleVersion, value['root_morale_id'])
    if (event is None or event.event_type != EVENT or event.account_id != row.account_id
            or event.occurred_at != row.initialized_at or not same_json_value(event.payload, _payload(row))
            or base is None or base.uid != row.uid or base.data_hash != row.data_hash
            or base.created_at != row.initialized_at or base.preparation_event_id != value['base_event_id']
            or base.definition['cleaned_slots'] != [source.control_slot_id] or len(base.definition['rooms']) != 1
            or base.definition['labor_value'] != source.labor or base.definition['labor_progress'] != 0
            or root is None or root.account_id != row.account_id or root.uid != row.uid
            or root.origin != 'PREPARE' or root.sequence != 1 or root.observed_at != row.initialized_at
            or type(root.definition) is not dict):
        raise _bad()
    room = base.definition['rooms'][0]
    if room['slot_id'] != source.control_slot_id or room['room_id'] != 'CONTROL' or room['level'] != 1:
        raise _bad()
    members = value['initial_members']
    if type(members) is not list or not members or set(root.definition['members']) != {str(v['id']) for v in members}:
        raise _bad()
    seen = set()
    for member in members:
        if type(member) is not dict or set(member) != {'id', 'char_id', 'gained_at'} or type(member['id']) is not int:
            raise _bad()
        ident, op = str(member['id']), get(m.Operator, member['id'])
        if (ident in seen or op is None or op.account_id != row.account_id or op.char_id != member['char_id']
                or op.gained_at != member['gained_at'] or not 0 <= op.gained_at <= row.initialized_at):
            raise _bad()
        seen.add(ident)
        maximum = data.building_staff_catalog.character(op.char_id)['maximum_ap']
        worker = root.definition['frame']['workers'][ident]
        if (worker['char_id'] != op.char_id or worker['slot_id'] != '' or worker['index'] != -1
                or not same_json_value(worker['ap'], {'numerator': maximum, 'denominator': 1})):
            raise _bad()
    return row


def read(ctx):
    try:
        row = validate(ctx.data, ctx.session.get(m.BuildingNaturalSource, ctx.account_id), ctx.session.get)
        events = set(ctx.session.scalars(select(m.DomainEvent.id).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT)))
        if events != ({row.event_id} if row is not None else set()):
            raise _bad()
        return row
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise _bad() from error


def enter(ctx):
    state, _, _, _ = construction.history(ctx)
    if state is not None:
        read(ctx)
        return {}  # Do not adopt or refill an existing prepared baseline.
    from terralocal.server.persistence.migrations import BUILDING_NATURAL_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_NATURAL_REVISION):
        raise DomainError('BUILDING_NATURAL_SCHEMA_REQUIRED', '初始基建来源需要先完成数据库迁移', 503)
    source = _source(ctx.data)
    selected = StageAccess(ctx).select(source.stage_id, required=True)
    if (selected.source != 'stage_table' or any(selected.data.get(key) != ctx.data.stages[source.stage_id].get(key)
            for key in ('code', 'stageType', 'difficulty'))):
        raise DomainError('BUILDING_INITIAL_STAGE_SOURCE', '基建入口需要匹配的普通主线定义', 409)
    progress = ctx.session.get(m.StageProgress, (ctx.account_id, source.stage_id))
    if progress is None or progress.stars < 1 or progress.clear_count < 1:
        raise DomainError('BUILDING_LOCKED', '普通主线0-11通关后开放基建', 409)
    account = ctx.session.get(m.Account, ctx.account_id)
    if ctx.now < account.created_at:
        raise DomainError('BUILDING_CLOCK_REWOUND', '基建入口时间不能早于本地账号创建时间', 409)
    construction.prepare(ctx, [source.control_slot_id],
        {source.control_slot_id: {'room_id': 'CONTROL', 'level': 1}}, labor_value=source.labor,
        reason='Ordinary stage-gated automatic control and root-clearing source', actor='system-natural-base')
    owned = sorted(ctx.rows(m.Operator), key=lambda op: op.id)
    balances = {str(op.id): ctx.data.building_staff_catalog.character(op.char_id)['maximum_ap'] for op in owned}
    morale.prepare(ctx, balances, {source.control_slot_id: 'WORKING'},
        reason='Initial first-ownership AP from matched per-character maximum; independent versioned policy')
    root, _ = morale.history(ctx)
    base = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    ident = str(uuid.uuid4())
    value = {'schema': SCHEMA, 'policy': copy.deepcopy(POLICY), 'source_id': ident, 'uid': account.uid,
        'data_hash': ctx.data.manifest['hash'], 'catalog_hash': source.hash, 'initialized_at': ctx.now,
        'gate': {'stage_id': source.stage_id, 'stars': progress.stars, 'clear_count': progress.clear_count},
        'base_event_id': base.preparation_event_id, 'root_morale_id': root.id,
        'initial_members': [{'id': op.id, 'char_id': op.char_id, 'gained_at': op.gained_at} for op in owned]}
    row = m.BuildingNaturalSource(account_id=ctx.account_id, id=ident, uid=account.uid,
        data_hash=value['data_hash'], catalog_hash=source.hash, initialized_at=ctx.now,
        definition=value, definition_hash=fingerprint(value))
    ctx.emit(EVENT, source_id=ident, definition_hash=row.definition_hash, catalog_hash=source.hash)
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == EVENT, m.DomainEvent.payload['source_id'].as_string() == ident)).all()
    if len(events) != 1:
        raise _bad()
    row.event_id = events[0].id
    ctx.session.add(row)
    ctx.session.flush()
    manufacture.adopt(ctx, reason='Empty versioned manufacturing source at ordinary base entry')
    # Only a newly created ordinary baseline enters the current live consumers.
    # Existing prepared/natural sources returned above keep their old history.
    # Older data sets without these optional catalogs retain their base clock.
    if all(getattr(ctx.data, key, None) is not None for key in (
            'building_skill_effects_catalog', 'building_power_rules', 'building_hire_rules')):
        from terralocal.server.domain import building_hire

        building_hire.adopt(ctx, reason='Empty live charging and office sources at ordinary base entry: ' + ident)
    read(ctx)
    return {}


def grant_frame(data, previous, frame, command, get):
    """Replay one first-ownership grant immediately after fresh members appear at zero."""
    if type(command) is not dict or set(command) != {'natural_ap'} or get is None:
        raise _bad()
    source = validate(data, get(m.BuildingNaturalSource, previous.account_id), get)
    action = command['natural_ap']
    earlier = get(m.BuildingMoraleVersion, previous.previous_id) if previous.previous_id else None
    if (source is None or type(action) is not dict or set(action) != {'source_id', 'members'}
            or action['source_id'] != source.id or previous.origin != 'INPUTS' or previous.definition['command']
            or earlier is None or earlier.observed_at != previous.observed_at
            or not production.is_joint(previous.definition)):
        raise _bad()
    fresh = set(previous.definition['members']) - set(earlier.definition['members'])
    expected = sorted(fresh, key=int)
    if not fresh or not same_json_value(action['members'], expected):
        raise _bad()
    result = copy.deepcopy(frame)
    for ident in expected:
        worker, op = result['workers'][ident], get(m.Operator, int(ident))
        if (op is None or op.account_id != previous.account_id
                or not source.initialized_at <= op.gained_at <= previous.observed_at
                or worker['char_id'] != op.char_id or worker['slot_id'] != '' or worker['index'] != -1
                or worker['ap'] != 0):
            raise _bad()
        worker['ap'] = Fraction(data.building_staff_catalog.character(op.char_id)['maximum_ap'])
    return result


def refresh(ctx):
    source = read(ctx)
    if source is None:
        return False
    changed = False
    last, root = morale.history(ctx)
    point, frame = cursor.read(ctx, last, root)
    previous = ctx.session.get(m.BuildingMoraleVersion, last.previous_id) if last.previous_id else None
    if (last.origin == 'INPUTS' and not last.definition['command'] and previous is not None
            and last.observed_at == previous.observed_at):
        fresh = set(last.definition['members']) - set(previous.definition['members'])
        if fresh:
            command = {'natural_ap': {'source_id': source.id, 'members': sorted(fresh, key=int)}}
            after = grant_frame(ctx.data, last, frame, command, ctx.session.get)
            value = morale._definition(last.definition['bindings'], after, last.definition['members'],
                last.definition['reason'], command, data=ctx.data, production=point.production)
            morale._append(ctx, last, 'INPUTS', value)
            changed = True
            last, root = morale.history(ctx)
            point, frame = cursor.read(ctx, last, root)
    rooms = trade_state.slots(frame)
    uninitialized = rooms if not production.is_trading(point.production) else {
        slot for slot in rooms if point.production['stations'][slot] is None}
    if any(frame['rooms'][slot]['level'] != 1 for slot in uninitialized):
        raise DomainError('BUILDING_NATURAL_TRADE_LEVEL', '新贸易来源只在自然初建一级设施时建立', 501)
    if uninitialized and not production.is_trading(point.production):
        trading.adopt(ctx, {slot: {'strategy': 'O_GOLD', 'enabled': True} for slot in sorted(uninitialized)},
            reason='Unique ordinary strategy at naturally constructed level-one trade rooms')
        changed = True
    else:
        for slot in sorted(uninitialized):
            trading.initialize(ctx, slot, 'O_GOLD', enabled=True, reason='Natural level-one ordinary trading source')
            changed = True
    return changed


def preflight(data, path):
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import BUILDING_NATURAL_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_NATURAL_REVISION)
        entity = m.BuildingNaturalSource
        events = list(db.execute('SELECT * FROM domain_events WHERE event_type=?', (EVENT,))) if 'domain_events' in tables else []
        if entity.__tablename__ not in tables:
            if declared or events:
                raise ValueError('基建初始来源缺少已声明的表')
            return
        columns = {row[1] for row in db.execute('PRAGMA table_info(building_natural_sources)')}
        if not {column.name for column in entity.__table__.columns} <= columns:
            raise ValueError('基建初始来源缺少声明字段')

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.type.__class__.__name__ == 'JSON' and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            if model.__tablename__ not in tables:
                return None
            keys = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(keys) != len(args):
                raise ValueError('初始来源主键不匹配')
            raw = db.execute('SELECT * FROM "' + model.__tablename__ + '" WHERE ' +
                ' AND '.join('"' + key.name + '"=?' for key in keys), args).fetchone()
            return convert(model, raw) if raw else None

        rows = [convert(entity, row) for row in db.execute('SELECT * FROM building_natural_sources')]
        if (rows or events) and not declared:
            raise ValueError('初始来源未由数据库版本声明')
        try:
            for row in rows:
                validate(data, row, get)
            if {row.event_id for row in rows} != {row['id'] for row in events}:
                raise _bad()
        except (DomainError, TypeError, ValueError, KeyError, AttributeError, IndexError) as error:
            raise ValueError('基建初始来源与事件、账户或初始心情不匹配') from error
