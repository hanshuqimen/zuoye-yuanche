"""Account-owned clue sources and permanent per-instance claim receipts.

Prepared sources are explicitly audited. Natural daily/search generation and
friend delivery are not inferred from this preparation path.
"""
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain.building_meeting_inventory import Clue, Stock
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-meeting-prepared-claims-v1'
GRANTED = 'BuildingMeetingCluePrepared'
CLAIMED = 'BuildingMeetingClueClaimed'
EVENTS = frozenset({GRANTED, CLAIMED})


def _bad():
    return DomainError('BUILDING_MEETING_STATE_INVALID', '线索来源、账号或领取记录不匹配', 503)


def _int(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise _bad()
    return value


def _reason(value):
    if type(value) is not str or not 1 <= len(value) <= 512 or '\x00' in value:
        raise _bad()
    return value


def source(data):
    rules = getattr(data, 'building_meeting_rules', None)
    if rules is None:
        raise DomainError('BUILDING_MEETING_SOURCE_REQUIRED', '当前版本缺少已验证线索来源', 503)
    declared = getattr(data, 'meeting_source', None)
    return rules, declared.hash if declared is not None else rules.hash


def numeric_uid(value):
    if (type(value) is not str or not value.isascii() or not value.isdecimal()
            or not 1 <= int(value) <= 2**31 - 1):
        raise DomainError('BUILDING_MEETING_UID_UNREPRESENTABLE', '线索需要可表示为客户端整数的数字UID，旧账号未自动改号', 503)
    return int(value)


def _room(ctx):
    rules, identity = source(ctx.data)
    state, _, _, current = construction.history(ctx)
    room = current.get(rules.slot_id)
    if state is None or room is None or room.room_id != 'MEETING':
        raise DomainError('BUILDING_MEETING_ROOM_REQUIRED', '当前账号没有已完成的会客室', 409)
    rules.phase(room.level)
    return rules, identity, room


def _validate(data, account_id, owner_uid, grants, claims, get, event_ids, changes=(), board_event_ids=(),
              exchanges=(), exchange_claims=(), exchange_event_ids=()):
    try:
        rules, identity = source(data)
        owner_number = numeric_uid(owner_uid)
        grants = sorted(grants, key=lambda row: row.sequence)
        claims = sorted(claims, key=lambda row: row.sequence)
        if ([row.sequence for row in grants] != list(range(1, len(grants) + 1))
                or [row.sequence for row in claims] != list(range(1, len(claims) + 1))):
            raise _bad()
        entries, grant_rows, expected, last_at, last_offer = {}, {}, set(), 0, 0

        def event(row, name, at, payload):
            if type(row.event_id) is not str or str(uuid.UUID(row.event_id)) != row.event_id or row.event_id in expected:
                raise _bad()
            value = get(m.DomainEvent, row.event_id)
            if (value is None or value.account_id != account_id or value.event_type != name
                    or value.occurred_at != at or not same_json_value(value.payload, payload)):
                raise _bad()
            expected.add(row.event_id)

        for row in grants:
            item = Clue.restore(rules, identity, row.definition)
            room = get(m.BuildingRoomVersion, row.room_version_id)
            if (row.account_id != account_id or row.owner_uid != owner_uid or row.data_hash != rules.data_hash
                    or row.catalog_hash != rules.hash or row.source_identity != identity
                    or row.clue_id != item.id or row.origin != item.origin or row.source_ref != item.source_ref
                    or row.clue_id in entries or room is None or room.account_id != account_id
                    or room.uid != owner_uid or room.data_hash != rules.data_hash or room.room_id != 'MEETING'
                    or room.slot_id != rules.slot_id or room.state != 'COMPLETED'
                    or _int(room.completed_at) > _int(row.offered_at)
                    or row.offered_at < last_offer
                    or (item.origin != 'GIFT' and item.uid != owner_number)):
                raise _bad()
            rules.phase(room.level)
            offered = get(m.DomainEvent, row.event_id)
            reason = _reason(offered.payload.get('reason') if offered is not None and type(offered.payload) is dict else None)
            event(row, GRANTED, row.offered_at, {'value': 1, 'schema': SCHEMA, 'kind': 'PREPARED',
                'clue_id': item.id, 'sequence': row.sequence, 'owner_uid': owner_uid,
                'room_version_id': room.id, 'clue': item.definition(), 'reason': reason})
            entries[item.id] = item
            grant_rows[item.id] = row
            last_at = max(last_at, row.offered_at)
            last_offer = row.offered_at
        claimed = {}
        own, received, last_claim = [], [], 0
        for row in claims:
            item = entries.get(row.clue_id)
            if item is None or row.account_id != account_id or row.clue_id in claimed:
                raise _bad()
            grant = grant_rows[row.clue_id]
            pool = 'RECEIVED' if item.origin == 'GIFT' else 'OWN'
            if row.pool != pool or _int(row.claimed_at) < max(grant.offered_at, last_claim):
                raise _bad()
            Stock._available(item, row.claimed_at)
            event(row, CLAIMED, row.claimed_at, {'value': 1, 'schema': SCHEMA, 'clue_id': item.id,
                'sequence': row.sequence, 'pool': pool, 'grant_event_id': grant.event_id,
                'owner_uid': owner_uid, 'data_hash': rules.data_hash, 'catalog_hash': rules.hash,
                'source_identity': identity})
            claimed[row.clue_id] = row
            (received if pool == 'RECEIVED' else own).append(item)
            last_at = max(last_at, row.claimed_at)
            last_claim = row.claimed_at
        if expected != set(event_ids):
            raise _bad()
        result = SimpleNamespace(stock=Stock(rules, identity), grants={row.clue_id: row for row in grants},
            claims=claimed, claimed_entries={ident: entries[ident] for ident in claimed}, at=last_at)
        result.exchange = exchange.validated(data, account_id, owner_uid, result, exchanges, exchange_claims,
            changes, get, exchange_event_ids)
        result.board = board.validated(data, account_id, owner_uid, result, changes, get, board_event_ids)
        retired = result.exchange.consumed
        stock = Stock(rules, identity, own=tuple(item for item in own if item.id not in retired),
            received=tuple(item for item in received if item.id not in retired))
        for row in grants:
            if row.clue_id not in claimed:
                stock = stock.offer(entries[row.clue_id])
        result.stock = stock
        result.at = max(result.at, result.board.at, result.exchange.at)
        return result
    except (DomainError, ValueError, KeyError, TypeError, AttributeError, StopIteration) as error:
        raise _bad() from error


def history(ctx):
    grants, claims = ctx.read_rows(m.BuildingClueGrant), ctx.read_rows(m.BuildingClueClaim)
    changes = ctx.read_rows(m.BuildingClueBoardChange)
    exchanges, exchange_claims = ctx.read_rows(m.BuildingMeetingExchange), ctx.read_rows(m.BuildingMeetingExchangeClaim)
    events = ctx.session.execute(select(m.DomainEvent.id, m.DomainEvent.event_type).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_((*EVENTS, board.EVENT, *exchange.EVENTS)))).all()
    if not grants and not claims and not changes and not exchanges and not exchange_claims and not events:
        return None
    owner = ctx.session.get(m.Account, ctx.account_id)
    if owner is None:
        raise _bad()
    return _validate(ctx.data, ctx.account_id, owner.uid, grants, claims, ctx.session.get,
        [row.id for row in events if row.event_type in EVENTS], changes,
        [row.id for row in events if row.event_type == board.EVENT], exchanges, exchange_claims,
        [row.id for row in events if row.event_type in exchange.EVENTS])


