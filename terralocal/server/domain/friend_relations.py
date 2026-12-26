"""Natural local friendship commands with atomic two-account state changes."""

import copy
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import exists, or_, select

from terralocal.server.domain import friend_facts as facts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.friends import rules
from terralocal.server.persistence import models as m


def _uid(ctx):
    return ctx.session.get(m.Account, ctx.account_id).uid


def _body(row):
    return {'synthetic': row.synthetic, 'profile': copy.deepcopy(row.profile)} if row is not None else None


def _accounts(ctx):
    return {row.uid: row for row in ctx.session.scalars(select(m.Account))}


def _validate(ctx):
    ctx.session.flush()
    accounts = _accounts(ctx)
    by_id = {row.id: row.uid for row in accounts.values()}
    friends = {}
    for row in ctx.session.scalars(select(m.Friend)):
        if row.account_id not in by_id:
            raise facts.bad()
        friends.setdefault(by_id[row.account_id], {})[row.friend_uid] = facts.relation(_body(row))
    return facts.validate(ctx.data, list(ctx.session.scalars(select(m.FriendSocialChange))),
        list(ctx.session.scalars(select(m.LocalFriendRequest))), friends, accounts, ctx.session.get,
        list(ctx.session.scalars(select(m.DomainEvent.id).where(m.DomainEvent.event_type.in_(facts.EVENTS)))))


def validate(ctx):
    try:
        return _validate(ctx)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise facts.bad() from error


def _append(owner, actor_uid, kind, definition):
    owner_uid = _uid(owner)
    previous = owner.session.scalar(select(m.FriendSocialChange).where(m.FriendSocialChange.uid == owner_uid)
        .order_by(m.FriendSocialChange.sequence.desc()).limit(1))
    if previous is not None and owner.now < previous.occurred_at:
        raise DomainError('FRIEND_CLOCK_REVERSED', '当前时间早于已保存好友操作，请恢复服务器时间', 409)
    selected = facts.configured(owner.data)
    row = m.FriendSocialChange(id=str(uuid.uuid4()), account_id=owner.account_id, uid=owner_uid,
        actor_uid=actor_uid, sequence=previous.sequence + 1 if previous else 1,
        occurred_at=owner.now, kind=kind, data_hash=selected.data_hash, rules_hash=selected.hash,
        definition=copy.deepcopy(definition), event_id=str(uuid.uuid4()))
    owner.session.add(row)
    owner.session.add(m.DomainEvent(id=row.event_id, account_id=owner.account_id, event_type=facts.CHANGE,
        occurred_at=owner.now, payload=facts.change_payload(row)))
    owner.session.flush()
    return row


def _initial(ctx):
    if ctx.session.scalar(select(m.FriendSocialChange.id).where(m.FriendSocialChange.uid == _uid(ctx)).limit(1)) is None:
        _append(ctx, _uid(ctx), 'BASELINE', {'friends': {row.friend_uid: facts.relation(_body(row)) for row in ctx.rows(m.Friend)}})


def _target(ctx, target_uid, *, existing=True):
    facts.uid(target_uid)
    if target_uid == _uid(ctx):
        raise DomainError('FRIEND_SELF', '不能对自己执行好友操作', 409)
    account = ctx.session.scalar(select(m.Account).where(m.Account.uid == target_uid))
    if account is None:
        if existing:
            raise DomainError('FRIEND_TARGET_UNKNOWN', '此本地玩家不存在', 404)
        return None
    other = Context(ctx.session, ctx.data, account.id)
    other.now = ctx.now
    return other


