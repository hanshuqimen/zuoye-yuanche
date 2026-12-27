"""Complete-board consumption and one durable, due initiator credit claim."""
import uuid
from types import SimpleNamespace

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-meeting-exchange-v1'
STARTED = 'BuildingMeetingExchangeStarted'
REWARDED = 'BuildingMeetingExchangeRewarded'
EVENTS = frozenset({STARTED, REWARDED})


def bad():
    return DomainError('BUILDING_MEETING_EXCHANGE_INVALID', '交流来源、消费或奖励记录不匹配', 503)


def _int(value, low=0):
    if type(value) is not int or not low <= value < 2**63:
        raise bad()
    return value


def start_payload(base, row):
    rules = base.stock.rules
    return {'value': 1, 'schema': SCHEMA, **{key: getattr(row, key) for key in (
        'id', 'sequence', 'owner_uid', 'data_hash', 'catalog_hash', 'source_identity', 'room_version_id',
        'started_at', 'ends_at', 'claim_cut', 'board_cut', 'clues')},
        'credit_id': rules.credit_item_id, 'credit_amount': rules.constants['initiatorBonus']}


def reward_payload(base, exchange, row):
    return {'value': 1, 'schema': SCHEMA, 'exchange_id': exchange.id, 'source_event_id': exchange.event_id,
        'owner_uid': exchange.owner_uid, 'claimed_at': row.claimed_at, 'amount': row.amount,
        'credit_id': base.stock.rules.credit_item_id, 'catalog_hash': exchange.catalog_hash,
        'source_identity': exchange.source_identity}


def validated(data, account_id, owner_uid, base, records, rewards, changes, get, event_ids):
    try:
        rules = base.stock.rules
        records = sorted(records, key=lambda row: row.sequence)
        if [row.sequence for row in records] != list(range(1, len(records) + 1)):
            raise bad()
        reward_map = {row.exchange_id: row for row in rewards}
        if len(reward_map) != len(rewards):
            raise bad()
        claims = sorted(base.claims.values(), key=lambda row: row.sequence)
        changes = sorted(changes, key=lambda row: row.sequence)
        consumed, expected, at, previous = set(), set(), 0, None

        def event(row, name, occurred_at, payload):
            if type(row.event_id) is not str or str(uuid.UUID(row.event_id)) != row.event_id or row.event_id in expected:
                raise bad()
            value = get(m.DomainEvent, row.event_id)
            if (value is None or value.account_id != account_id or value.event_type != name
                    or value.occurred_at != occurred_at or not same_json_value(value.payload, payload)):
                raise bad()
            expected.add(row.event_id)

        for row in records:
            room = get(m.BuildingRoomVersion, row.room_version_id)
            if (type(row.id) is not str or str(uuid.UUID(row.id)) != row.id or row.account_id != account_id
                    or row.owner_uid != owner_uid or row.data_hash != rules.data_hash or row.catalog_hash != rules.hash
                    or row.source_identity != base.stock.source_identity or room is None
                    or room.account_id != account_id or room.uid != owner_uid or room.room_id != 'MEETING'
                    or room.slot_id != rules.slot_id or room.data_hash != rules.data_hash or room.state != 'COMPLETED'
                    or type(room.completed_at) is not int or room.completed_at > _int(row.started_at)
                    or _int(row.ends_at) != row.started_at + rules.constants['communicationDuration']
                    or not 1 <= _int(row.claim_cut, 1) <= len(claims)
                    or not 1 <= _int(row.board_cut, 1) <= len(changes)
                    or claims[row.claim_cut - 1].claimed_at > row.started_at
                    or changes[row.board_cut - 1].changed_at > row.started_at
                    or (row.claim_cut < len(claims) and claims[row.claim_cut].claimed_at < row.started_at)
                    or (row.board_cut < len(changes) and changes[row.board_cut].changed_at < row.started_at)
                    or type(row.clues) is not dict or set(row.clues) != set(rules.types)
                    or any(type(ident) is not str for ident in row.clues.values())
                    or len(set(row.clues.values())) != len(rules.types)):
                raise bad()
            rules.phase(room.level)
            for kind, ident in row.clues.items():
                item, claim = base.claimed_entries.get(ident), base.claims.get(ident)
                if (item is None or claim is None or item.type != kind or claim.sequence > row.claim_cut
                        or claim.claimed_at > row.started_at or ident in consumed
                        or item.created_at > row.started_at
                        or (item.expires_at is not None and row.started_at >= item.expires_at)):
                    raise bad()
            if previous is not None:
                paid = reward_map.get(previous.id)
                if (row.claim_cut < previous.claim_cut or row.board_cut <= previous.board_cut
                        or row.started_at < previous.ends_at or paid is None or row.started_at < paid.claimed_at):
                    raise bad()
            event(row, STARTED, row.started_at, start_payload(base, row))
            paid = reward_map.get(row.id)
            if paid is not None:
                if (paid.account_id != account_id or _int(paid.claimed_at) < row.ends_at
                        or type(paid.amount) is not int or paid.amount != rules.constants['initiatorBonus']):
                    raise bad()
                event(paid, REWARDED, paid.claimed_at, reward_payload(base, row, paid))
                at = max(at, paid.claimed_at)
            consumed.update(row.clues.values())
            at, previous = max(at, row.started_at), row
        if set(reward_map) - {row.id for row in records} or expected != set(event_ids):
            raise bad()
        # A claim cut orders releases even when several commands share a second.
        active_own, cursor, gift_cursor, recycle_cursor = set(), 0, 0, 0
        sent = sorted(base.gifts.outgoing, key=lambda row: (row.claim_cut, row.sequence))
        recycled = sorted(base.recycles, key=lambda row: (row.claim_cut, row.sequence))
        for claim in claims:
            while cursor < len(records) and records[cursor].claim_cut < claim.sequence:
                active_own.difference_update(records[cursor].clues.values())
                cursor += 1
            while gift_cursor < len(sent) and sent[gift_cursor].claim_cut < claim.sequence:
                active_own.discard(sent[gift_cursor].original_clue_id)
                gift_cursor += 1
            while recycle_cursor < len(recycled) and recycled[recycle_cursor].claim_cut < claim.sequence:
                active_own.discard(recycled[recycle_cursor].clue_id)
                recycle_cursor += 1
            if claim.pool == 'OWN':
                active_own.add(claim.clue_id)
                if len(active_own) > rules.inventory_limit:
                    raise bad()
        return SimpleNamespace(records=records, rewards=reward_map, consumed=consumed, at=at)
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise bad() from error