def _emit(ctx, event_type, at, payload):
    ident = str(uuid.uuid4())
    ctx.session.add(m.DomainEvent(id=ident, account_id=ctx.account_id, event_type=event_type,
        payload=payload, occurred_at=at))
    ctx.session.flush()
    return ident


def prepare(ctx, clues, *, reason):
    """Internal, audited QA/local source; never a player-selectable grant route."""
    _reason(reason)
    rules, identity, room = _room(ctx)
    current = history(ctx)
    if ctx.now < max(room.completed_at, current.at if current is not None else 0):
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '线索来源已观察到更晚时间', 409)
    if type(clues) not in (tuple, list) or not clues:
        raise _bad()
    stock = current.stock if current is not None else Stock(rules, identity)
    owner = ctx.session.get(m.Account, ctx.account_id)
    owner_number = numeric_uid(owner.uid)
    operators = {(row.char_id, row.level, row.evolve_phase) for row in ctx.rows(m.Operator)}
    prior_ids = set(current.grants) if current is not None else set()
    prior_sources = {(row.origin, row.source_ref) for row in current.grants.values()} if current is not None else set()
    for item in clues:
        if (type(item) is not Clue or (item.origin != 'GIFT' and item.uid != owner_number)
                or (item.origin != 'GIFT' and any((row.char_id, row.level, row.evolve_phase) not in operators
                    for row in item.chars))):
            raise _bad()
        if item.id in prior_ids or (item.origin, item.source_ref) in prior_sources:
            raise DomainError('BUILDING_MEETING_SOURCE_CONFLICT', '线索来源已存在，不能再次发放', 409)
        try:
            stock = stock.offer(item)
        except ValueError as error:
            raise _bad() from error
    sequence = len(current.grants) if current is not None else 0
    for item in clues:
        sequence += 1
        event_id = _emit(ctx, GRANTED, ctx.now, {'value': 1, 'schema': SCHEMA, 'kind': 'PREPARED',
            'clue_id': item.id, 'sequence': sequence, 'owner_uid': owner.uid,
            'room_version_id': room.id, 'clue': item.definition(), 'reason': reason})
        ctx.session.add(m.BuildingClueGrant(account_id=ctx.account_id, clue_id=item.id, sequence=sequence,
            owner_uid=owner.uid, data_hash=rules.data_hash, catalog_hash=rules.hash, source_identity=identity,
            origin=item.origin, source_ref=item.source_ref, room_version_id=room.id, offered_at=ctx.now,
            event_id=event_id, definition=item.definition()))
    ctx.session.add(m.AuditLog(actor='local-preparation', account_id=ctx.account_id,
        action='building.meeting.prepare', detail={'reason': reason, 'clueIds': [item.id for item in clues],
            'scope': 'explicit-prepared-source-not-natural-eligibility'}, created_at=ctx.now))
    ctx.session.flush()
    if not same_json_value(history(ctx).stock.definition(), stock.definition()):
        raise _bad()
    return {'clueIds': [item.id for item in clues]}