def _time(ctx, *owners):
    identifiers = [_uid(owner) for owner in owners]
    timestamps = [owner.profile.registered_at for owner in owners]
    timestamps.extend(row.occurred_at for row in ctx.session.scalars(select(m.FriendSocialChange).where(m.FriendSocialChange.uid.in_(identifiers))))
    for row in ctx.session.scalars(select(m.LocalFriendRequest).where(or_(
            m.LocalFriendRequest.sender_uid.in_(identifiers), m.LocalFriendRequest.recipient_uid.in_(identifiers)))):
        timestamps.extend([row.requested_at, row.resolved_at or 0])
    if timestamps and ctx.now < max(timestamps):
        raise DomainError('FRIEND_CLOCK_REVERSED', '当前时间早于已保存好友来源，请恢复服务器时间', 409)


def capacity(ctx):
    selected = facts.configured(ctx.data)
    captured = None
    from terralocal.server.domain import building_construction as construction

    if ctx.session.scalar(select(m.BuildingRoomVersion.id).where(
            m.BuildingRoomVersion.account_id == ctx.account_id, m.BuildingRoomVersion.room_id == 'MEETING').limit(1)):
        _, _, _, current = construction.history(ctx)
        rooms = [row for row in current.values() if row.room_id == 'MEETING']
        if len(rooms) > 1:
            raise facts.bad()
        if rooms:
            captured = {key: getattr(rooms[0], key) for key in facts.ROOM_FIELDS}
    source = {'limit': selected.base_limit, 'room': captured}
    if captured is not None:
        phases = ctx.data.table('building_data')['meetingData']['phases']
        source['limit'] += facts.integer(phases[captured['level'] - 1]['friendSlotInc'])
    facts.capacity_source(ctx.data, _uid(ctx), ctx.now, source, _accounts(ctx), ctx.session.get)
    return source


def limit(ctx):
    """Preserve older optional-data compatibility; complete sources use room facts."""
    selected = rules(ctx.data)
    if selected is None:
        return ctx.data.constants.get('baseMaxFriendNum', 0)
    return capacity(ctx)['limit']


def _available_capacity(ctx):
    result = capacity(ctx)
    if len(ctx.rows(m.Friend)) >= result['limit']:
        raise DomainError('FRIEND_CAPACITY_FULL', '自己或对方的好友数量已达当前上限', 409)
    return result


def _pending(ctx, sender_uid, recipient_uid):
    return ctx.session.scalar(select(m.LocalFriendRequest).where(
        m.LocalFriendRequest.sender_uid == sender_uid, m.LocalFriendRequest.recipient_uid == recipient_uid,
        m.LocalFriendRequest.state == 'PENDING'))


def can_request(ctx, friend_id):
    if rules(ctx.data) is None:
        return False
    other = _target(ctx, friend_id)
    actor = _uid(ctx)
    if ctx.session.get(m.Friend, (ctx.account_id, friend_id)) is not None or _pending(ctx, actor, friend_id) is not None:
        return False
    latest = ctx.session.scalar(select(m.LocalFriendRequest).where(m.LocalFriendRequest.sender_uid == actor,
        m.LocalFriendRequest.recipient_uid == friend_id).order_by(m.LocalFriendRequest.requested_at.desc()).limit(1))
    if latest is not None and ctx.now - latest.requested_at < facts.configured(ctx.data).cooldown:
        return False
    return all(len(owner.rows(m.Friend)) < capacity(owner)['limit'] for owner in (ctx, other))


