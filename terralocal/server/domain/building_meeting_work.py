"""Canonical opt-in collection context; no automatic source grants or defaults."""
import copy
from fractions import Fraction

from terralocal.server.domain import building_meeting_math as math
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-meeting-collection-context-v1'


def bad():
    return DomainError('BUILDING_MEETING_WORK_INVALID', '采集上下文、附加率资格或精确进度无法核实', 503)


def source(data):
    rules = getattr(data, 'building_meeting_rules', None)
    if rules is None:
        raise DomainError('BUILDING_MEETING_CLOCK_SOURCE', '采集上下文缺少匹配会客室输入', 503)
    declared = getattr(data, 'meeting_source', None)
    return rules, declared.hash if declared is not None else rules.hash


def slots(frame):
    return {slot for slot, room in frame['rooms'].items() if room['kind'] == 'MEETING'}


def _encoded(value):
    value = math.fraction(value, signed=True)
    return {'numerator': value.numerator, 'denominator': value.denominator}


def _fraction(value, *, signed=True):
    if (type(value) is not dict or set(value) != {'numerator', 'denominator'}
            or type(value['numerator']) is not int or type(value['denominator']) is not int
            or value['denominator'] < 1):
        raise bad()
    return math.fraction(Fraction(value['numerator'], value['denominator']), signed=signed)


def _qualifications(data, value):
    if type(value) is not dict:
        raise bad()
    staff = getattr(data, 'building_staff_catalog', None)
    if staff is None:
        raise bad()
    for ident, row in value.items():
        if (type(ident) is not str or not ident.isascii() or not ident.isdecimal()
                or not 1 <= int(ident) < 2**31 or str(int(ident)) != ident
                or type(row) is not dict or set(row) != {'char_id', 'phase', 'level'}):
            raise bad()
        staff.validate_qualification(row['char_id'], phase=row['phase'], level=row['level'])
    return copy.deepcopy(value)


def pack(data, rooms):
    rules, identity = source(data)
    if type(rooms) is not dict or any(type(slot) is not str for slot in rooms):
        raise bad()
    result = {}
    assigned = set()
    for slot, row in sorted(rooms.items()):
        if (type(slot) is not str or not 1 <= len(slot) <= 32 or '\x00' in slot
                or type(row) is not dict or set(row) != {'level', 'pool', 'enabled', 'extra', 'qualifications'}
                or type(row['enabled']) is not bool):
            raise bad()
        phase = rules.phase(row['level'])
        qualifiers = _qualifications(data, row['qualifications'])
        if len(qualifiers) > phase.staff or assigned.intersection(qualifiers):
            raise bad()
        assigned.update(qualifiers)
        pool, extra = row['pool'], row['extra']
        if pool is None:
            if row['enabled'] or extra is not None or qualifiers:
                raise bad()
            encoded, extra_value = None, None
        else:
            pool = math.validate(rules, pool)
            dummy = {'workers': {ident: {'slot_id': slot} for ident in qualifiers}}
            extra = math.rate_source(dummy, slot, extra)
            encoded = {'progress': {'numerator': pool.progress.numerator, 'denominator': pool.progress.denominator},
                'ready': pool.ready}
            extra_value = {**extra, 'room_bonus': _encoded(extra['room_bonus']),
                'worker_bonuses': {ident: _encoded(amount) for ident, amount in sorted(extra['worker_bonuses'].items())}}
        result[slot] = {'level': row['level'], 'pool': encoded, 'enabled': row['enabled'],
            'extra': extra_value, 'qualifications': qualifiers}
    return {'schema': SCHEMA, 'catalog_hash': rules.hash, 'source_identity': identity, 'rooms': result}


def unpack(data, value):
    try:
        rules, identity = source(data)
        if (type(value) is not dict or set(value) != {'schema', 'catalog_hash', 'source_identity', 'rooms'}
                or value['schema'] != SCHEMA or value['catalog_hash'] != rules.hash
                or value['source_identity'] != identity or type(value['rooms']) is not dict):
            raise bad()
        rooms = {}
        for slot, row in value['rooms'].items():
            if type(row) is not dict or set(row) != {'level', 'pool', 'enabled', 'extra', 'qualifications'}:
                raise bad()
            raw = row['pool']
            pool = None
            if raw is not None:
                if type(raw) is not dict or set(raw) != {'progress', 'ready'}:
                    raise bad()
                pool = math.CollectionPool(_fraction(raw['progress'], signed=False), raw['ready'])
            extra = row['extra']
            if extra is not None:
                if type(extra) is not dict or set(extra) != {'policy', 'room_bonus', 'worker_bonuses', 'allow_tired'}:
                    raise bad()
                extra = {**extra, 'room_bonus': _fraction(extra['room_bonus']),
                    'worker_bonuses': {ident: _fraction(amount) for ident, amount in extra['worker_bonuses'].items()}}
            rooms[slot] = {**row, 'pool': pool, 'extra': extra}
        if not same_json_value(pack(data, rooms), value):
            raise bad()
        return rooms
    except (DomainError, ValueError, KeyError, TypeError, AttributeError, ZeroDivisionError, OverflowError) as error:
        raise bad() from error


