"""Replayable local social facts; account deletion never erases their identity."""

import copy
import uuid

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.friends import POLICY, rules
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

SCHEMA = 'local-friend-facts-v1'
CHANGE = 'LocalFriendRelationChanged'
SENT = 'LocalFriendRequestSent'
PROCESSED = 'LocalFriendRequestProcessed'
EVENTS = frozenset({CHANGE, SENT, PROCESSED})
KINDS = frozenset({'BASELINE', 'ACCEPT', 'DELETE', 'ALIAS', 'STARS'})
ROOM_FIELDS = ('id', 'uid', 'data_hash', 'slot_id', 'room_id', 'level', 'completed_at')


def bad():
    return DomainError('FRIEND_STATE_INVALID', '好友关系、申请或其来源记录无法验证，请保留存档', 503)


def uid(value):
    if type(value) is not str or not 1 <= len(value) <= 32 or value.strip() != value or '\x00' in value:
        raise bad()
    return value


def integer(value, low=0):
    if type(value) is not int or not low <= value < 2**63:
        raise bad()
    return value


def identifier(value):
    try:
        if type(value) is not str or str(uuid.UUID(value)) != value:
            raise bad()
    except (ValueError, AttributeError) as error:
        raise bad() from error
    return value


def relation(value):
    if type(value) is not dict or set(value) != {'synthetic', 'profile'} or type(value['synthetic']) is not bool:
        raise bad()
    profile = value['profile']
    if (type(profile) is not dict or type(profile.get('aliasName', '')) is not str
            or len(profile.get('aliasName', '')) > 64 or '\x00' in profile.get('aliasName', '')
            or type(profile.get('isStarFriend', False)) is not bool):
        raise bad()
    return copy.deepcopy(value)


def configured(data):
    try:
        result = rules(data)
    except (ValueError, KeyError, TypeError) as error:
        raise bad() from error
    if result is None:
        raise DomainError('FRIEND_RULES_UNAVAILABLE', '当前版本未导入完整好友规则', 503)
    return result


def request_definition(row):
    return {'id': row.id, 'sender_uid': row.sender_uid, 'recipient_uid': row.recipient_uid,
        'requested_at': row.requested_at, 'data_hash': row.data_hash, 'rules_hash': row.rules_hash,
        'origin': copy.deepcopy(row.definition['origin'])}


def request_payload(row):
    return {'value': 1, 'schema': SCHEMA, 'policy': POLICY, 'request': request_definition(row)}


def change_definition(row):
    return {'id': row.id, 'uid': row.uid, 'actor_uid': row.actor_uid, 'sequence': row.sequence,
        'occurred_at': row.occurred_at, 'kind': row.kind, 'data_hash': row.data_hash,
        'rules_hash': row.rules_hash, 'definition': copy.deepcopy(row.definition)}


def change_payload(row):
    return {'value': 1, 'schema': SCHEMA, 'policy': POLICY, 'change': change_definition(row)}


def _event(row, owner_uid, at, kind, expected, accounts, get):
    identifier(row.event_id)
    event = get(m.DomainEvent, row.event_id)
    owner = accounts.get(owner_uid)
    if owner is None:
        if event is not None:
            raise bad()
    elif (event is None or event.account_id != owner.id or event.event_type != kind
            or event.occurred_at != at or not same_json_value(event.payload, expected)):
        raise bad()


