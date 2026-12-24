"""Version-bound visit facts and replayable participation credit eligibility.

Ten rewards per CN day is an explicit published-rule compatibility policy.
The amount comes from the matched clue table, not the room's visitor count.
"""
import copy
import uuid
from collections import Counter

from terralocal.server.domain.building_meeting_exchange import SCHEMA as EXCHANGE_SCHEMA
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = 'building-visit-facts-v1'
POLICY = {'id': 'cn-exchange-participation-per-exchange-daily-ten-v1', 'daily_limit': 10,
    'reset_utc_offset_seconds': 4 * 3600, 'basis': 'published-rule-compatible-native-pending'}
PROFILE_FIELDS = {'uid', 'nickName', 'nickNumber', 'level', 'avatar', 'secretary', 'secretarySkinId', 'secretarySkinSp'}
EXCHANGE_FIELDS = {'value', 'schema', 'id', 'sequence', 'owner_uid', 'data_hash', 'catalog_hash', 'source_identity',
    'room_version_id', 'started_at', 'ends_at', 'claim_cut', 'board_cut', 'clues', 'credit_id', 'credit_amount'}


def bad():
    return DomainError('BUILDING_VISIT_SOURCE_INVALID', '访问身份、交流来源或参与奖励记录不匹配', 503)


def integer(value, minimum=0, maximum=MAX_TIMESTAMP):
    if type(value) is not int or not minimum <= value <= maximum:
        raise bad()
    return value


def text(value, maximum=128, *, empty=False):
    if type(value) is not str or not (0 if empty else 1) <= len(value) <= maximum or '\x00' in value:
        raise bad()
    return value


def identifier(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise bad()
    return value


def profile(value):
    if type(value) is not dict or set(value) != PROFILE_FIELDS:
        raise bad()
    for field, size in [('uid', 32), ('nickName', 64), ('nickNumber', 32), ('secretary', 128), ('secretarySkinId', 128)]:
        text(value[field], size)
    integer(value['level'], 1, 1000)
    if type(value['secretarySkinSp']) is not bool or type(value['avatar']) is not dict or set(value['avatar']) != {'type', 'id'}:
        raise bad()
    text(value['avatar']['type'], 32)
    text(value['avatar']['id'], 128)
    return value


def source(rules, identity, value, at):
    try:
        keys = {'schema', 'policy', 'data_hash', 'catalog_hash', 'source_identity', 'visitor', 'host', 'base', 'exchange', 'friend'}
        if (type(value) is not dict or set(value) != keys or value['schema'] != SCHEMA
                or not same_json_value(value['policy'], POLICY) or value['data_hash'] != rules.data_hash
                or value['catalog_hash'] != rules.hash or value['source_identity'] != identity or value['friend'] is not True):
            raise bad()
        visitor, host = profile(value['visitor']), profile(value['host'])
        if visitor['uid'] == host['uid']:
            raise bad()
        base = value['base']
        if (type(base) is not dict or set(base) != {'id', 'uid', 'data_hash', 'slot_id', 'room_id', 'level', 'completed_at'}
                or base['uid'] != host['uid'] or base['data_hash'] != rules.data_hash or base['room_id'] != 'CONTROL'
                or integer(base['completed_at']) > at):
            raise bad()
        identifier(base['id'])
        text(base['slot_id'], 96)
        integer(base['level'], 1, 128)  # Transport bound; the durable adapter validates the exact room phase.
        shared = value['exchange']
        if shared is not None:
            if (type(shared) is not dict or set(shared) != EXCHANGE_FIELDS or type(shared['value']) is not int
                    or shared['value'] != 1 or shared['schema'] != EXCHANGE_SCHEMA or shared['owner_uid'] != host['uid']
                    or shared['data_hash'] != rules.data_hash or shared['catalog_hash'] != rules.hash
                    or shared['source_identity'] != identity or shared['credit_id'] != rules.credit_item_id
                    or type(shared['credit_amount']) is not int or shared['credit_amount'] != rules.constants['initiatorBonus']
                    or integer(shared['started_at']) > at
                    or integer(shared['ends_at']) != shared['started_at'] + rules.constants['communicationDuration']
                    or type(shared['clues']) is not dict or set(shared['clues']) != set(rules.types)
                    or len(set(shared['clues'].values())) != len(rules.types)):
                raise bad()
            for field in ('id', 'room_version_id'):
                identifier(shared[field])
            for field in ('sequence', 'claim_cut', 'board_cut'):
                integer(shared[field], 1)
            for ident in shared['clues'].values():
                text(ident, 128)
        return value
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise bad() from error


def day(at):
    return (integer(at) + POLICY['reset_utc_offset_seconds']) // 86400


def award(rules, at, candidate, previous):
    shared = candidate['exchange']
    if shared is None or not shared['started_at'] <= at < shared['ends_at']:
        return None, 0
    claimed = {row['rewarded_exchange_id'] for row in previous if row['rewarded_exchange_id'] is not None}
    if shared['id'] in claimed:
        return None, 0
    count = sum(row['rewarded_exchange_id'] is not None and day(row['visited_at']) == day(at) for row in previous)
    if count >= POLICY['daily_limit']:
        return None, 0
    return shared['id'], rules.constants['participantsBonus']


def replay(rules, identity, records):
    """Recheck exact choices, including zero-value rewards and permanent exchange deduplication."""
    try:
        grouped, seen = {}, set()
        for row in sorted(records, key=lambda value: (value['source']['visitor']['uid'], value['sequence'])):
            if type(row) is not dict or set(row) != {'id', 'sequence', 'visited_at', 'amount', 'rewarded_exchange_id', 'source'}:
                raise bad()
            ident, at = identifier(row['id']), integer(row['visited_at'])
            candidate = source(rules, identity, row['source'], at)
            earlier = grouped.setdefault(candidate['visitor']['uid'], [])
            if (ident in seen or integer(row['sequence'], 1) != len(earlier) + 1
                    or earlier and at < earlier[-1]['visited_at']):
                raise bad()
            expected_id, amount = award(rules, at, candidate, earlier)
            if (row['rewarded_exchange_id'] != expected_id or type(row['amount']) is not int or row['amount'] != amount):
                raise bad()
            earlier.append(copy.deepcopy(row))
            seen.add(ident)
        return grouped
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as error:
        raise bad() from error


def append(rules, identity, records, candidate, at, *, ident=None):
    at = integer(at)
    source(rules, identity, candidate, at)
    groups = replay(rules, identity, records)
    previous = groups.get(candidate['visitor']['uid'], [])
    if previous and at < previous[-1]['visited_at']:
        raise DomainError('BUILDING_VISIT_CLOCK_REWOUND', '访问来源已观察到更晚时间', 409)
    exchange_id, amount = award(rules, at, candidate, previous)
    result = {'id': str(uuid.uuid4()) if ident is None else identifier(ident), 'sequence': len(previous) + 1,
        'visited_at': at, 'amount': amount, 'rewarded_exchange_id': exchange_id, 'source': copy.deepcopy(candidate)}
    replay(rules, identity, [*records, result])
    return result


def totals(records):
    return Counter(row['source']['visitor']['uid'] for row in records if row['rewarded_exchange_id'] is not None)
