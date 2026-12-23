"""Original grants exercise pool, source, capacity and atomic claim invariants."""
import copy
import json
from dataclasses import FrozenInstanceError

import pytest
from test_building_meeting_catalog import rules

from terralocal.server.domain.building_meeting_inventory import Clue, ClueCharacter, Stock
from terralocal.server.domain.errors import DomainError

IDENTITY = 'authored-meeting-source-v1'


def clue(source, ident='clue-a', **changes):
    values = {'rules': source, 'source_identity': IDENTITY, 'id': ident, 'record_id': 'AUTH_A2',
        'origin': 'DAILY', 'source_ref': 'authored-grant-' + ident, 'uid': 123, 'nick_num': '0042',
        'name': 'Authored doctor', 'chars': (ClueCharacter('authored_operator', 13, 1),), 'created_at': 100}
    values.update(changes)
    if values['origin'] == 'GIFT' and 'expires_at' not in values:
        values['expires_at'] = 500
    return Clue(**values)


def populated(source):
    return Stock(source, IDENTITY,
        own=(clue(source, 'own-a', origin='SEARCH'), clue(source, 'own-b', origin='SEARCH')),
        received=(clue(source, 'received-a', origin='GIFT'),),
        waiting=(clue(source, 'waiting-a', origin='GIFT'),),
        daily=clue(source, 'daily-a'), search=clue(source, 'search-a', origin='SEARCH'))


def test_wire_uses_the_declared_record_number_and_integer_uid():
    source = rules()
    item = clue(source)
    wire = item.wire()
    assert source.types['AUTH_A'] == 1 and item.number == wire['number'] == 2
    assert set(wire) == {'id', 'type', 'number', 'uid', 'nickNum', 'name', 'chars', 'inUse', 'ts'}
    assert type(wire['uid']) is int and wire['uid'] == 123 and wire['inUse'] == 0
    assert wire['chars'] == [{'charId': 'authored_operator', 'level': 13, 'evolvePhase': 1}]


def test_input_characters_and_returned_objects_cannot_change_the_grant_or_stock():
    source = rules()
    characters = [ClueCharacter('authored_operator', 13, 1)]
    item = clue(source, chars=characters)
    stock = Stock(source, IDENTITY).offer(item)
    expected = stock.definition()
    characters.clear()
    item.wire()['chars'][0]['level'] = 99
    stock.definition()['daily']['uid'] = 0
    with pytest.raises(FrozenInstanceError):
        item.uid = 0
    with pytest.raises(FrozenInstanceError):
        stock.daily = None
    with pytest.raises(FrozenInstanceError):
        item.chars[0].level = 99
    assert stock.definition() == expected


@pytest.mark.parametrize('changes', [
    {'uid': True}, {'uid': '123'}, {'uid': -1}, {'uid': 2**31},
    {'source_identity': ''}, {'source_ref': ''}, {'id': ''}, {'id': 'a' * 129},
    {'origin': 'UNDECLARED'}, {'origin': True}, {'name': 'bad\x00name'}, {'nick_num': None},
    {'created_at': True}, {'created_at': -1}, {'created_at': 2**63},
    {'expires_at': 501}, {'origin': 'GIFT', 'expires_at': None},
    {'origin': 'GIFT', 'expires_at': True}, {'origin': 'GIFT', 'expires_at': 100},
    {'chars': [{}]}, {'chars': [ClueCharacter('authored_operator', 1, 0)] * 2},
    {'chars': [ClueCharacter('authored_a', 1, 0), ClueCharacter('authored_b', 1, 0),
               ClueCharacter('authored_c', 1, 0)]},
], ids=['bool-uid', 'string-uid', 'negative-uid', 'overflow-uid', 'empty-source', 'empty-grant',
    'empty-id', 'long-id', 'unknown-origin', 'bool-origin', 'null-name', 'null-nickname',
    'bool-time', 'negative-time', 'overflow-time', 'self-expiry', 'missing-gift-expiry',
    'bool-gift-expiry', 'invalid-gift-expiry', 'untyped-character', 'duplicate-character', 'too-many-characters'])