def send(ctx, friend_id, origin):
    facts.configured(ctx.data)
    validate(ctx)
    other = _target(ctx, friend_id)
    actor = _uid(ctx)
    _time(ctx, ctx, other)
    if ctx.session.get(m.Friend, (ctx.account_id, friend_id)) is not None:
        raise DomainError('ALREADY_FRIEND', '该玩家已经是好友', 409)
    if _pending(ctx, actor, friend_id) is not None:
        raise DomainError('FRIEND_REQUEST_PENDING', '已向该玩家发送好友申请', 409)
    latest = ctx.session.scalar(select(m.LocalFriendRequest).where(
        m.LocalFriendRequest.sender_uid == actor, m.LocalFriendRequest.recipient_uid == friend_id)
        .order_by(m.LocalFriendRequest.requested_at.desc()).limit(1))
    if latest is not None and ctx.now - latest.requested_at < facts.configured(ctx.data).cooldown:
        raise DomainError('FRIEND_REQUEST_COOLDOWN', '尚未到可再次向该玩家申请的时间', 409)
    _available_capacity(ctx)
    _available_capacity(other)
    _initial(ctx)
    _initial(other)
    selected = facts.configured(ctx.data)
    row = m.LocalFriendRequest(id=str(uuid.uuid4()), sender_id=ctx.account_id, recipient_id=other.account_id,
        sender_uid=actor, recipient_uid=friend_id, requested_at=ctx.now,
        data_hash=selected.data_hash, rules_hash=selected.hash, definition={'origin': copy.deepcopy(origin)},
        event_id=str(uuid.uuid4()), state='PENDING')
    ctx.session.add(row)
    ctx.session.add(m.DomainEvent(id=row.event_id, account_id=ctx.account_id, event_type=facts.SENT,
        occurred_at=ctx.now, payload=facts.request_payload(row)))
    other.profile.revision += 1
    validate(ctx)
    return {'result': 0}


def _patch(owner, actor_uid, kind, operation_id, participants, patches, *, request_id=None, capacity_value=None):
    return _append(owner, actor_uid, kind, {'operation_id': operation_id, 'participants': participants,
        'patches': copy.deepcopy(patches), 'request_id': request_id, 'capacity': copy.deepcopy(capacity_value)})


def process(ctx, friend_id, action):
    facts.configured(ctx.data)
    validate(ctx)
    other = _target(ctx, friend_id)
    actor = _uid(ctx)
    _time(ctx, ctx, other)
    row = _pending(ctx, friend_id, actor)
    if row is None:
        raise DomainError('FRIEND_REQUEST_UNKNOWN', '没有来自该玩家的待处理申请', 404)
    if type(action) is not int or action not in {0, 1}:
        raise DomainError('FRIEND_ACTION_UNSUPPORTED', '此好友申请处理方式尚未实现', 501)
    event_id, operation_id = str(uuid.uuid4()), str(uuid.uuid4())
    changes, resolved = [], [row]
    if action == 1:
        capacities = {actor: _available_capacity(ctx), friend_id: _available_capacity(other)}
        if (ctx.session.get(m.Friend, (ctx.account_id, friend_id)) is not None
                or ctx.session.get(m.Friend, (other.account_id, actor)) is not None):
            raise DomainError('ALREADY_FRIEND', '存在既有好友关系，不能重复同意申请', 409)
        participants = [row.sender_uid, row.recipient_uid]
        for owner, peer in [(ctx, friend_id), (other, actor)]:
            body = {'synthetic': False, 'profile': {'aliasName': '', 'isStarFriend': False}}
            change = _patch(owner, actor, 'ACCEPT', operation_id, participants,
                [{'uid': peer, 'before': None, 'after': body}], request_id=row.id,
                capacity_value=capacities[_uid(owner)])
            changes.append(change.id)
            owner.session.add(m.Friend(account_id=owner.account_id, friend_uid=peer,
                synthetic=False, profile=copy.deepcopy(body['profile'])))
        reverse = _pending(ctx, actor, friend_id)
        if reverse is not None:
            reverse.state = 'SUPERSEDED'
            resolved.append(reverse)
        row.state = 'ACCEPTED'
    else:
        row.state = 'REFUSED'
    for request in resolved:
        request.resolved_at, request.resolver_uid, request.resolution_event_id = ctx.now, actor, event_id
    ctx.session.add(m.DomainEvent(id=event_id, account_id=ctx.account_id, event_type=facts.PROCESSED,
        occurred_at=ctx.now, payload={'value': 1, 'schema': facts.SCHEMA, 'policy': facts.POLICY,
            'request_id': row.id, 'request_ids': [value.id for value in resolved], 'decision': row.state,
            'actor_uid': actor, 'at': ctx.now, 'change_ids': changes}))
    other.profile.revision += 1
    validate(ctx)
    return {'result': 0}


