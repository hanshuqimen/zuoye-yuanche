"""Per-slot first-build grants with an explicit, non-retroactive tracking cut."""
from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

TRACKED = 'BuildingInitialFurnitureTrackingStarted'
GRANTED = 'BuildingInitialFurnitureGranted'
EVENTS = {TRACKED, GRANTED}
MARKER = 'initial_furniture_rule'


def _source(data):
    source = getattr(data, 'initial_furniture_catalog', None)
    if source is None:
        raise DomainError('BUILDING_INITIAL_FURNITURE_UNVERIFIED', '当前数据没有匹配的宿舍初始配套', 501)
    return source


def _tracking(state, source, cut):
    return {'value': 1, 'schema': 'building-initial-furniture-tracking-v1', 'uid': state.uid,
        'data_hash': state.data_hash, 'catalog_hash': source.hash, 'after_version_sequence': cut}


def _marker(source, tracked_id, eligible):
    return {'schema': 'dorm-first-build-v1', 'catalog_hash': source.hash,
        'tracking_event_id': tracked_id, 'eligible': eligible}


def _grant(version, source, tracked_id):
    return {'value': 1, 'uid': version.uid, 'data_hash': version.data_hash, 'slot_id': version.slot_id,
        'version_id': version.id, 'definition_hash': version.definition_hash,
        'tracking_event_id': tracked_id, 'catalog_hash': source.hash, 'definition': source.quote()}


def _events(ctx):
    return ctx.session.scalars(select(m.DomainEvent).where(m.DomainEvent.account_id == ctx.account_id,
        m.DomainEvent.event_type.in_(EVENTS)).order_by(m.DomainEvent.id)).all()


def begin(ctx, state, versions, slot_id):
    source = _source(ctx.data)
    trackers = [row for row in _events(ctx) if row.event_type == TRACKED]
    if not trackers:
        ctx.emit(TRACKED, **{k: v for k, v in _tracking(state, source, len(versions)).items() if k != 'value'})
        ctx.session.flush()
        trackers = [row for row in _events(ctx) if row.event_type == TRACKED]
    if len(trackers) != 1:
        raise ValueError('宿舍初始配套跟踪来源重复')
    eligible = not any(v.slot_id == slot_id and v.room_id == 'DORMITORY' for v in versions)
    return _marker(source, trackers[0].id, eligible)


def finish(ctx, version, marker):
    if not marker['eligible']:
        return
    source = _source(ctx.data)
    quote = source.quote()
    granted = ctx.rewards(quote['items'])
    if not same_json_value(granted, quote['items']):
        raise ValueError('宿舍初始配套物品类型或数量改变')
    ctx.emit(GRANTED, **{k: v for k, v in _grant(version, source, marker['tracking_event_id']).items() if k != 'value'})
    ctx.session.flush()


def validate(data, state, versions, events):
    """Return exact expected new-version markers and referenced event identities."""
    if not events:
        if any(type(v.definition) is dict and MARKER in v.definition for v in versions):
            raise ValueError('宿舍初始配套缺少跟踪或发放来源')
        return {}, set()
    if state is None or any(e.account_id != state.account_id for e in events):
        raise ValueError('宿舍初始配套账户来源不匹配')
    source = _source(data)
    trackers = [e for e in events if e.event_type == TRACKED]
    grants = [e for e in events if e.event_type == GRANTED]
    if len(trackers) != 1 or len(events) != 1 + len(grants):
        raise ValueError('宿舍初始配套跟踪事件不唯一')
    tracker = trackers[0]
    cut = tracker.payload.get('after_version_sequence') if type(tracker.payload) is dict else None
    ordered = sorted(versions, key=lambda v: v.sequence)
    if (type(cut) is not int or not 1 <= cut < len(ordered)
            or not same_json_value(tracker.payload, _tracking(state, source, cut))
            or type(tracker.occurred_at) is not int or tracker.occurred_at != ordered[cut].started_at
            or not state.created_at <= tracker.occurred_at <= state.last_observed_at
            or ordered[cut - 1].started_at > tracker.occurred_at
            or ordered[cut].origin != 'BUILD' or ordered[cut].room_id != 'DORMITORY'):
        raise ValueError('宿舍初始配套跟踪边界不匹配')
    markers, expected, seen = {}, {}, set()
    for version in ordered:
        if version.sequence > cut and version.room_id == 'DORMITORY' and version.origin == 'BUILD':
            if version.level != 1:
                raise ValueError('宿舍初始配套必须绑定首次一级建造')
            eligible = version.slot_id not in seen
            markers[version.id] = _marker(source, tracker.id, eligible)
            if eligible:
                expected[version.id] = version
        if version.room_id == 'DORMITORY':
            seen.add(version.slot_id)
    if len(grants) != len(expected):
        raise ValueError('宿舍初始配套发放数量或首次资格不匹配')
    consumed = set()
    for event in grants:
        key = event.payload.get('version_id') if type(event.payload) is dict else None
        version = expected.get(key)
        if (version is None or key in consumed or type(event.occurred_at) is not int
                or event.occurred_at != version.completed_at
                or not same_json_value(event.payload, _grant(version, source, tracker.id))):
            raise ValueError('宿舍初始配套发放定义或版本来源不匹配')
        consumed.add(key)
    return markers, {event.id for event in events}
