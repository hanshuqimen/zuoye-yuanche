"""Append-only ordinary-dorm layouts; ownership is reserved across current rooms."""
import uuid
from collections import Counter

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_diy import DEFAULT_MARKER
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SAVED = 'BuildingDiySolutionSaved'
EVENTS = {SAVED}


def _source(data):
    source = getattr(data, 'building_diy_catalog', None)
    if source is None:
        raise DomainError('BUILDING_DIY_UNAVAILABLE', '当前数据没有匹配的宿舍布置目录', 501)
    return source


def _int(value, minimum=0, maximum=253_402_300_799):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('宿舍布置序号或时间非法')
    return value


def _quote(source, room, solution):
    if room.room_id != 'DORMITORY':
        raise DomainError('BUILDING_DIY_ROOM_UNVERIFIED', '当前仅匹配普通宿舍布置', 501)
    return {**source.solution(solution, level=room.level), 'slot_id': room.slot_id,
        'room_version_id': room.id, 'room_definition_hash': room.definition_hash}


def _payload(row):
    return {'value': 1, 'diy_version_id': row.id, 'slot_id': row.slot_id, 'sequence': row.sequence,
        'after_version_sequence': row.after_version_sequence, 'room_version_id': row.room_version_id,
        'previous_id': row.previous_id, 'origin': row.origin, 'definition_hash': row.definition_hash}


def latest(records):
    return {row.slot_id: row for row in sorted(records, key=lambda r: r.sequence)}


def in_use(current):
    result = Counter()
    for row in current.values():
        result.update(row.definition['items'])
    return result


def validate(data, state, rooms, records, get, *, check_ownership=True):
    if type(check_ownership) is not bool:
        raise ValueError('宿舍布置持有检查开关非法')
    markers = {r.id: r for r in rooms if type(r.definition) is dict and DEFAULT_MARKER in r.definition}
    if not records and not markers:
        return {}, set()
    if state is None:
        raise ValueError('宿舍布置缺少基建来源')
    source = _source(data)
    ordered_rooms = sorted(rooms, key=lambda r: r.sequence)
    ordered = sorted(records, key=lambda r: _int(r.sequence, 1))
    if [r.sequence for r in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError('宿舍布置版本序列缺失或重复')
    current, references, autos, at_cut, cursor, cut_before, time_before = {}, set(), set(), {}, 0, 0, state.created_at
    for row in ordered:
        if (str(uuid.UUID(row.id)) != row.id or row.account_id != state.account_id or row.uid != state.uid
                or row.data_hash != state.data_hash or row.catalog_hash != source.hash):
            raise ValueError('宿舍布置账户或数据身份不符')
        cut = _int(row.after_version_sequence, max(1, cut_before), len(rooms))
        _int(row.saved_at, time_before, state.last_observed_at)
        while cursor < cut:
            room = ordered_rooms[cursor]
            at_cut[room.slot_id] = room
            cursor += 1
        room = at_cut.get(row.slot_id)
        if (room is None or room.id != row.room_version_id or room.account_id != state.account_id
                or room.uid != state.uid or room.data_hash != state.data_hash or room.state != 'COMPLETED'
                or room.completed_at > row.saved_at or ordered_rooms[cut - 1].started_at > row.saved_at
                or cut < len(rooms) and ordered_rooms[cut].started_at < row.saved_at):
            raise ValueError('宿舍布置绑定了未来或过期的房间版本')
        previous = current.get(row.slot_id)
        if row.previous_id != (previous.id if previous else None):
            raise ValueError('宿舍布置父版本不匹配')
        if row.origin == 'AUTO':
            if (room.id not in markers or room.id in autos or previous is not None or cut != room.sequence
                    or room.origin != 'BUILD' or room.level != 1 or row.saved_at != room.completed_at
                    or room.definition.get('initial_furniture_rule', {}).get('eligible') is not True
                    or not same_json_value(room.definition[DEFAULT_MARKER], source.default_marker())
                    or not same_json_value(row.definition.get('solution'), source.default_solution())):
                raise ValueError('默认宿舍布置来源不匹配')
            autos.add(room.id)
        elif row.origin != 'SAVE':
            raise ValueError('宿舍布置来源类型未知')
        quote = _quote(source, room, row.definition['solution'])
        if not same_json_value(row.definition, quote) or row.definition_hash != fingerprint(quote):
            raise ValueError('宿舍布置定义或氛围数据被修改')
        event = get(m.DomainEvent, row.event_id)
        if (event is None or event.account_id != state.account_id or event.event_type != SAVED
                or type(event.occurred_at) is not int or event.occurred_at != row.saved_at
                or not same_json_value(event.payload, _payload(row)) or event.id in references):
            raise ValueError('宿舍布置事件引用不匹配')
        references.add(event.id)
        current[row.slot_id], cut_before, time_before = row, cut, row.saved_at
    if autos != markers.keys():
        raise ValueError('新宿舍缺少绑定的默认布置')
    if check_ownership:
        for item, amount in in_use(current).items():
            owner = get(m.OwnedFurniture, (state.account_id, item))
            if owner is None or type(owner.count) is not int or owner.count < amount:
                raise ValueError('宿舍布置超过账号实际持有家具')
    return current, references


def _append(ctx, state, versions, room, solution, origin):
    source = _source(ctx.data)
    records = ctx.rows(m.BuildingDiyVersion)
    current = latest(records)
    previous = current.get(room.slot_id)
    quote = _quote(source, room, solution)
    occupied = in_use({slot: row for slot, row in current.items() if slot != room.slot_id})
    for item, amount in quote['items'].items():
        if ctx.balance(item) < occupied[item] + amount:
            raise DomainError('BUILDING_DIY_FURNITURE_REQUIRED', '家具已被其他房间占用或持有数量不足', 409)
    if origin == 'SAVE' and previous is not None and same_json_value(previous.definition['solution'], solution):
        return previous
    row = m.BuildingDiyVersion(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=state.uid,
        data_hash=state.data_hash, catalog_hash=source.hash, slot_id=room.slot_id, sequence=len(records) + 1,
        after_version_sequence=len(versions), room_version_id=room.id, previous_id=previous.id if previous else None,
        origin=origin, saved_at=ctx.now, definition=quote, definition_hash=fingerprint(quote))
    ctx.emit(SAVED, **{k: v for k, v in _payload(row).items() if k != 'value'})
    ctx.session.flush()
    events = ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type == SAVED, m.DomainEvent.payload['diy_version_id'].as_string() == row.id)).all()
    if len(events) != 1:
        raise ValueError('宿舍布置事件不唯一')
    row.event_id = events[0].id
    ctx.session.add(row)
    ctx.session.flush()
    return row


