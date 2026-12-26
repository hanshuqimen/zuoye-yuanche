"""Source-bound two-account clue delivery and permanent receive-credit receipts."""
import copy
import uuid
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.building_meeting_inventory import Clue
from terralocal.server.domain.building_visit_rules import day
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'building-clue-transfer-credit-v1'
SENT = 'BuildingClueSent'
DELIVERED = 'BuildingClueDelivered'
BASELINED = 'BuildingClueReceiveBaselineCaptured'
REWARDED = 'BuildingClueReceiveRewarded'
EVENTS = frozenset({SENT, BASELINED, REWARDED})
ENTITIES = (m.BuildingClueTransfer, m.BuildingClueReceiveBaseline, m.BuildingClueReceiveReward)
ROOM_FIELDS = ('id', 'account_id', 'uid', 'data_hash', 'slot_id', 'room_id', 'level', 'state', 'completed_at')
GRANT_FIELDS = ('account_id', 'clue_id', 'sequence', 'owner_uid', 'data_hash', 'catalog_hash', 'source_identity',
    'origin', 'source_ref', 'room_version_id', 'offered_at', 'event_id', 'definition')
CLAIM_FIELDS = ('account_id', 'clue_id', 'sequence', 'pool', 'claimed_at', 'event_id')
TRANSFER_FIELDS = ('id', 'sender_uid', 'recipient_uid', 'sequence', 'original_clue_id', 'gift_clue_id',
    'sent_at', 'claim_cut', 'board_cut', 'exchange_cut')


def bad():
    return DomainError('BUILDING_CLUE_GIFT_INVALID', '线索转移、来源或信用领取记录不匹配，请保留保存', 503)


def integer(value, low=0):
    if type(value) is not int or not low <= value < 2**63:
        raise bad()
    return value


