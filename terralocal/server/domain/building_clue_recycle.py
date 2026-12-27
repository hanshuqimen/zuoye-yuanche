"""One source-bound own-clue retirement and its atomic matched credit reward.

Received clues and expiry rewards have separate eligibility and are not recycled
by this command. Taking a placed clue back first is an explicit local guard.
"""
import uuid

from terralocal.server.domain.building_meeting_inventory import Stock
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-meeting-own-clue-recycle-v1'
EVENT = 'BuildingMeetingOwnClueRecycled'
FIELDS = ('id', 'sequence', 'owner_uid', 'data_hash', 'catalog_hash', 'source_identity',
    'clue_id', 'room_version_id', 'recycled_at', 'claim_cut', 'board_cut', 'exchange_cut', 'amount')


def bad():
    return DomainError('BUILDING_CLUE_RECYCLE_INVALID', '线索回收来源、消费或信用记录不匹配', 503)


def integer(value, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63:
        raise bad()
    return value


def payload(base, row):
    return {'value': 1, 'schema': SCHEMA, **{key: getattr(row, key) for key in FIELDS},
        'grant_event_id': base.grants[row.clue_id].event_id,
        'claim_event_id': base.claims[row.clue_id].event_id, 'credit_id': base.stock.rules.credit_item_id}


def validated(account_id, owner_uid, base, records, exchanges, changes, get, event_ids):
    """Validate immutable receipts before board replay and historical capacity."""
    try:
        records = sorted(records, key=lambda row: row.sequence)
        claims = sorted(base.claims.values(), key=lambda row: row.sequence)
        changes = sorted(changes, key=lambda row: row.sequence)
        exchanges = sorted(exchanges, key=lambda row: row.sequence)
        rules = base.stock.rules
        expected, used, previous = set(), set(), None
        for sequence, row in enumerate(records, 1):
            item, claim = base.claimed_entries.get(row.clue_id), base.claims.get(row.clue_id)
            room, event = get(m.BuildingRoomVersion, row.room_version_id), get(m.DomainEvent, row.event_id)
            if (integer(row.sequence, 1) != sequence or type(row.id) is not str or str(uuid.UUID(row.id)) != row.id
                    or type(row.event_id) is not str or str(uuid.UUID(row.event_id)) != row.event_id
                    or row.event_id in expected or row.clue_id in used or row.account_id != account_id
                    or row.owner_uid != owner_uid or row.data_hash != rules.data_hash or row.catalog_hash != rules.hash
                    or row.source_identity != base.stock.source_identity or item is None or claim is None
                    or claim.pool != 'OWN' or item.origin not in {'DAILY', 'SEARCH'}
                    or room is None or room.account_id != account_id or room.uid != owner_uid
                    or room.room_id != 'MEETING' or room.slot_id != rules.slot_id or room.data_hash != rules.data_hash
                    or room.state != 'COMPLETED' or integer(room.completed_at) > integer(row.recycled_at)
                    or not claim.sequence <= integer(row.claim_cut, 1) <= len(claims)
                    or not 0 <= integer(row.board_cut) <= len(changes)
                    or not 0 <= integer(row.exchange_cut) <= len(exchanges)
                    or integer(row.amount) != rules.constants['recycleBonus']):
                raise bad()
            rules.phase(room.level)
            Stock._available(item, row.recycled_at)
            for cut, values, name in ((row.claim_cut, claims, 'claimed_at'),
                    (row.board_cut, changes, 'changed_at'), (row.exchange_cut, exchanges, 'started_at')):
                if (cut and getattr(values[cut - 1], name) > row.recycled_at
                        or cut < len(values) and getattr(values[cut], name) < row.recycled_at):
                    raise bad()
            if previous is not None and any(getattr(row, key) < getattr(previous, key)
                    for key in ('recycled_at', 'claim_cut', 'board_cut', 'exchange_cut')):
                raise bad()
            if (event is None or event.account_id != account_id or event.event_type != EVENT
                    or event.occurred_at != row.recycled_at or not same_json_value(event.payload, payload(base, row))):
                raise bad()
            expected.add(row.event_id)
            used.add(row.clue_id)
            previous = row
        if expected != set(event_ids):
            raise bad()
        return records
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise bad() from error


def validate_account(base):
    # An instance cannot be sent, exchanged and recycled, even at the same second.
    if base.recycled_ids & (base.sent_ids | base.exchange.consumed):
        raise bad()


def own(ctx, clue_id):
    from terralocal.server.domain import building_meeting as meeting
    from terralocal.server.domain import building_meeting_board as board
    from terralocal.server.persistence.migrations import CLUE_RECYCLE_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one_or_none()
    if not revision_at_least(stamp, CLUE_RECYCLE_REVISION):
        raise DomainError('BUILDING_CLUE_RECYCLE_MIGRATION_REQUIRED', '回收需要已完成对应的存档迁移', 503)
    if type(clue_id) is not str or not 1 <= len(clue_id) <= 128:
        raise DomainError('BUILDING_MEETING_CLUE_ID_INVALID', '回收需要明确的线索实例ID', 400)
    rules, _, room = meeting._room(ctx)
    base = meeting.history(ctx)
    if ctx.now < max(room.completed_at, base.at if base else 0):
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '回收时间早于已保存的线索来源', 409)
    item = next((item for item in base.stock.own if item.id == clue_id), None) if base else None
    if item is None:
        raise DomainError('BUILDING_CLUE_NOT_RECYCLABLE', '只能回收当前账号已领取且未消费的自有线索', 409)
    Stock._available(item, ctx.now)
    if clue_id in board.visible(base.board.values, base.board.entries, ctx.now).values():
        raise DomainError('BUILDING_CLUE_ON_BOARD', '请先取回线索再回收', 409)
    actor = ctx.session.get(m.Account, ctx.account_id)
    row = m.BuildingClueRecycle(id=str(uuid.uuid4()), account_id=ctx.account_id,
        sequence=len(base.recycles) + 1, owner_uid=actor.uid, data_hash=rules.data_hash,
        catalog_hash=rules.hash, source_identity=base.stock.source_identity, clue_id=clue_id,
        room_version_id=room.id, recycled_at=ctx.now, claim_cut=len(base.claims),
        board_cut=len(base.board.changes), exchange_cut=len(base.exchange.records), amount=rules.constants['recycleBonus'])
    row.event_id = meeting._emit(ctx, EVENT, ctx.now, payload(base, row))
    ctx.session.add(row)
    ctx.change_item(rules.credit_item_id, row.amount)
    ctx.session.flush()
    meeting.history(ctx)
    return {}