def _claim(ctx, current, result, identifiers, pool):
    if ctx.now < current.at:
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '线索领取已观察到更晚时间', 409)
    rules, identity = source(ctx.data)
    owner = ctx.session.get(m.Account, ctx.account_id)
    sequence = len(current.claims)
    for ident in identifiers:
        sequence += 1
        grant = current.grants[ident]
        event_id = _emit(ctx, CLAIMED, ctx.now, {'value': 1, 'schema': SCHEMA, 'clue_id': ident,
            'sequence': sequence, 'pool': pool, 'grant_event_id': grant.event_id, 'owner_uid': owner.uid,
            'data_hash': rules.data_hash, 'catalog_hash': rules.hash, 'source_identity': identity})
        ctx.session.add(m.BuildingClueClaim(account_id=ctx.account_id, clue_id=ident, sequence=sequence,
            pool=pool, claimed_at=ctx.now, event_id=event_id))
    ctx.session.flush()
    if not same_json_value(history(ctx).stock.definition(), result.definition()):
        raise _bad()
    return {}


def claim_self(ctx, kind):
    rules, identity, _ = _room(ctx)
    current = history(ctx)
    stock = current.stock if current is not None else Stock(rules, identity)
    if kind not in {'daily', 'search'}:
        raise _bad()
    result = stock.claim_daily(ctx.now) if kind == 'daily' else stock.claim_search(ctx.now)
    return _claim(ctx, current, result, [getattr(stock, kind).id], 'OWN')


def claim_gifts(ctx, identifiers):
    rules, identity, _ = _room(ctx)
    current = history(ctx)
    stock = current.stock if current is not None else Stock(rules, identity)
    result = stock.claim_gifts(identifiers, ctx.now)
    selected = set(identifiers)
    return _claim(ctx, current, result, [item.id for item in stock.waiting if item.id in selected], 'RECEIVED')


def _visible(item, at):
    return item.created_at <= at and (item.expires_at is None or at < item.expires_at)


def box(ctx):
    _room(ctx)
    current = history(ctx)
    if current is None:
        return []
    return [item.wire() for item in current.stock.waiting if _visible(item, max(ctx.now, current.at))]


