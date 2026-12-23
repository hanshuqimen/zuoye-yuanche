"""Validated manual clue board history; placing never removes or reissues stock."""
import uuid
from types import SimpleNamespace

from terralocal.server.domain.building_meeting_inventory import Stock
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-meeting-board-v1'
EVENT = 'BuildingMeetingClueBoardChanged'


def bad():
    return DomainError('BUILDING_MEETING_BOARD_INVALID', '线索板记录、领取来源或事件不匹配', 503)


def visible(values, entries, at):
    return {kind: ident for kind, ident in values.items()
            if entries[ident].created_at <= at
            and (entries[ident].expires_at is None or at < entries[ident].expires_at)}


def payload(data, owner_uid, base, row):
    grant, claim = base.grants[row.clue_id], base.claims[row.clue_id]
    rules = base.stock.rules
    return {'value': 1, 'schema': SCHEMA, 'id': row.id, 'sequence': row.sequence,
        'action': row.action, 'clue_type': row.clue_type, 'clue_id': row.clue_id,
        'room_version_id': row.room_version_id, 'grant_event_id': grant.event_id, 'claim_event_id': claim.event_id,
        'owner_uid': owner_uid, 'data_hash': rules.data_hash, 'catalog_hash': rules.hash,
        'source_identity': base.stock.source_identity}


def validated(data, account_id, owner_uid, base, changes, get, event_ids):
    try:
        changes = sorted(changes, key=lambda row: row.sequence)
        if [row.sequence for row in changes] != list(range(1, len(changes) + 1)):
            raise bad()
        entries = base.claimed_entries
        values, expected, at, consumed, cursor = {}, set(), 0, set(), 0
        exchanges = base.exchange.records
        rules = base.stock.rules
        for row in changes:
            item, claim = entries.get(row.clue_id), base.claims.get(row.clue_id)
            room, event = get(m.BuildingRoomVersion, row.room_version_id), get(m.DomainEvent, row.event_id)
            if (type(row.id) is not str or str(uuid.UUID(row.id)) != row.id
                    or type(row.event_id) is not str or str(uuid.UUID(row.event_id)) != row.event_id
                    or row.event_id in expected or row.account_id != account_id or item is None or claim is None
                    or row.clue_type not in rules.types or item.type != row.clue_type
                    or type(row.changed_at) is not int or not 0 <= row.changed_at < 2**63
                    or row.changed_at < max(at, claim.claimed_at) or room is None
                    or room.account_id != account_id or room.uid != owner_uid or room.room_id != 'MEETING'
                    or room.data_hash != rules.data_hash or room.slot_id != rules.slot_id or room.state != 'COMPLETED'
                    or type(room.completed_at) is not int or room.completed_at > row.changed_at
                    or event is None or event.account_id != account_id or event.event_type != EVENT
                    or event.occurred_at != row.changed_at or not same_json_value(event.payload, payload(data, owner_uid, base, row))):
                raise bad()
            rules.phase(room.level)
            Stock._available(item, row.changed_at)
            values = visible(values, entries, row.changed_at)
            if row.action == 'PUT':
                if row.clue_type in values or row.clue_id in consumed:
                    raise bad()
                values[row.clue_type] = row.clue_id
            elif row.action == 'TAKE':
                if values.get(row.clue_type) != row.clue_id:
                    raise bad()
                del values[row.clue_type]
            else:
                raise bad()
            at = row.changed_at
            expected.add(row.event_id)
            while cursor < len(exchanges) and exchanges[cursor].board_cut == row.sequence:
                exchange = exchanges[cursor]
                if exchange.started_at < at:
                    raise bad()
                values = visible(values, entries, exchange.started_at)
                if set(values) != set(rules.types) or not same_json_value(values, exchange.clues):
                    raise bad()
                consumed.update(values.values())
                values, at = {}, exchange.started_at
                cursor += 1
        if expected != set(event_ids) or cursor != len(exchanges) or consumed != base.exchange.consumed:
            raise bad()
        return SimpleNamespace(values=values, changes=changes, at=at, entries=entries)
    except (DomainError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise bad() from error


def _current(ctx):
    from terralocal.server.domain import building_meeting as meeting

    rules, _, room = meeting._room(ctx)
    base = meeting.history(ctx)
    if base is None:
        raise DomainError('BUILDING_MEETING_CLUE_NOT_OWNED', '当前账号没有已领取线索', 409)
    if ctx.now < base.at:
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '线索板已观察到更晚时间', 409)
    return rules, room, base, visible(base.board.values, base.board.entries, ctx.now)


def _append(ctx, room, base, action, item):
    from terralocal.server.domain import building_meeting as meeting

    owner = ctx.session.get(m.Account, ctx.account_id)
    row = m.BuildingClueBoardChange(id=str(uuid.uuid4()), account_id=ctx.account_id,
        sequence=len(base.board.changes) + 1, action=action, clue_type=item.type, clue_id=item.id,
        room_version_id=room.id, changed_at=ctx.now)
    row.event_id = meeting._emit(ctx, EVENT, ctx.now, payload(ctx.data, owner.uid, base, row))
    ctx.session.add(row)
    ctx.session.flush()
    meeting.history(ctx)
    return {}


def put(ctx, clue_id):
    rules, room, base, current = _current(ctx)
    if type(clue_id) is not str or not clue_id or len(clue_id) > 128:
        raise DomainError('BUILDING_MEETING_CLUE_ID_INVALID', '上板需要明确的线索实例ID', 400)
    item = base.board.entries.get(clue_id)
    if item is None or clue_id in base.exchange.consumed:
        raise DomainError('BUILDING_MEETING_CLUE_NOT_OWNED', '线索未由当前账号领取', 409)
    Stock._available(item, ctx.now)
    if item.type not in rules.types:
        raise bad()
    if item.type in current:
        raise DomainError('BUILDING_MEETING_BOARD_OCCUPIED', '该类型已有线索，请先取回', 409)
    return _append(ctx, room, base, 'PUT', item)


def take(ctx, clue_type):
    rules, room, base, current = _current(ctx)
    if type(clue_type) is not str or clue_type not in rules.types:
        raise DomainError('BUILDING_MEETING_CLUE_TYPE_UNKNOWN', '线索类型没有匹配定义', 404)
    ident = current.get(clue_type)
    if ident is None:
        raise DomainError('BUILDING_MEETING_BOARD_EMPTY', '该类型没有可取回的线索', 409)
    return _append(ctx, room, base, 'TAKE', base.board.entries[ident])
