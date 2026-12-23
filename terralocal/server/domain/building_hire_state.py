"""Canonical office balances embedded in the opt-in v6 production trajectory."""
from fractions import Fraction

from terralocal.server.domain import building_hire_math as math
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-office-balances-v1'


def bad():
    return DomainError('BUILDING_HIRE_STATE_INVALID', '办公室联络来源、精确进度或房间绑定不匹配', 503)


def source(data):
    value = getattr(data, 'building_hire_rules', None)
    if value is None:
        raise DomainError('BUILDING_HIRE_UNAVAILABLE', '当前数据缺少匹配办公室联络规则', 501)
    return value


def slots(frame):
    return {slot for slot, room in frame['rooms'].items() if room['kind'] == 'HIRE'}


def pack(data, rooms):
    rules = source(data)
    if type(rooms) is not dict:
        raise bad()
    result = {}
    for slot, row in sorted(rooms.items()):
        if (type(slot) is not str or not slot or len(slot) > 32 or type(row) is not dict
                or set(row) != {'level', 'pool', 'enabled'} or type(row['enabled']) is not bool):
            raise bad()
        rules.phase(row['level'])
        pool = row['pool']
        if pool is None:
            if row['enabled']:
                raise bad()
            encoded = None
        else:
            pool = math.validate(rules, row['level'], pool)
            encoded = {'count': pool.count, 'progress': {'numerator': pool.progress.numerator,
                                                       'denominator': pool.progress.denominator}}
        result[slot] = {'level': row['level'], 'pool': encoded, 'enabled': row['enabled']}
    return {'schema': SCHEMA, 'catalog_hash': rules.hash, 'rooms': result}


def unpack(data, value):
    try:
        if (type(value) is not dict or set(value) != {'schema', 'catalog_hash', 'rooms'}
                or value['schema'] != SCHEMA or value['catalog_hash'] != source(data).hash
                or type(value['rooms']) is not dict):
            raise bad()
        rooms = {}
        for slot, row in value['rooms'].items():
            if type(row) is not dict or set(row) != {'level', 'pool', 'enabled'}:
                raise bad()
            raw = row['pool']
            if raw is None:
                pool = None
            else:
                if type(raw) is not dict or set(raw) != {'count', 'progress'}:
                    raise bad()
                phase = raw['progress']
                if (type(phase) is not dict or set(phase) != {'numerator', 'denominator'}
                        or type(phase['numerator']) is not int or type(phase['denominator']) is not int
                        or phase['denominator'] < 1):
                    raise bad()
                pool = math.ContactPool(raw['count'], Fraction(phase['numerator'], phase['denominator']))
            rooms[slot] = {'level': row['level'], 'pool': pool, 'enabled': row['enabled']}
        if not same_json_value(pack(data, rooms), value):
            raise bad()
        return rooms
    except (DomainError, KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError) as error:
        raise bad() from error


def initial(data, frame):
    return pack(data, {slot: {'level': frame['rooms'][slot]['level'],
        'pool': math.ContactPool(0, Fraction(0)), 'enabled': True} for slot in slots(frame)})


def rebind(data, value, frame):
    previous = unpack(data, value)
    current = slots(frame)
    if any(row['pool'] is not None for slot, row in previous.items() if slot not in current):
        raise DomainError('BUILDING_HIRE_ROOM_IN_USE', '已有联络余额的办公室不能丢弃来源', 409)
    return pack(data, {slot: {**previous.get(slot, {'pool': None, 'enabled': False}),
        'level': frame['rooms'][slot]['level']} for slot in current})


def inputs(value):
    return {'schema': SCHEMA, 'catalog_hash': value['catalog_hash'], 'rooms': {
        slot: {'level': row['level'], 'enabled': row['enabled'], 'initialized': row['pool'] is not None}
        for slot, row in value['rooms'].items()}}


def clock_inputs(data, value, frame):
    rooms = unpack(data, value)
    if (set(rooms) != slots(frame)
            or any(row['level'] != frame['rooms'][slot]['level'] for slot, row in rooms.items())):
        raise bad()
    return {'hire_pools': {slot: row['pool'] for slot, row in rooms.items()},
            'hire_enabled': {slot: row['enabled'] for slot, row in rooms.items()}}


def projected(data, value, pools):
    rooms = unpack(data, value)
    if type(pools) is not dict or set(pools) != set(rooms):
        raise bad()
    return pack(data, {slot: {**row, 'pool': pools[slot]} for slot, row in rooms.items()})


def activity(data, value, changes):
    rooms = unpack(data, value)
    for slot, status in changes.items():
        if slot in rooms:
            if status not in {'WORKING', 'STOPPED'} or rooms[slot]['pool'] is None:
                raise bad()
            rooms[slot]['enabled'] = status == 'WORKING'
    return pack(data, rooms)


def debit(data, value, slot):
    rooms = unpack(data, value)
    if type(slot) is not str or slot not in rooms or rooms[slot]['pool'] is None:
        raise DomainError('BUILDING_HIRE_REQUIRED', '当前账号没有已初始化的办公室联络来源', 409)
    pool = rooms[slot]['pool']
    if pool.count < 1:
        raise DomainError('INSUFFICIENT_RECRUIT_REFRESH', '当前没有可用的公招标签刷新次数', 409)
    rooms[slot]['pool'] = math.ContactPool(pool.count - 1, pool.progress)
    return pack(data, rooms)


def initialize(data, value, frame, action, *, get, account_id, at):
    from terralocal.server.persistence import models as m

    if type(action) is not dict or set(action) != {'op', 'slot_id', 'source_id'} or action['op'] != 'INITIALIZE':
        raise bad()
    rooms = unpack(data, value)
    slot = action['slot_id']
    if type(slot) is not str or slot not in rooms or rooms[slot]['pool'] is not None:
        raise bad()
    row = get(m.BuildingRoomVersion, action['source_id'])
    if (row is None or row.account_id != account_id or row.data_hash != source(data).data_hash
            or row.slot_id != slot or row.room_id != 'HIRE' or row.level != 1 or row.origin != 'BUILD'
            or row.state != 'COMPLETED' or row.completed_at is None or row.completed_at > at
            or frame['rooms'][slot]['level'] != 1):
        raise bad()
    rooms[slot] = {'level': 1, 'pool': math.ContactPool(0, Fraction(0)), 'enabled': True}
    return pack(data, rooms)