def start(ctx):
    from terralocal.server.domain import building_meeting as meeting
    from terralocal.server.domain import building_meeting_board as board

    rules, room, base, current = board._current(ctx)
    if base.exchange.records and base.exchange.records[-1].id not in base.exchange.rewards:
        raise DomainError('BUILDING_MEETING_EXCHANGE_PENDING', '当前交流仍在进行或尚未领取奖励', 409)
    if set(current) != set(rules.types):
        raise DomainError('BUILDING_MEETING_BOARD_INCOMPLETE', '开启交流需要全部类型的有效已领取线索', 409)
    end = ctx.now + rules.constants['communicationDuration']
    _int(end)
    owner = ctx.session.get(m.Account, ctx.account_id)
    row = m.BuildingMeetingExchange(id=str(uuid.uuid4()), account_id=ctx.account_id,
        sequence=len(base.exchange.records) + 1, owner_uid=owner.uid, data_hash=rules.data_hash,
        catalog_hash=rules.hash, source_identity=base.stock.source_identity, room_version_id=room.id,
        started_at=ctx.now, ends_at=end, claim_cut=len(base.claims), board_cut=len(base.board.changes), clues=dict(current))
    row.event_id = meeting._emit(ctx, STARTED, ctx.now, start_payload(base, row))
    ctx.session.add(row)
    ctx.session.flush()
    meeting.history(ctx)
    from terralocal.server.domain.guide_missions import record

    record(ctx, ctx.session.get(m.DomainEvent, row.event_id))
    return {}


def require_start_event(ctx, event):
    """Only a persisted, current-account complete-board start can advance GUIDE."""
    from terralocal.server.domain import building_meeting as meeting

    state = meeting.history(ctx)
    saved = ctx.session.get(m.DomainEvent, event.id)
    if (state is None or saved is None or event.event_type != STARTED or saved.event_type != STARTED
            or event.account_id != ctx.account_id or saved.account_id != ctx.account_id
            or event.occurred_at != ctx.now or saved.occurred_at != event.occurred_at
            or not same_json_value(saved.payload, event.payload)
            or not any(row.event_id == event.id and row.started_at == event.occurred_at
                for row in state.exchange.records)):
        raise DomainError('BUILDING_MEETING_MISSION_SOURCE_INVALID', '交流任务缺少当前账号的真实开启来源', 503)


def claim(ctx):
    from terralocal.server.domain import building_meeting as meeting

    rules, _, _ = meeting._room(ctx)
    base = meeting.history(ctx)
    if base is None or not base.exchange.records:
        raise DomainError('BUILDING_MEETING_EXCHANGE_REQUIRED', '没有已开启的信息交流', 409)
    row = base.exchange.records[-1]
    if row.id in base.exchange.rewards:
        raise DomainError('BUILDING_MEETING_EXCHANGE_CLAIMED', '本次交流奖励已经领取', 409)
    if ctx.now < max(base.at, row.ends_at):
        raise DomainError('BUILDING_MEETING_EXCHANGE_NOT_DUE', '信息交流尚未到期或时钟回调', 409)
    paid = m.BuildingMeetingExchangeClaim(exchange_id=row.id, account_id=ctx.account_id,
        claimed_at=ctx.now, amount=rules.constants['initiatorBonus'])
    ctx.change_item(rules.credit_item_id, paid.amount)
    paid.event_id = meeting._emit(ctx, REWARDED, ctx.now, reward_payload(base, row, paid))
    ctx.session.add(paid)
    ctx.session.flush()
    meeting.history(ctx)
    from terralocal.server.domain.building_visits import cards

    return {'list': cards(ctx, exchange_id=row.id, detailed=True)}


def visitors(ctx):
    from terralocal.server.domain import building_meeting as meeting

    meeting._room(ctx)
    base = meeting.history(ctx)
    from terralocal.server.domain.building_visits import cards, history

    history(ctx, incoming=True)
    if base is None or not base.exchange.records:
        return []
    return cards(ctx, exchange_id=base.exchange.records[-1].id, detailed=True)