def snapshot(ctx):
    current = history(ctx)
    if current is None:
        return None
    _, _, room = _room(ctx)
    at, stock = max(ctx.now, current.at), current.stock
    values = board.visible(current.board.values, current.board.entries, at)
    occupied = set(values.values())
    result = {room.slot_id: {'board': values,
        'ownStock': [item.wire(in_use=item.id in occupied) for item in stock.own],
        'receiveStock': [item.wire(in_use=item.id in occupied) for item in stock.received if _visible(item, at)],
        'dailyReward': stock.daily.wire() if stock.daily is not None and _visible(stock.daily, at) else None}}
    if current.exchange.records:
        latest = current.exchange.records[-1]
        paid = latest.id in current.exchange.rewards
        result[room.slot_id]['infoShare'] = {'ts': 0 if paid else latest.ends_at,
            'reward': int(not paid and at >= latest.ends_at)}
    return result


def preflight(data, path):
    if not path.is_file():
        return
    from terralocal.server.persistence.migrations import (
        BUILDING_MEETING_BOARD_REVISION,
        BUILDING_MEETING_EXCHANGE_REVISION,
        BUILDING_MEETING_REVISION,
        revision_at_least,
    )

    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        stamp = db.execute('SELECT version_num FROM alembic_version').fetchone() if 'alembic_version' in tables else None
        declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MEETING_REVISION)
        entities = (m.BuildingClueGrant, m.BuildingClueClaim)
        if declared and any(entity.__tablename__ not in tables for entity in entities):
            raise ValueError('线索来源数据库版本缺少声明的表')
        board_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MEETING_BOARD_REVISION)
        if board_declared and m.BuildingClueBoardChange.__tablename__ not in tables:
            raise ValueError('线索板数据库版本缺少声明的表')
        exchange_declared = stamp is not None and revision_at_least(stamp[0], BUILDING_MEETING_EXCHANGE_REVISION)
        if exchange_declared and any(entity.__tablename__ not in tables for entity in (
                m.BuildingMeetingExchange, m.BuildingMeetingExchangeClaim)):
            raise ValueError('信息交流数据库版本缺少声明的表')

        def rows(entity):
            if entity.__tablename__ not in tables:
                return []
            json_fields = {column.name for column in entity.__table__.columns if isinstance(column.type, m.JSON)}
            result = []
            columns = 'id,uid' if entity is m.Account else '*'
            where, parameters = (' WHERE event_type IN (?,?,?,?,?)',
                (GRANTED, CLAIMED, board.EVENT, exchange.STARTED, exchange.REWARDED)) if entity is m.DomainEvent else ('', ())
            for row in db.execute('SELECT ' + columns + ' FROM ' + entity.__tablename__ + where, parameters):
                value = dict(row)
                for key in json_fields:
                    value[key] = json.loads(value[key])
                result.append(SimpleNamespace(**value))
            return result

        try:
            grants, claims = rows(m.BuildingClueGrant), rows(m.BuildingClueClaim)
            changes = rows(m.BuildingClueBoardChange)
            exchanges, exchange_claims = rows(m.BuildingMeetingExchange), rows(m.BuildingMeetingExchangeClaim)
            all_events = rows(m.DomainEvent)
            events = [row for row in all_events if row.event_type in EVENTS]
            board_events = [row for row in all_events if row.event_type == board.EVENT]
            exchange_events = [row for row in all_events if row.event_type in exchange.EVENTS]
            if not grants and not claims and not changes and not exchanges and not exchange_claims and not all_events:
                return
            if not declared:
                raise _bad()
            if (changes or board_events) and not board_declared:
                raise _bad()
            if (exchanges or exchange_claims or exchange_events) and not exchange_declared:
                raise _bad()
            accounts = {row.id: row for row in rows(m.Account)}
            lookups = {m.DomainEvent: {row.id: row for row in all_events},
                m.BuildingRoomVersion: {row.id: row for row in rows(m.BuildingRoomVersion)}}
            for account in {row.account_id for row in grants + claims + changes + exchanges + exchange_claims + all_events}:
                owner = accounts.get(account)
                if owner is None:
                    raise _bad()
                _validate(data, account, owner.uid, [row for row in grants if row.account_id == account],
                    [row for row in claims if row.account_id == account], lambda entity, key: lookups[entity].get(key),
                    [row.id for row in events if row.account_id == account],
                    [row for row in changes if row.account_id == account],
                    [row.id for row in board_events if row.account_id == account],
                    [row for row in exchanges if row.account_id == account],
                    [row for row in exchange_claims if row.account_id == account],
                    [row.id for row in exchange_events if row.account_id == account])
        except (DomainError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as error:
            raise ValueError('线索来源或领取记录不匹配；启动未修改保存') from error