def validate_request(data, row, accounts, get):
    selected = configured(data)
    identifier(row.id)
    sender, recipient = accounts.get(uid(row.sender_uid)), accounts.get(uid(row.recipient_uid))
    if (row.sender_uid == row.recipient_uid or row.sender_id != (sender.id if sender else None)
            or row.recipient_id != (recipient.id if recipient else None)
            or row.data_hash != selected.data_hash or row.rules_hash != selected.hash
            or type(row.definition) is not dict or set(row.definition) != {'origin'}):
        raise bad()
    integer(row.requested_at)
    origin = row.definition['origin']
    if (type(origin) is not dict or set(origin) != {'afterBattle', 'originType', 'battleOrigin'}
            or any(type(origin[key]) is not int or not -(2**31) <= origin[key] < 2**31
                   for key in ('afterBattle', 'originType'))
            or origin['battleOrigin'] is not None and (type(origin['battleOrigin']) is not str
                or len(origin['battleOrigin']) > 128 or '\x00' in origin['battleOrigin'])):
        raise bad()
    _event(row, row.sender_uid, row.requested_at, SENT, request_payload(row), accounts, get)
    if row.state == 'PENDING':
        if any(value is not None for value in (row.resolved_at, row.resolver_uid, row.resolution_event_id)):
            raise bad()
        return
    if row.state not in {'ACCEPTED', 'REFUSED', 'SUPERSEDED'}:
        raise bad()
    integer(row.resolved_at)
    identifier(row.resolution_event_id)
    if row.resolved_at < row.requested_at:
        raise bad()
    resolver = row.sender_uid if row.state == 'SUPERSEDED' else row.recipient_uid
    if row.resolver_uid != resolver:
        raise bad()
    decision = get(m.DomainEvent, row.resolution_event_id)
    actor = accounts.get(resolver)
    if actor is None:
        if decision is not None:
            raise bad()
        return
    if (decision is None or decision.account_id != actor.id or decision.event_type != PROCESSED
            or decision.occurred_at != row.resolved_at or type(decision.payload) is not dict):
        raise bad()
    value = decision.payload
    if (set(value) != {'value', 'schema', 'policy', 'request_id', 'request_ids', 'decision', 'actor_uid', 'at', 'change_ids'}
            or value['value'] != 1 or type(value['value']) is not int or value['schema'] != SCHEMA
            or value['policy'] != POLICY or value['actor_uid'] != resolver or value['at'] != row.resolved_at
            or type(value['request_ids']) is not list or len(set(value['request_ids'])) != len(value['request_ids'])
            or row.id not in value['request_ids'] or len(value['request_ids']) not in {1, 2}
            or type(value['change_ids']) is not list or len(set(value['change_ids'])) != len(value['change_ids'])):
        raise bad()
    primary = get(m.LocalFriendRequest, identifier(value['request_id']))
    if (primary is None or primary.recipient_uid != resolver or primary.resolution_event_id != row.resolution_event_id
            or primary.resolved_at != row.resolved_at or primary.state not in {'ACCEPTED', 'REFUSED'}
            or value['decision'] != primary.state
            or (row.id != primary.id and (row.state != 'SUPERSEDED' or primary.state != 'ACCEPTED'
                or (row.sender_uid, row.recipient_uid) != (primary.recipient_uid, primary.sender_uid)))):
        raise bad()
    for ident in value['request_ids']:
        peer = get(m.LocalFriendRequest, identifier(ident))
        if peer is None or peer.resolution_event_id != row.resolution_event_id:
            raise bad()
    if primary.state == 'REFUSED':
        if value['request_ids'] != [primary.id] or value['change_ids']:
            raise bad()
    elif len(value['change_ids']) != 2:
        raise bad()
    else:
        changes = [get(m.FriendSocialChange, identifier(ident)) for ident in value['change_ids']]
        if (any(change is None or change.kind != 'ACCEPT' for change in changes)
                or {change.uid for change in changes} != {primary.sender_uid, primary.recipient_uid}
                or any(change.definition.get('request_id') != primary.id for change in changes)):
            raise bad()


def capacity_source(data, owner_uid, at, source, accounts, get):
    selected = configured(data)
    if type(source) is not dict or set(source) != {'limit', 'room'}:
        raise bad()
    total, room = selected.base_limit, source['room']
    if room is not None:
        if (type(room) is not dict or set(room) != set(ROOM_FIELDS) or room['uid'] != owner_uid
                or room['data_hash'] != selected.data_hash or room['room_id'] != 'MEETING'
                or integer(room['completed_at']) > at):
            raise bad()
        identifier(room['id'])
        integer(room['level'], 1)
        building = data.table('building_data')
        if room['slot_id'] != building['meetingSlotId']:
            raise bad()
        phases = building['meetingData']['phases']
        if room['level'] > len(phases):
            raise bad()
        total += integer(phases[room['level'] - 1]['friendSlotInc'])
        actual = get(m.BuildingRoomVersion, room['id'])
        if accounts.get(owner_uid) is not None:
            if actual is None or actual.state != 'COMPLETED' or any(getattr(actual, key) != room[key] for key in ROOM_FIELDS):
                raise bad()
    if type(source['limit']) is not int or source['limit'] != total:
        raise bad()
    return total


