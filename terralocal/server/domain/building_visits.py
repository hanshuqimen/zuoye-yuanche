"""Durable, account-bound visits with independent captured participation sources."""
import copy
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import or_, select

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain import building_visit_rules as core
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

EVENT = 'BuildingVisited'
BASE_FIELDS = ('id', 'uid', 'data_hash', 'slot_id', 'room_id', 'level', 'completed_at')
RECENT_SECONDS = 86400  # Published name-card lifetime; native list consumption is still pending.


def payload(definition):
    return {'value': 1, 'schema': core.SCHEMA, 'visit': copy.deepcopy(definition)}


def public(ctx):
    owner = ctx.session.get(m.Account, ctx.account_id)
    value = {'uid': owner.uid, 'nickName': ctx.profile.nickname, 'nickNumber': '0001', 'level': ctx.profile.level,
        'avatar': copy.deepcopy(ctx.profile.avatar), 'secretary': ctx.profile.secretary,
        'secretarySkinId': ctx.profile.secretary_skin, 'secretarySkinSp': False}
    return copy.deepcopy(core.profile(value))


def _columns(row):
    value = row.definition
    if (type(value) is not dict or any(getattr(row, key) != value.get(key) for key in (
            'id', 'sequence', 'visited_at', 'amount', 'rewarded_exchange_id'))
            or row.visitor_uid != value['source']['visitor']['uid'] or row.host_uid != value['source']['host']['uid']):
        raise core.bad()
    core.identifier(row.id)
    core.integer(row.sequence, 1)
    core.integer(row.visited_at)
    core.integer(row.amount)
    return value


def _validate(data, rows, accounts, get, event_ids):
    if not rows:
        if event_ids:
            raise core.bad()
        return []
    rules, identity = meeting.source(data)
    definitions = [_columns(row) for row in rows]
    core.replay(rules, identity, definitions)
    expected = set()
    for row in rows:
        value = row.definition
        guest, host = accounts.get(row.visitor_uid), accounts.get(row.host_uid)
        if row.account_id != (guest.id if guest else None) or row.host_account_id != (host.id if host else None):
            raise core.bad()
        event = get(m.DomainEvent, row.event_id)
        core.identifier(row.event_id)
        if guest is not None:
            if (event is None or event.account_id != guest.id or event.event_type != EVENT
                    or event.occurred_at != row.visited_at or not same_json_value(event.payload, payload(value))
                    or row.event_id in expected):
                raise core.bad()
            expected.add(row.event_id)
        elif event is not None:
            raise core.bad()
        if host is not None:
            base = value['source']['base']
            room = get(m.BuildingRoomVersion, base['id'])
            if (room is None or room.account_id != host.id or room.state != 'COMPLETED'
                    or not same_json_value({key: getattr(room, key) for key in BASE_FIELDS}, base)
                    or room.slot_id != data.construction_catalog.control_slot_id):
                raise core.bad()
            data.construction_catalog.room(room.slot_id, 'CONTROL', room.level)
            shared = value['source']['exchange']
            if shared is not None:
                source = get(m.BuildingMeetingExchange, shared['id'])
                binding = SimpleNamespace(stock=SimpleNamespace(rules=rules, source_identity=identity))
                if source is None or source.account_id != host.id or not same_json_value(exchange.start_payload(binding, source), shared):
                    raise core.bad()
                origin = get(m.DomainEvent, source.event_id)
                if (origin is None or origin.account_id != host.id or origin.event_type != exchange.STARTED
                        or origin.occurred_at != source.started_at or not same_json_value(origin.payload, shared)):
                    raise core.bad()
    if expected != set(event_ids):
        raise core.bad()
    return definitions


def history(ctx, *, incoming=False):
    owner = ctx.session.get(m.Account, ctx.account_id)
    condition = m.BuildingVisit.visitor_uid == owner.uid
    if incoming:
        condition = or_(condition, m.BuildingVisit.host_uid == owner.uid)
    visitors = set(ctx.session.scalars(select(m.BuildingVisit.visitor_uid).where(condition)))
    if not visitors:
        orphan = ctx.session.scalar(select(m.DomainEvent.id).where(m.DomainEvent.event_type == EVENT,
            ~select(m.BuildingVisit.id).where(m.BuildingVisit.event_id == m.DomainEvent.id).exists()).limit(1))
        if orphan is not None:
            raise core.bad()
        return []
    rows = ctx.session.scalars(select(m.BuildingVisit).where(m.BuildingVisit.visitor_uid.in_(visitors))).all()
    accounts = {row.uid: row for row in ctx.session.scalars(select(m.Account))}
    live = [accounts[uid].id for uid in visitors if uid in accounts]
    events = list(ctx.session.scalars(select(m.DomainEvent.id).where(
        m.DomainEvent.account_id.in_(live), m.DomainEvent.event_type == EVENT)))
    try:
        return _validate(ctx.data, rows, accounts, ctx.session.get, events)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise core.bad() from error