def initial(data, frame, extras, qualifications):
    if type(extras) is not dict or set(extras) != slots(frame):
        raise bad()
    rooms = {}
    for slot in slots(frame):
        workers = {ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot}
        rooms[slot] = {'level': frame['rooms'][slot]['level'], 'pool': math.CollectionPool(Fraction(0)),
            'enabled': True, 'extra': math.rate_source(frame, slot, extras[slot]),
            'qualifications': _capture(frame, qualifications, workers)}
    return pack(data, rooms)


def _capture(frame, qualifications, workers):
    if (type(qualifications) is not dict or any(ident not in qualifications
            or type(qualifications[ident]) is not dict or set(qualifications[ident]) != {'phase', 'level'} for ident in workers)):
        raise bad()
    return {ident: {'char_id': frame['workers'][ident]['char_id'], **qualifications[ident]} for ident in workers}


def bindings(data, value, qualifications):
    if type(qualifications) is not dict:
        raise bad()
    for row in unpack(data, value).values():
        for ident, captured in row['qualifications'].items():
            if not same_json_value(qualifications.get(ident), captured):
                raise DomainError('BUILDING_MEETING_RATE_REBIND_REQUIRED', '采集附加率需要重新绑定当前养成资格', 409)


def clock_inputs(data, value, frame, qualifications):
    rooms = unpack(data, value)
    if set(rooms) != slots(frame) or any(row['level'] != frame['rooms'][slot]['level'] for slot, row in rooms.items()):
        raise bad()
    for slot, row in rooms.items():
        if row['pool'] is None:
            continue
        actual = _capture(frame, qualifications,
            {ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot})
        if not same_json_value(actual, row['qualifications']):
            raise DomainError('BUILDING_MEETING_RATE_REBIND_REQUIRED', '采集附加率需要重新绑定实际进驻人员', 409)
        math.rate_source(frame, slot, row['extra'])
    return {'meeting_pools': {slot: row['pool'] for slot, row in rooms.items()},
        'meeting_enabled': {slot: row['enabled'] for slot, row in rooms.items()},
        'meeting_sources': {slot: row['extra'] for slot, row in rooms.items()}}


def rebind(data, value, frame, qualifications):
    """Keep progress; new rooms stay inactive until their rates are declared."""
    previous, current = unpack(data, value), slots(frame)
    if any(row['pool'] is not None for slot, row in previous.items() if slot not in current):
        raise DomainError('BUILDING_MEETING_ROOM_IN_USE', '不能丢弃已初始化的采集来源和进度', 409)
    rooms = {}
    for slot in current:
        row = previous.get(slot)
        if row is None or row['pool'] is None:
            rooms[slot] = {'level': frame['rooms'][slot]['level'], 'pool': None, 'enabled': False,
                'extra': None, 'qualifications': {}}
        else:
            if row['level'] != frame['rooms'][slot]['level']:
                raise DomainError('BUILDING_MEETING_RATE_REBIND_REQUIRED', '采集附加率需要重新绑定房间等级', 409)
            rooms[slot] = row
    result = pack(data, rooms)
    clock_inputs(data, result, frame, qualifications)
    return result


def projected(data, value, pools):
    rooms = unpack(data, value)
    if type(pools) is not dict or set(pools) != set(rooms):
        raise bad()
    return pack(data, {slot: {**row, 'pool': pools[slot]} for slot, row in rooms.items()})


def inputs(value):
    return {key: copy.deepcopy(item) for key, item in value.items() if key != 'rooms'} | {'rooms': {
        slot: {key: copy.deepcopy(item) for key, item in row.items() if key != 'pool'} | {'initialized': row['pool'] is not None}
        for slot, row in value['rooms'].items()}}


def activity(data, value, changes):
    rooms = unpack(data, value)
    for slot, status in changes.items():
        if slot in rooms:
            if status not in {'WORKING', 'STOPPED'} or rooms[slot]['pool'] is None:
                raise bad()
            rooms[slot]['enabled'] = status == 'WORKING'
    return pack(data, rooms)