def install_default(ctx, state, versions, room):
    return _append(ctx, state, versions, room, _source(ctx.data).default_solution(), 'AUTO')


def change(ctx, slot_id, solution):
    from terralocal.server.domain import building_construction as building

    _, state, _, versions, current = building._account(ctx)
    room = current.get(slot_id)
    if room is None:
        raise DomainError('BUILDING_DIY_ROOM_REQUIRED', '舱位没有已建成的宿舍', 409)
    if ctx.now > state.last_observed_at:
        building.reconcile(ctx)
    _append(ctx, state, versions, room, solution, 'SAVE')
    building.history(ctx)
    return {}


def inspect(ctx, rooms):
    """Read-only management view after the caller has validated room history."""
    source = getattr(ctx.data, 'building_diy_catalog', None)
    records = ctx.read_rows(m.BuildingDiyVersion)
    current = latest(records)
    return {'available': source is not None, 'backgroundsVerified': False, 'nativeVerified': False,
        'inUse': dict(sorted(in_use(current).items())),
        'rooms': {slot: {'versionId': row.id, 'roomVersionId': row.room_version_id,
            'savedAt': row.saved_at, 'origin': row.origin, 'comfortRaw': row.definition['comfort_raw'],
            'comfort': min(source.global_limit, source.limits[rooms[slot].level], row.definition['comfort_raw']),
            'solution': row.definition['solution']} for slot, row in current.items()},
        'versions': [{'id': row.id, 'slotId': row.slot_id, 'sequence': row.sequence,
            'previousId': row.previous_id, 'afterVersionSequence': row.after_version_sequence,
            'roomVersionId': row.room_version_id, 'origin': row.origin, 'savedAt': row.saved_at}
            for row in sorted(records, key=lambda r: r.sequence)]}