def incoming(ctx, *, exchange_id=None, recent=False):
    uid = ctx.session.get(m.Account, ctx.account_id).uid
    values = [row for row in history(ctx, incoming=True) if row['source']['host']['uid'] == uid]
    if exchange_id is not None:
        values = [row for row in values if row['source']['exchange'] is not None
            and row['source']['exchange']['id'] == exchange_id
            and row['source']['exchange']['started_at'] <= row['visited_at'] < row['source']['exchange']['ends_at']]
    at = max([ctx.now, *(row['visited_at'] for row in values)])
    if recent:
        values = [row for row in values if at - RECENT_SECONDS < row['visited_at'] <= at]
    latest = {}
    for row in sorted(values, key=lambda row: (row['visited_at'], row['id'])):
        latest[row['source']['visitor']['uid']] = row
    return sorted(latest.values(), key=lambda row: (-row['visited_at'], row['source']['visitor']['uid']))


def cards(ctx, *, exchange_id=None, recent=False, detailed=False):
    result = []
    for row in incoming(ctx, exchange_id=exchange_id, recent=recent):
        person = copy.deepcopy(row['source']['visitor'])
        if detailed:
            relation = ctx.session.get(m.Friend, (ctx.account_id, person['uid']))
            alias = relation.profile.get('aliasName', '') if relation is not None and type(relation.profile) is dict else ''
            person['alias'] = core.text(alias, 64, empty=True)
        else:
            person = {key: person[key] for key in ('uid', 'nickName', 'nickNumber', 'secretary', 'secretarySkinId', 'level')}
        result.append({**person, 'ts': row['visited_at']})
    return result


def visited_users(ctx):
    uid = ctx.session.get(m.Account, ctx.account_id).uid
    values = [row for row in history(ctx) if row['source']['visitor']['uid'] == uid]
    at = max([ctx.now, *(row['visited_at'] for row in values)])
    return sorted({row['source']['host']['uid'] for row in values
        if row['rewarded_exchange_id'] is not None and core.day(row['visited_at']) == core.day(at)})


def _snapshot(ctx):
    from terralocal.server.domain.activity_cosmetics import namecard_snapshot
    from terralocal.server.protocol.building_state import snapshot

    base = snapshot(ctx)
    if not base or not base.get('roomSlots'):
        raise DomainError('BUILDING_VISIT_BASE_REQUIRED', '对方没有可访问的真实基建保存', 409)
    chars = copy.deepcopy(base.get('chars', {}))
    occupied = {str(ident) for room in base['roomSlots'].values() for ident in room['charInstIds'] if ident >= 0}
    if not occupied <= set(chars):
        raise DomainError('BUILDING_VISIT_CHAR_SOURCE_REQUIRED', '对方已进驻干员缺少可验证的基建来源', 503)
    owner = public(ctx)
    selected = namecard_snapshot(ctx).get('nameCardStyle', {}).get('skin')
    # Missing optional namecard/music sources remain neutral, never a forged owned cosmetic.
    owner.update(nameCardSkinId=selected['selected'] if selected else None,
        nameCardSkinTmpl=selected.get('tmpl', {}).get(selected['selected'], 0) if selected else 0)
    rooms = {kind: copy.deepcopy(value) for kind, value in base['rooms'].items() if kind in {'MEETING', 'DORMITORY'}}
    for node in rooms.get('MEETING', {}).values():
        for private in ('visitedUser', 'ownStock', 'receiveStock', 'dailyReward', 'received', 'socialReward'):
            node.pop(private, None)
    return {'owner': owner, 'chars': chars, 'roomSlots': copy.deepcopy(base['roomSlots']), 'rooms': rooms,
        'music': {'selected': ''}}