def test_invalid_grants_never_enter_a_stock(changes):
    with pytest.raises(ValueError):
        clue(rules(), **changes)


def test_unknown_record_is_not_replaced_by_a_default_clue():
    with pytest.raises(DomainError) as failure:
        clue(rules(), record_id='UNKNOWN_RECORD')
    assert failure.value.code == 'BUILDING_MEETING_CLUE_UNKNOWN'


def test_daily_and_search_claims_preserve_their_unique_source_and_never_issue_a_second_copy():
    source = rules()
    initial = Stock(source, IDENTITY)
    daily = clue(source, 'daily')
    offered = initial.offer(daily).offer(clue(source, 'search', origin='SEARCH'))
    claimed = offered.claim_daily(100).claim_search(101)
    assert initial.own == () and initial.daily is None
    assert offered.own == () and offered.daily is daily
    assert claimed.daily is claimed.search is None
    assert [(item.id, item.origin) for item in claimed.own] == [('daily', 'DAILY'), ('search', 'SEARCH')]
    assert claimed.own[0] is daily
    for action in (claimed.claim_daily, claimed.claim_search):
        with pytest.raises(DomainError) as failure:
            action(102)
        assert failure.value.code == 'BUILDING_MEETING_CLUE_NOT_READY'
    with pytest.raises(ValueError):
        claimed.offer(daily)
    with pytest.raises(ValueError):
        claimed.offer(clue(source, 'another-id', source_ref=daily.source_ref))


def test_full_stock_retains_both_pending_clues_and_does_not_clamp_or_silently_succeed():
    source = rules()
    stock = Stock(source, IDENTITY, own=tuple(clue(source, 'own-' + str(i), origin='SEARCH')
        for i in range(source.inventory_limit))).offer(clue(source, 'daily')).offer(
            clue(source, 'search', origin='SEARCH'))
    before = stock.definition()
    for action in (stock.claim_daily, stock.claim_search):
        with pytest.raises(DomainError) as failure:
            action(100)
        assert failure.value.code == 'BUILDING_MEETING_STOCK_FULL'
        assert stock.definition() == before


def test_pending_sources_are_not_overwritten_and_future_grants_cannot_be_claimed():
    source = rules()
    stock = Stock(source, IDENTITY).offer(clue(source, 'daily', created_at=200))
    with pytest.raises(DomainError) as failure:
        stock.offer(clue(source, 'second-daily'))
    assert failure.value.code == 'BUILDING_MEETING_PENDING_CLUE'
    with pytest.raises(DomainError) as failure:
        stock.claim_daily(199)
    assert failure.value.code == 'BUILDING_MEETING_CLUE_NOT_READY'
    assert stock.claim_daily(200).own[0].id == 'daily'


def test_gift_claims_move_only_selected_waiting_instances_to_the_separate_received_pool():
    source = rules()
    stock = Stock(source, IDENTITY, own=tuple(clue(source, 'own-' + str(i), origin='SEARCH')
        for i in range(source.inventory_limit)))
    for ident in ('gift-a', 'gift-b', 'gift-c'):
        stock = stock.offer(clue(source, ident, origin='GIFT'))
    result = stock.claim_gifts(['gift-c', 'gift-a'], 100)
    assert result.own == stock.own and len(result.own) == source.inventory_limit
    assert [item.id for item in result.received] == ['gift-a', 'gift-c']
    assert [item.id for item in result.waiting] == ['gift-b']
    assert result.received[0].source_ref == 'authored-grant-gift-a'
    with pytest.raises(DomainError) as failure:
        result.claim_gifts(['gift-a'], 101)
    assert failure.value.code == 'BUILDING_MEETING_CLUE_NOT_WAITING'


@pytest.mark.parametrize('selection', [[], ['gift-a', 'gift-a'], ['gift-a', 'unknown'],
    ['gift-a', 'owned'], ['gift-a', True], 'gift-a', None])