def remove(ctx, friend_id):
    facts.configured(ctx.data)
    validate(ctx)
    relation = ctx.session.get(m.Friend, (ctx.account_id, friend_id))
    if relation is None:
        raise DomainError('FRIEND_UNKNOWN', '此玩家不在好友列表', 404)
    other = _target(ctx, friend_id, existing=False)
    owners = [ctx] + ([other] if other is not None else [])
    actor, operation_id = _uid(ctx), str(uuid.uuid4())
    _time(ctx, *owners)
    participants = [_uid(owner) for owner in owners]
    for owner in owners:
        _initial(owner)
        peer = friend_id if owner.account_id == ctx.account_id else actor
        row = owner.session.get(m.Friend, (owner.account_id, peer))
        _patch(owner, actor, 'DELETE', operation_id, participants,
            [{'uid': peer, 'before': _body(row), 'after': None}])
        if row is not None:
            owner.session.delete(row)
    if other is not None:
        other.profile.revision += 1
    validate(ctx)
    return {}


def alias(ctx, friend_id, value):
    facts.configured(ctx.data)
    validate(ctx)
    _time(ctx, ctx)
    row = ctx.session.get(m.Friend, (ctx.account_id, friend_id))
    if row is None:
        raise DomainError('FRIEND_UNKNOWN', '此玩家不在好友列表', 404)
    if type(value) is not str or len(value) > 64 or '\x00' in value:
        raise DomainError('INVALID_FRIEND_ALIAS', '好友备注长度或内容无效')
    _initial(ctx)
    before = _body(row)
    row.profile = {**row.profile, 'aliasName': value}
    _patch(ctx, _uid(ctx), 'ALIAS', str(uuid.uuid4()), [_uid(ctx)],
        [{'uid': friend_id, 'before': before, 'after': _body(row)}])
    validate(ctx)
    return {}


def stars(ctx, id_list):
    selected = facts.configured(ctx.data)
    validate(ctx)
    _time(ctx, ctx)
    if len(id_list) > selected.star_limit or len(set(id_list)) != len(id_list):
        raise DomainError('FRIEND_STAR_LIMIT', '星标列表重复或超过当前游戏表上限', 409)
    rows = {row.friend_uid: row for row in ctx.rows(m.Friend)}
    if not set(id_list) <= set(rows):
        raise DomainError('FRIEND_UNKNOWN', '星标列表含有非好友', 404)
    _initial(ctx)
    patches = []
    for peer_uid, row in sorted(rows.items()):
        before = _body(row)
        row.profile = {**row.profile, 'isStarFriend': peer_uid in id_list}
        patches.append({'uid': peer_uid, 'before': before, 'after': _body(row)})
    _patch(ctx, _uid(ctx), 'STARS', str(uuid.uuid4()), [_uid(ctx)], patches)
    validate(ctx)
    return {'result': 0, 'newIdList': list(id_list)}


def _pending_records(ctx, *, outgoing=False):
    owner_uid = _uid(ctx)
    field = 'sender_uid' if outgoing else 'recipient_uid'
    orphan = ctx.session.scalar(select(m.DomainEvent.id).where(m.DomainEvent.event_type == facts.SENT,
        m.DomainEvent.payload['request'][field].as_string() == owner_uid,
        ~exists(select(1).where(m.LocalFriendRequest.event_id == m.DomainEvent.id))).limit(1))
    if orphan is not None:
        raise facts.bad()
    condition = m.LocalFriendRequest.sender_uid == owner_uid if outgoing else m.LocalFriendRequest.recipient_uid == owner_uid
    rows = list(ctx.session.scalars(select(m.LocalFriendRequest).where(condition, m.LocalFriendRequest.state == 'PENDING')
        .order_by(m.LocalFriendRequest.requested_at, m.LocalFriendRequest.id)))
    if not rows:
        return []
    accounts = _accounts(ctx)
    for row in rows:
        facts.validate_request(ctx.data, row, accounts, ctx.session.get)
    return [row for row in rows if row.sender_id is not None and row.recipient_id is not None]