def identifier(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise bad()
    return value


def captured(row, fields):
    return copy.deepcopy({key: getattr(row, key) for key in fields})


def binding(rules, identity):
    return {'schema': SCHEMA, 'data_hash': rules.data_hash, 'catalog_hash': rules.hash, 'source_identity': identity}


def payload(kind, definition):
    return {'value': 1, 'schema': SCHEMA, 'kind': kind, 'source': copy.deepcopy(definition)}


def delivery_payload(row):
    return payload('DELIVERY', {'transfer_id': row.id, 'delivery': row.definition['delivery']})


def _event(get, accounts, expected, uid, event_id, kind, at, body):
    identifier(event_id)
    event, owner = get(m.DomainEvent, event_id), accounts.get(uid)
    if owner is None:
        if event is not None:
            raise bad()
    elif (event is None or event.account_id != owner.id or event.event_type != kind
            or event.occurred_at != at or not same_json_value(event.payload, body) or event_id in expected):
        raise bad()
    else:
        expected.add(event_id)


def _room(rules, uid, at, value, owner, get):
    if (type(value) is not dict or set(value) != set(ROOM_FIELDS) or value['uid'] != uid
            or value['room_id'] != 'MEETING' or value['slot_id'] != rules.slot_id
            or value['state'] != 'COMPLETED' or value['data_hash'] != rules.data_hash
            or integer(value['completed_at']) > at):
        raise bad()
    rules.phase(value['level'])
    if owner is not None:
        row = get(m.BuildingRoomVersion, value['id'])
        if row is None or row.account_id != owner.id or not same_json_value(captured(row, ROOM_FIELDS), value):
            raise bad()


def _friend_cut(uid, peer_uid, at, identifiers, get):
    if type(identifiers) is not list or not identifiers or len(set(identifiers)) != len(identifiers):
        raise bad()
    state = {}
    for sequence, ident in enumerate(identifiers, 1):
        row = get(m.FriendSocialChange, identifier(ident))
        if row is None or row.uid != uid or row.sequence != sequence or row.occurred_at > at:
            raise bad()
        if sequence == 1:
            if row.kind != 'BASELINE':
                raise bad()
            state = copy.deepcopy(row.definition['friends'])
        else:
            for patch in row.definition['patches']:
                if not same_json_value(state.get(patch['uid']), patch['before']):
                    raise bad()
                if patch['after'] is None:
                    state.pop(patch['uid'], None)
                else:
                    state[patch['uid']] = patch['after']
    if state.get(peer_uid, {}).get('synthetic') is not False:
        raise bad()


def validate_all(data, transfers, baselines, rewards, accounts, get, event_ids):
    from terralocal.server.domain import building_meeting as meeting

    try:
        if not transfers and not baselines and not rewards:
            if event_ids:
                raise bad()
            return
        rules, identity = meeting.source(data)
        expected, sequences, originals, deliveries = set(), {}, set(), set()
        for row in sorted(transfers, key=lambda value: (value.sender_uid, value.sequence)):
            identifier(row.id)
            value = row.definition
            keys = set(TRANSFER_FIELDS) | set(binding(rules, identity)) | {
                'original', 'gift', 'grant', 'claim', 'sender_room', 'recipient_room', 'friend_cuts', 'delivery', 'amount'}
            if (type(value) is not dict or set(value) != keys
                    or any(not same_json_value(value[key], getattr(row, key)) for key in TRANSFER_FIELDS)
                    or any(not same_json_value(value[key], item) for key, item in binding(rules, identity).items())
                    or row.sender_uid == row.recipient_uid or type(value['amount']) is not int
                    or value['amount'] != rules.constants['transferBonus']):
                raise bad()
            original = Clue.restore(rules, identity, value['original'])
            gift = Clue.restore(rules, identity, value['gift'])
            sender, recipient = accounts.get(row.sender_uid), accounts.get(row.recipient_uid)
            previous = sequences.get(row.sender_uid)
            if (row.sender_id != (sender.id if sender else None) or row.recipient_id != (recipient.id if recipient else None)
                    or integer(row.sequence, 1) != (previous.sequence + 1 if previous else 1)
                    or integer(row.sent_at) < (previous.sent_at if previous else 0)
                    or integer(row.claim_cut, 1) < (previous.claim_cut if previous else 0)
                    or integer(row.board_cut) < (previous.board_cut if previous else 0)
                    or integer(row.exchange_cut) < (previous.exchange_cut if previous else 0)
                    or original.id != row.original_clue_id or original.origin not in {'DAILY', 'SEARCH'}
                    or original.uid != meeting.numeric_uid(row.sender_uid) or original.created_at > row.sent_at
                    or gift.id != row.gift_clue_id or gift.origin != 'GIFT' or gift.record_id != original.record_id
                    or gift.uid != original.uid or gift.chars != original.chars or gift.created_at != row.sent_at
                    or gift.source_ref != 'transfer:' + row.id
                    or gift.expires_at != row.sent_at + rules.constants['expiredDays'] * 86400
                    or (row.sender_uid, original.id) in originals or (row.recipient_uid, gift.id) in deliveries):
                raise bad()
            for side, uid, owner in (('sender_room', row.sender_uid, sender), ('recipient_room', row.recipient_uid, recipient)):
                _room(rules, uid, row.sent_at, value[side], owner, get)
            cuts = value['friend_cuts']
            if type(cuts) is not dict or set(cuts) != {row.sender_uid, row.recipient_uid}:
                raise bad()
            _friend_cut(row.sender_uid, row.recipient_uid, row.sent_at, cuts[row.sender_uid], get)
            _friend_cut(row.recipient_uid, row.sender_uid, row.sent_at, cuts[row.recipient_uid], get)
            grant, claim, delivery = value['grant'], value['claim'], value['delivery']
            if (type(grant) is not dict or set(grant) != set(GRANT_FIELDS)
                    or type(claim) is not dict or set(claim) != set(CLAIM_FIELDS)
                    or grant['clue_id'] != original.id or not same_json_value(grant['definition'], original.definition())
                    or grant['owner_uid'] != row.sender_uid or grant['origin'] != original.origin
                    or grant['source_ref'] != original.source_ref
                    or grant['account_id'] != value['sender_room']['account_id']
                    or any(grant[key] != item for key, item in binding(rules, identity).items() if key != 'schema')
                    or claim['clue_id'] != original.id or claim['account_id'] != grant['account_id']
                    or claim['pool'] != 'OWN' or integer(claim['sequence'], 1) > row.claim_cut
                    or not grant['offered_at'] <= claim['claimed_at'] <= row.sent_at
                    or type(delivery) is not dict or set(delivery) != set(GRANT_FIELDS)
                    or delivery['clue_id'] != gift.id or delivery['event_id'] != row.delivery_event_id
                    or delivery['owner_uid'] != row.recipient_uid or delivery['origin'] != 'GIFT'
                    or delivery['account_id'] != value['recipient_room']['account_id']
                    or integer(delivery['sequence'], 1) < 1
                    or any(delivery[key] != item for key, item in binding(rules, identity).items() if key != 'schema')
                    or delivery['source_ref'] != gift.source_ref or delivery['offered_at'] != row.sent_at
                    or delivery['room_version_id'] != value['recipient_room']['id']
                    or not same_json_value(delivery['definition'], gift.definition())):
                raise bad()
            if sender is not None:
                live_grant = get(m.BuildingClueGrant, (sender.id, original.id))
                live_claim = get(m.BuildingClueClaim, (sender.id, original.id))
                if (live_grant is None or live_claim is None or not same_json_value(captured(live_grant, GRANT_FIELDS), grant)
                        or not same_json_value(captured(live_claim, CLAIM_FIELDS), claim)):
                    raise bad()
            if recipient is not None:
                live = get(m.BuildingClueGrant, (recipient.id, gift.id))
                if live is None or not same_json_value(captured(live, GRANT_FIELDS), delivery):
                    raise bad()
            _event(get, accounts, expected, row.sender_uid, row.event_id, SENT, row.sent_at, payload('SEND', value))
            # Delivery closure is checked here too, but its orphan set belongs to meeting.EVENTS.
            _event(get, accounts, set(), row.recipient_uid, row.delivery_event_id, DELIVERED, row.sent_at, delivery_payload(row))
            sequences[row.sender_uid] = row
            originals.add((row.sender_uid, original.id))
            deliveries.add((row.recipient_uid, gift.id))
        baseline_map = {row.uid: row for row in baselines}
        if len(baseline_map) != len(baselines):
            raise bad()
        ranks = {}
        for row in baselines:
            owner = accounts.get(row.uid)
            value = row.definition
            if (row.account_id != (owner.id if owner else None) or type(value) is not dict
                    or set(value) != set(binding(rules, identity)) | {'uid', 'claim_cut', 'observed_at', 'old_claims'}
                    or any(value[key] != item for key, item in binding(rules, identity).items())
                    or value['uid'] != row.uid or value['claim_cut'] != integer(row.claim_cut)
                    or value['observed_at'] != integer(row.observed_at) or type(value['old_claims']) is not list):
                raise bad()
            old_sequences = set()
            for claim in value['old_claims']:
                if (type(claim) is not dict or set(claim) != set(CLAIM_FIELDS) or claim['pool'] != 'RECEIVED'
                        or not 1 <= integer(claim['sequence'], 1) <= row.claim_cut
                        or integer(claim['claimed_at']) > row.observed_at or claim['sequence'] in old_sequences):
                    raise bad()
                old_sequences.add(claim['sequence'])
                key = row.uid, day(claim['claimed_at'])
                ranks[key] = ranks.get(key, 0) + 1
            _event(get, accounts, expected, row.uid, row.event_id, BASELINED, row.observed_at, payload('RECEIVE_BASELINE', value))
        last = {}
        for row in sorted(rewards, key=lambda value: (value.uid, value.claim_sequence)):
            baseline, owner = baseline_map.get(row.uid), accounts.get(row.uid)
            if baseline is None:
                raise bad()
            key = row.uid, day(integer(row.claimed_at))
            rank = ranks.get(key, 0) + 1
            if (row.account_id != (owner.id if owner else None) or type(row.rank) is not int or row.rank != rank
                    or row.day != key[1] or type(row.amount) is not int or row.amount != rules.receive_bonuses.get(rank, 0)
                    or integer(row.claim_sequence, 1) <= baseline.claim_cut
                    or row.claimed_at < max(baseline.observed_at, last.get(row.uid, 0))):
                raise bad()
            body = {**binding(rules, identity), **captured(row, ('uid', 'claim_sequence', 'clue_id', 'claimed_at', 'day', 'rank', 'amount')),
                'claim_event_id': row.definition.get('claim_event_id'), 'grant_event_id': row.definition.get('grant_event_id')}
            if not same_json_value(row.definition, body):
                raise bad()
            identifier(body['claim_event_id'])
            identifier(body['grant_event_id'])
            _event(get, accounts, expected, row.uid, row.event_id, REWARDED, row.claimed_at, payload('RECEIVE_REWARD', body))
            ranks[key], last[row.uid] = rank, row.claimed_at
        if expected != set(event_ids):
            raise bad()
    except (DomainError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise bad() from error


def state(ctx):
    ctx.session.flush()
    transfers = list(ctx.session.scalars(select(m.BuildingClueTransfer)))
    baselines = list(ctx.session.scalars(select(m.BuildingClueReceiveBaseline)))
    rewards = list(ctx.session.scalars(select(m.BuildingClueReceiveReward)))
    events = list(ctx.session.scalars(select(m.DomainEvent.id).where(m.DomainEvent.event_type.in_(EVENTS))))
    accounts = {row.uid: row for row in ctx.session.scalars(select(m.Account))}
    validate_all(ctx.data, transfers, baselines, rewards, accounts, ctx.session.get, events)
    uid = ctx.session.get(m.Account, ctx.account_id).uid
    return SimpleNamespace(outgoing=[row for row in transfers if row.sender_uid == uid],
        incoming=[row for row in transfers if row.recipient_uid == uid],
        baseline=next((row for row in baselines if row.uid == uid), None),
        rewards=[row for row in rewards if row.uid == uid])


def validate_account(base, gift_state):
    claims = sorted(base.claims.values(), key=lambda row: row.sequence)
    for row in gift_state.outgoing:
        if (row.claim_cut > len(claims) or row.board_cut > len(base.board.changes)
                or row.exchange_cut > len(base.exchange.records) or row.original_clue_id in base.exchange.consumed
                or claims[row.claim_cut - 1].claimed_at > row.sent_at
                or row.claim_cut < len(claims) and claims[row.claim_cut].claimed_at < row.sent_at):
            raise bad()
        if row.exchange_cut and base.exchange.records[row.exchange_cut - 1].started_at > row.sent_at:
            raise bad()
        if row.exchange_cut < len(base.exchange.records) and base.exchange.records[row.exchange_cut].started_at < row.sent_at:
            raise bad()
    baseline = gift_state.baseline
    rewards = {row.claim_sequence: row for row in gift_state.rewards}
    if baseline is None:
        if rewards:
            raise bad()
        return
    if baseline.claim_cut > len(claims):
        raise bad()
    old = [captured(row, CLAIM_FIELDS) for row in claims if row.pool == 'RECEIVED' and row.sequence <= baseline.claim_cut]
    if not same_json_value(baseline.definition['old_claims'], old):
        raise bad()
    eligible = {row.sequence: row for row in claims if row.pool == 'RECEIVED' and row.sequence > baseline.claim_cut}
    if set(eligible) != set(rewards):
        raise bad()
    for sequence, claim in eligible.items():
        reward, grant = rewards[sequence], base.grants[claim.clue_id]
        if (reward.clue_id != claim.clue_id or reward.claimed_at != claim.claimed_at
                or reward.definition['claim_event_id'] != claim.event_id or reward.definition['grant_event_id'] != grant.event_id):
            raise bad()


def send(ctx, friend_id, clue_id):
    from terralocal.server.domain import building_meeting as meeting
    from terralocal.server.domain import friend_relations

    grouped = friend_relations.validate(ctx)
    other = friend_relations._target(ctx, friend_id)
    friend_relations._time(ctx, ctx, other)
    for owner, peer in ((ctx, friend_id), (other, friend_relations._uid(ctx))):
        relation = ctx.session.get(m.Friend, (owner.account_id, peer))
        if relation is None or relation.synthetic:
            raise DomainError('BUILDING_CLUE_FRIEND_REQUIRED', '赠送需要双方真实本地好友关系', 403)
        friend_relations._initial(owner)
    grouped = friend_relations.validate(ctx)
    rules, identity, sender_room = meeting._room(ctx)
    _, _, recipient_room = meeting._room(other)
    source, target = meeting.history(ctx), meeting.history(other)
    if ctx.now < max(sender_room.completed_at, recipient_room.completed_at,
            source.at if source else 0, target.at if target else 0):
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '赠送时间早于已保存线索来源', 409)
    original = next((row for row in source.stock.own if row.id == clue_id), None) if source else None
    if original is None:
        raise DomainError('BUILDING_CLUE_NOT_SENDABLE', '只能赠送当前自有且未消费的线索', 409)
    if clue_id in source.board.values.values():
        raise DomainError('BUILDING_CLUE_ON_BOARD', '请先取回线索再赠送', 409)
    actor = ctx.session.get(m.Account, ctx.account_id).uid
    row = m.BuildingClueTransfer(id=str(uuid.uuid4()), sender_id=ctx.account_id, recipient_id=other.account_id,
        sender_uid=actor, recipient_uid=friend_id, sequence=len(source.gifts.outgoing) + 1,
        original_clue_id=clue_id, gift_clue_id='gift-' + str(uuid.uuid4()), sent_at=ctx.now,
        claim_cut=len(source.claims), board_cut=len(source.board.changes), exchange_cut=len(source.exchange.records),
        event_id=str(uuid.uuid4()), delivery_event_id=str(uuid.uuid4()))
    gift = Clue(rules, identity, row.gift_clue_id, original.record_id, 'GIFT', 'transfer:' + row.id,
        original.uid, '0001', ctx.profile.nickname, original.chars, ctx.now,
        ctx.now + rules.constants['expiredDays'] * 86400)
    grant = m.BuildingClueGrant(account_id=other.account_id, clue_id=gift.id,
        sequence=len(target.grants) + 1 if target else 1, owner_uid=friend_id, data_hash=rules.data_hash,
        catalog_hash=rules.hash, source_identity=identity, origin='GIFT', source_ref=gift.source_ref,
        room_version_id=recipient_room.id, offered_at=ctx.now, event_id=row.delivery_event_id, definition=gift.definition())
    row.definition = {**binding(rules, identity), **captured(row, TRANSFER_FIELDS),
        'original': original.definition(), 'gift': gift.definition(),
        'grant': captured(source.grants[clue_id], GRANT_FIELDS), 'claim': captured(source.claims[clue_id], CLAIM_FIELDS),
        'sender_room': captured(sender_room, ROOM_FIELDS), 'recipient_room': captured(recipient_room, ROOM_FIELDS),
        'friend_cuts': {uid: [value.id for value in grouped[uid]['rows']] for uid in (actor, friend_id)},
        'delivery': captured(grant, GRANT_FIELDS), 'amount': rules.constants['transferBonus']}
    ctx.session.add(row)
    ctx.session.add(m.DomainEvent(id=row.event_id, account_id=ctx.account_id, event_type=SENT,
        occurred_at=ctx.now, payload=payload('SEND', row.definition)))
    ctx.session.add(m.DomainEvent(id=row.delivery_event_id, account_id=other.account_id, event_type=DELIVERED,
        occurred_at=ctx.now, payload=delivery_payload(row)))
    ctx.session.flush()
    ctx.session.add(grant)
    ctx.change_item(rules.credit_item_id, row.definition['amount'])
    other.profile.revision += 1
    ctx.session.flush()
    meeting.history(ctx)
    meeting.history(other)
    from terralocal.server.domain.guide_missions import record

    record(ctx, ctx.session.get(m.DomainEvent, row.event_id))
    return {}


def require_send_event(ctx, event):
    from terralocal.server.domain import building_meeting as meeting

    current = meeting.history(ctx)
    saved = ctx.session.get(m.DomainEvent, event.id)
    if (current is None or saved is None or event.event_type != SENT or saved.event_type != SENT
            or event.account_id != ctx.account_id or saved.account_id != ctx.account_id
            or event.occurred_at != ctx.now or saved.occurred_at != event.occurred_at
            or not same_json_value(saved.payload, event.payload)
            or not any(row.event_id == event.id and row.sent_at == event.occurred_at for row in current.gifts.outgoing)):
        raise DomainError('BUILDING_CLUE_MISSION_SOURCE_INVALID', '赠送任务缺少当前账号的已保存转移来源', 503)


def sent_types(current, recipient_uid, at):
    """A saved day's delivery marker survives claiming and consuming its gift."""
    if current is None:
        return set()
    observed = max(at, current.at)
    rules = current.stock.rules
    return {rules.clue(row.definition['gift']['record_id']).type for row in current.gifts.outgoing
        if row.recipient_uid == recipient_uid and row.sent_at <= observed and day(row.sent_at) == day(observed)}


def before_receive(ctx, current):
    from terralocal.server.domain import building_meeting as meeting

    rules, identity = meeting.source(ctx.data)
    uid = ctx.session.get(m.Account, ctx.account_id).uid
    if ctx.session.get(m.BuildingClueReceiveBaseline, uid) is not None:
        return
    row = m.BuildingClueReceiveBaseline(uid=uid, account_id=ctx.account_id, claim_cut=len(current.claims), observed_at=ctx.now)
    row.definition = {**binding(rules, identity), 'uid': uid, 'claim_cut': row.claim_cut, 'observed_at': ctx.now,
        'old_claims': [captured(claim, CLAIM_FIELDS) for claim in sorted(current.claims.values(), key=lambda value: value.sequence)
            if claim.pool == 'RECEIVED']}
    row.event_id = meeting._emit(ctx, BASELINED, ctx.now, payload('RECEIVE_BASELINE', row.definition))
    ctx.session.add(row)
    ctx.session.flush()


def reward_received(ctx, current, claims):
    from terralocal.server.domain import building_meeting as meeting

    rules, identity = meeting.source(ctx.data)
    uid = ctx.session.get(m.Account, ctx.account_id).uid
    rank = sum(row.pool == 'RECEIVED' and day(row.claimed_at) == day(ctx.now) for row in current.claims.values())
    for claim in claims:
        rank += 1
        row = m.BuildingClueReceiveReward(uid=uid, claim_sequence=claim.sequence, account_id=ctx.account_id,
            clue_id=claim.clue_id, claimed_at=ctx.now, day=day(ctx.now), rank=rank,
            amount=rules.receive_bonuses.get(rank, 0))
        row.definition = {**binding(rules, identity), **captured(row,
            ('uid', 'claim_sequence', 'clue_id', 'claimed_at', 'day', 'rank', 'amount')),
            'claim_event_id': claim.event_id, 'grant_event_id': current.grants[claim.clue_id].event_id}
        ctx.change_item(rules.credit_item_id, row.amount)
        row.event_id = meeting._emit(ctx, REWARDED, ctx.now, payload('RECEIVE_REWARD', row.definition))
        ctx.session.add(row)
    ctx.session.flush()