def validate(data, changes, requests, friends, accounts, get, event_ids):
    """Validate independent facts, their event closure and current projections."""
    if not changes and not requests:
        if event_ids:
            raise bad()
        return {}
    selected = configured(data)
    expected = set()
    pairs = {}
    for row in sorted(requests, key=lambda value: (value.requested_at, value.id)):
        validate_request(data, row, accounts, get)
        pair = row.sender_uid, row.recipient_uid
        if pair in pairs and row.requested_at - pairs[pair] < selected.cooldown:
            raise bad()
        pairs[pair] = row.requested_at
        expected.add(row.event_id)
        if row.resolution_event_id is not None:
            expected.add(row.resolution_event_id)
    grouped, groups = {}, {}
    for row in sorted(changes, key=lambda value: (value.uid, value.sequence)):
        identifier(row.id)
        uid(row.uid)
        uid(row.actor_uid)
        integer(row.sequence, 1)
        integer(row.occurred_at)
        account = accounts.get(row.uid)
        if (row.account_id != (account.id if account else None) or row.data_hash != selected.data_hash
                or row.rules_hash != selected.hash or row.kind not in KINDS or type(row.definition) is not dict):
            raise bad()
        history = grouped.setdefault(row.uid, {'state': {}, 'last_at': 0, 'rows': []})
        if row.sequence != len(history['rows']) + 1 or row.occurred_at < history['last_at']:
            raise bad()
        _event(row, row.uid, row.occurred_at, CHANGE, change_payload(row), accounts, get)
        expected.add(row.event_id)
        value = row.definition
        if row.kind == 'BASELINE':
            if row.sequence != 1 or row.actor_uid != row.uid or set(value) != {'friends'} or type(value['friends']) is not dict:
                raise bad()
            for peer_uid, body in value['friends'].items():
                if uid(peer_uid) == row.uid:
                    raise bad()
                history['state'][peer_uid] = relation(body)
        else:
            if row.sequence == 1 or set(value) != {'operation_id', 'participants', 'patches', 'request_id', 'capacity'}:
                raise bad()
            if row.kind != 'ACCEPT' and (value['request_id'] is not None or value['capacity'] is not None):
                raise bad()
            identifier(value['operation_id'])
            participants = value['participants']
            if (type(participants) is not list or len(participants) not in {1, 2}
                    or len(set(participants)) != len(participants) or row.uid not in participants
                    or row.actor_uid not in participants or type(value['patches']) is not list):
                raise bad()
            for person in participants:
                uid(person)
            group = groups.setdefault(value['operation_id'], [])
            group.append(row)
            patches, peers = value['patches'], set()
            before_count = len(history['state'])
            for patch in patches:
                if type(patch) is not dict or set(patch) != {'uid', 'before', 'after'}:
                    raise bad()
                peer_uid = uid(patch['uid'])
                if peer_uid == row.uid or peer_uid in peers or not same_json_value(history['state'].get(peer_uid), patch['before']):
                    raise bad()
                peers.add(peer_uid)
                before = relation(patch['before']) if patch['before'] is not None else None
                after = relation(patch['after']) if patch['after'] is not None else None
                if row.kind == 'ACCEPT':
                    request = get(m.LocalFriendRequest, identifier(value['request_id']))
                    if (request is None or request.state != 'ACCEPTED' or request.resolved_at != row.occurred_at
                            or request.resolver_uid != row.actor_uid or set(participants) != {request.sender_uid, request.recipient_uid}
                            or peer_uid not in participants or before is not None
                            or after != {'synthetic': False, 'profile': {'aliasName': '', 'isStarFriend': False}}
                            or before_count >= capacity_source(data, row.uid, row.occurred_at, value['capacity'], accounts, get)):
                        raise bad()
                elif value['request_id'] is not None or value['capacity'] is not None:
                    raise bad()
                elif row.kind == 'DELETE':
                    if (after is not None or row.actor_uid == row.uid and before is None
                            or len(participants) == 2 and peer_uid not in participants
                            or len(participants) == 1 and peer_uid in accounts):
                        raise bad()
                elif row.kind in {'ALIAS', 'STARS'}:
                    if row.actor_uid != row.uid or participants != [row.uid] or before is None or after is None:
                        raise bad()
                    key = 'aliasName' if row.kind == 'ALIAS' else 'isStarFriend'
                    old, new = copy.deepcopy(before), copy.deepcopy(after)
                    old['profile'].pop(key, None)
                    new['profile'].pop(key, None)
                    if not same_json_value(old, new):
                        raise bad()
                if after is None:
                    history['state'].pop(peer_uid, None)
                else:
                    history['state'][peer_uid] = after
            if row.kind in {'ACCEPT', 'DELETE', 'ALIAS'} and len(patches) != 1:
                raise bad()
            if row.kind == 'STARS' and sum(body['profile'].get('isStarFriend', False) for body in history['state'].values()) > selected.star_limit:
                raise bad()
        history['rows'].append(row)
        history['last_at'] = row.occurred_at
    for values in groups.values():
        first = values[0]
        if ({row.uid for row in values} != set(first.definition['participants'])
                or len(values) != len(first.definition['participants'])
                or any(row.kind != first.kind or row.actor_uid != first.actor_uid or row.occurred_at != first.occurred_at
                    or row.definition['participants'] != first.definition['participants'] for row in values)):
            raise bad()
    for row in requests:
        if (row.sender_uid not in grouped or row.recipient_uid not in grouped
                or grouped[row.sender_uid]['rows'][0].occurred_at > row.requested_at
                or grouped[row.recipient_uid]['rows'][0].occurred_at > row.requested_at):
            raise bad()
        if row.state == 'ACCEPTED':
            linked = [change for change in changes if change.kind == 'ACCEPT' and change.definition['request_id'] == row.id]
            if (len(linked) != 2 or len({change.definition['operation_id'] for change in linked}) != 1
                    or {change.uid for change in linked} != {row.sender_uid, row.recipient_uid}):
                raise bad()
            event = get(m.DomainEvent, row.resolution_event_id)
            if event is not None and {change.id for change in linked} != set(event.payload['change_ids']):
                raise bad()
    for owner_uid, history in grouped.items():
        actual = friends.get(owner_uid, {}) if owner_uid in accounts else history['state']
        if not same_json_value(actual, history['state']):
            raise bad()
    actual_events = {ident for ident in expected if get(m.DomainEvent, ident) is not None}
    if actual_events != set(event_ids):
        raise bad()
    return grouped