def pending(ctx, *, outgoing=False):
    try:
        return _pending_records(ctx, outgoing=outgoing)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise facts.bad() from error


def has_request(ctx):
    return bool(pending(ctx))


def star_flag(ctx):
    # The independent wire reference acknowledges the hint with an empty
    # replacement list. A nonempty selection alone is not that acknowledgement.
    for row in ctx.session.scalars(select(m.FriendSocialChange).where(
            m.FriendSocialChange.uid == _uid(ctx), m.FriendSocialChange.kind == 'STARS')):
        try:
            event = ctx.session.get(m.DomainEvent, row.event_id)
            if (event is None or event.account_id != ctx.account_id or event.event_type != facts.CHANGE
                    or event.occurred_at != row.occurred_at
                    or not facts.same_json_value(event.payload, facts.change_payload(row))
                    or type(row.definition['patches']) is not list):
                raise facts.bad()
            flags = [facts.relation(patch['after'])['profile'].get('isStarFriend', False)
                for patch in row.definition['patches']]
            if not any(flags):
                return 1
        except (ValueError, TypeError, AttributeError, KeyError, IndexError) as error:
            raise facts.bad() from error
    return 0


def preflight(data, path):
    rules(data)
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import FRIEND_LIFECYCLE_REVISION, revision_at_least

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], FRIEND_LIFECYCLE_REVISION)
        entities = (m.FriendSocialChange, m.LocalFriendRequest)
        if declared and any(entity.__tablename__ not in tables for entity in entities):
            raise ValueError('好友生命周期版本缺少声明的保存表')

        def convert(entity, raw):
            value = dict(raw)
            for column in entity.__table__.columns:
                if column.name in value and isinstance(column.type, m.JSON) and value[column.name] is not None:
                    value[column.name] = json.loads(value[column.name])
            if entity is m.Friend:
                if value['synthetic'] not in (0, 1):
                    raise facts.bad()
                value['synthetic'] = bool(value['synthetic'])
            return SimpleNamespace(**value)

        def rows(entity):
            if entity.__tablename__ not in tables:
                return []
            where = ' WHERE event_type IN (?,?,?)' if entity is m.DomainEvent else ''
            params = tuple(facts.EVENTS) if entity is m.DomainEvent else ()
            columns = 'id,uid' if entity is m.Account else '*'
            return [convert(entity, row) for row in db.execute('SELECT ' + columns + ' FROM ' + entity.__tablename__ + where, params)]

        try:
            changes, requests, events = rows(m.FriendSocialChange), rows(m.LocalFriendRequest), rows(m.DomainEvent)
            if not changes and not requests and not events:
                return
            if not declared:
                raise facts.bad()
            accounts = {row.uid: row for row in rows(m.Account)}
            by_id = {row.id: row.uid for row in accounts.values()}
            friends = {}
            for row in rows(m.Friend):
                friends.setdefault(by_id[row.account_id], {})[row.friend_uid] = facts.relation(_body(row))
            maps = {m.FriendSocialChange: {row.id: row for row in changes},
                m.LocalFriendRequest: {row.id: row for row in requests}, m.DomainEvent: {row.id: row for row in events}}

            def get(entity, ident):
                if entity in maps:
                    return maps[entity].get(ident)
                raw = db.execute('SELECT * FROM ' + entity.__tablename__ + ' WHERE id=?', (ident,)).fetchone()
                return convert(entity, raw) if raw is not None else None

            facts.validate(data, changes, requests, friends, accounts, get, maps[m.DomainEvent])
        except (DomainError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as error:
            raise ValueError('好友关系或申请来源不一致；启动未修改保存') from error