def test_invalid_or_mixed_gift_selection_is_atomic(selection):
    source = rules()
    stock = Stock(source, IDENTITY, own=(clue(source, 'owned'),)).offer(clue(source, 'gift-a', origin='GIFT'))
    expected = stock.definition()
    with pytest.raises(DomainError):
        stock.claim_gifts(selection, 100)
    assert stock.definition() == expected


@pytest.mark.parametrize('at, created_at, expires_at, code', [
    (100, 101, 500, 'BUILDING_MEETING_CLUE_NOT_READY'),
    (200, 100, 200, 'BUILDING_MEETING_CLUE_EXPIRED'),
    (201, 100, 200, 'BUILDING_MEETING_CLUE_EXPIRED')])
def test_one_future_or_expired_gift_rejects_the_whole_selected_batch(at, created_at, expires_at, code):
    source = rules()
    stock = Stock(source, IDENTITY).offer(clue(source, 'valid', origin='GIFT')).offer(
        clue(source, 'invalid', origin='GIFT', created_at=created_at, expires_at=expires_at))
    expected = stock.definition()
    with pytest.raises(DomainError) as failure:
        stock.claim_gifts(['valid', 'invalid'], at)
    assert failure.value.code == code and stock.definition() == expected


def test_json_round_trip_keeps_pending_claimed_sources_and_rejects_another_source_identity():
    source = rules()
    stock = populated(source)
    snapshot = json.loads(json.dumps(stock.definition()))
    restored = Stock.restore(source, IDENTITY, snapshot)
    assert restored.definition() == stock.definition()
    assert restored.claim_daily(100).own[-1].source_ref == 'authored-grant-daily-a'
    assert restored.claim_gifts(['waiting-a'], 100).received[-1].id == 'waiting-a'
    with pytest.raises(ValueError):
        Stock.restore(source, 'another-source', snapshot)
    with pytest.raises(ValueError):
        Stock(source, 'another-source').offer(stock.daily)


@pytest.mark.parametrize('damage', ['schema', 'base', 'catalog', 'source', 'extra', 'group-shape',
    'mixed-pool', 'duplicate-id', 'duplicate-source', 'unknown-record', 'character-fields', 'bool-uid',
    'instance-source', 'derived-field', 'pending-origin', 'over-capacity', 'gift-expiry'])
def test_invalid_saved_source_or_pool_is_rejected_without_rewriting_it(damage):
    source = rules()
    value = populated(source).definition()
    if damage in {'schema', 'base', 'catalog', 'source'}:
        key = {'schema': 'schema', 'base': 'data_hash', 'catalog': 'catalog_hash', 'source': 'source_identity'}[damage]
        value[key] = 'wrong-source'
    elif damage == 'extra':
        value['default_success'] = True
    elif damage == 'group-shape':
        value['own'] = {}
    elif damage == 'mixed-pool':
        value['received'].append(value['own'].pop())
    elif damage == 'duplicate-id':
        value['daily']['id'] = value['own'][0]['id']
    elif damage == 'duplicate-source':
        value['own'][1]['source_ref'] = value['own'][0]['source_ref']
    elif damage == 'unknown-record':
        value['own'][0]['record_id'] = 'UNKNOWN_RECORD'
    elif damage == 'character-fields':
        value['own'][0]['chars'][0]['skin'] = 'not-in-this-declaration'
    elif damage == 'bool-uid':
        value['own'][0]['uid'] = True
    elif damage == 'instance-source':
        value['own'][0]['source_identity'] = 'another-source'
    elif damage == 'derived-field':
        value['own'][0]['type'] = 'invented-type'
    elif damage == 'pending-origin':
        value['daily']['origin'] = 'SEARCH'
    elif damage == 'over-capacity':
        value['own'].extend([clue(source, 'extra-a', origin='SEARCH').definition(),
                             clue(source, 'extra-b', origin='SEARCH').definition()])
    else:
        value['waiting'][0]['expires_at'] = None
    expected = copy.deepcopy(value)
    with pytest.raises(ValueError):
        Stock.restore(source, IDENTITY, value)
    assert value == expected