def visit(ctx, host_uid):
    rules, identity = meeting.source(ctx.data)
    visitor = public(ctx)
    core.text(host_uid, 32)
    if host_uid == visitor['uid']:
        raise DomainError('BUILDING_VISIT_SELF', '不能把自己的基建计作好友来访', 409)
    relation = ctx.session.get(m.Friend, (ctx.account_id, host_uid))
    if relation is None:
        raise DomainError('BUILDING_VISIT_NOT_FRIEND', '此账号没有该好友关系', 403)
    if relation.synthetic:
        raise DomainError('BUILDING_VISIT_VIRTUAL_SOURCE_REQUIRED', '虚拟好友尚未配置真实基建来源', 501)
    account = ctx.session.scalar(select(m.Account).where(m.Account.uid == host_uid))
    if account is None:
        raise DomainError('BUILDING_VISIT_HOST_MISSING', '好友的本地账号不存在', 404)
    host = Context(ctx.session, ctx.data, account.id)
    if ctx.data.construction_catalog is None:
        raise DomainError('BUILDING_VISIT_BASE_SOURCE_REQUIRED', '当前版本缺少可验证的基建来源', 503)
    construction_state, _, _, rooms = construction.history(host)
    control = rooms.get(ctx.data.construction_catalog.control_slot_id)
    if construction_state is None or control is None or control.room_id != 'CONTROL':
        raise DomainError('BUILDING_VISIT_BASE_REQUIRED', '好友尚未建立可访问的基建', 409)
    shared = meeting.history(host)
    previous = history(ctx)
    inbound = incoming(host)
    observed = max(construction_state.last_observed_at, shared.at if shared else 0,
        max((row['visited_at'] for row in inbound), default=0))
    if ctx.now < observed:
        raise DomainError('BUILDING_VISIT_CLOCK_REWOUND', '好友基建已观察到更晚时间', 409)
    candidate = {'schema': core.SCHEMA, 'policy': copy.deepcopy(core.POLICY), 'data_hash': rules.data_hash,
        'catalog_hash': rules.hash, 'source_identity': identity, 'visitor': visitor, 'host': public(host),
        'base': {key: getattr(control, key) for key in BASE_FIELDS}, 'friend': True,
        'exchange': exchange.start_payload(shared, shared.exchange.records[-1]) if shared and shared.exchange.records else None}
    definition = core.append(rules, identity, previous, candidate, ctx.now)
    snapshot = _snapshot(host)  # Validate the complete public base before any payment or durable visit.
    event_id = str(uuid.uuid4())
    row = m.BuildingVisit(id=definition['id'], account_id=ctx.account_id, host_account_id=host.account_id,
        visitor_uid=visitor['uid'], host_uid=host_uid, sequence=definition['sequence'], visited_at=ctx.now,
        amount=definition['amount'], rewarded_exchange_id=definition['rewarded_exchange_id'],
        event_id=event_id, definition=definition)
    rewards = ctx.rewards([{'id': rules.credit_item_id, 'count': row.amount}]) if row.amount else []
    ctx.session.add_all([row, m.DomainEvent(id=event_id, account_id=ctx.account_id,
        event_type=EVENT, payload=payload(definition), occurred_at=ctx.now)])
    host.profile.revision += 1
    ctx.session.flush()
    history(ctx)
    from terralocal.server.domain.guide_missions import record as guide_record
    from terralocal.server.domain.periodic_missions import record as periodic_record

    event = ctx.session.get(m.DomainEvent, event_id)
    periodic_record(ctx, event)
    guide_record(ctx, event)
    return {'snapshot': snapshot, 'visitorList': cards(host, recent=True), 'rewards': rewards, 'notice': 0}


def require_event(data, event, get):
    try:
        value = event.payload.get('visit') if type(event.payload) is dict else None
        row = get(m.BuildingVisit, value.get('id')) if type(value) is dict else None
        rules, identity = meeting.source(data)
        if (event.event_type != EVENT or row is None or row.event_id != event.id or row.account_id != event.account_id
                or row.visited_at != event.occurred_at or not same_json_value(event.payload, payload(_columns(row)))):
            raise core.bad()
        core.source(rules, identity, value['source'], row.visited_at)
        return {'kind': EVENT, 'quantity': 1, 'source_id': row.id}
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise core.bad() from error


def preflight(data, path):
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import BUILDING_VISIT_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_VISIT_REVISION)
        if declared and 'building_visits' not in tables:
            raise ValueError('访问版本已声明但缺少访问记录表')

        def convert(entity, raw):
            value = dict(raw)
            for column in entity.__table__.columns:
                if column.name in value and isinstance(column.type, m.JSON) and value[column.name] is not None:
                    value[column.name] = json.loads(value[column.name])
            return SimpleNamespace(**value)

        def get(entity, ident):
            columns = list(entity.__table__.primary_key.columns)
            if len(columns) != 1:
                raise core.bad()
            raw = db.execute('SELECT * FROM ' + entity.__tablename__ + ' WHERE ' + columns[0].name + '=?', (ident,)).fetchone()
            return convert(entity, raw) if raw is not None else None

        try:
            rows = [convert(m.BuildingVisit, row) for row in db.execute('SELECT * FROM building_visits')] if 'building_visits' in tables else []
            events = [row[0] for row in db.execute('SELECT id FROM domain_events WHERE event_type=?', (EVENT,))] if 'domain_events' in tables else []
            if not rows and not events:
                return
            if not declared:
                raise core.bad()
            accounts = {row['uid']: SimpleNamespace(**dict(row)) for row in db.execute('SELECT id,uid FROM accounts')}
            _validate(data, rows, accounts, get, events)
        except (DomainError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as error:
            raise ValueError('访问、参与来源或奖励记录不匹配；启动未修改保存') from error
