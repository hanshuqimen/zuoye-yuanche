"""Exchange participation eligibility, permanent deduplication and day boundaries."""
import copy

import pytest
from meeting_fixture import tables

from terralocal.server.domain import building_visit_rules as visits
from terralocal.server.domain.building_meeting_exchange import SCHEMA as EXCHANGE_SCHEMA
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_meeting import MeetingRules


def ident(number):
    return f'00000000-0000-4000-8000-{number:012d}'


@pytest.fixture
def rules():
    value = tables()
    return MeetingRules(value['building_data'], value['clue_data'], value['item_table']['items'], data_hash='authored-visit-data')


def public(uid):
    return {'uid': uid, 'nickName': 'Authored visitor ' + uid, 'nickNumber': '0001', 'level': 2,
        'avatar': {'type': 'DEFAULT', 'id': '0'}, 'secretary': 'char_synthetic',
        'secretarySkinId': 'char_synthetic#1', 'secretarySkinSp': False}


def candidate(rules, host='10000002', *, visitor='10000001', exchange=1, started_at=100):
    shared = None if exchange is None else {'value': 1, 'schema': EXCHANGE_SCHEMA, 'id': ident(exchange),
        'sequence': 1, 'owner_uid': host, 'data_hash': rules.data_hash, 'catalog_hash': rules.hash,
        'source_identity': 'authored-visit-source', 'room_version_id': ident(500), 'started_at': started_at,
        'ends_at': started_at + rules.constants['communicationDuration'], 'claim_cut': 2, 'board_cut': 2,
        'clues': {kind: 'owned-' + kind for kind in rules.types}, 'credit_id': rules.credit_item_id,
        'credit_amount': rules.constants['initiatorBonus']}
    return {'schema': visits.SCHEMA, 'policy': copy.deepcopy(visits.POLICY), 'data_hash': rules.data_hash,
        'catalog_hash': rules.hash, 'source_identity': 'authored-visit-source', 'visitor': public(visitor),
        'host': public(host), 'friend': True,
        'base': {'id': ident(400), 'uid': host, 'data_hash': rules.data_hash, 'slot_id': 'central',
            'room_id': 'CONTROL', 'level': 3, 'completed_at': 0}, 'exchange': shared}


def append(rules, previous, source, at):
    return visits.append(rules, 'authored-visit-source', previous, source, at)


def test_active_exchange_pays_the_matched_amount_once_without_changing_the_inputs(rules):
    source = candidate(rules)
    before = copy.deepcopy(source)
    first = append(rules, [], source, 100)
    assert first['amount'] == 8 and first['rewarded_exchange_id'] == ident(1)
    second = append(rules, [first], source, 101)
    assert second['amount'] == 0 and second['rewarded_exchange_id'] is None
    assert source == before and len(visits.replay(rules, 'authored-visit-source', [first, second])['10000001']) == 2
    source['host']['avatar']['id'] = 'changed'
    assert first['source']['host']['avatar']['id'] == '0'


def test_ordinary_or_expired_visits_are_recorded_without_spending_a_reward_slot(rules):
    plain = append(rules, [], candidate(rules, exchange=None), 100)
    source = candidate(rules)
    expired = append(rules, [plain], source, source['exchange']['ends_at'])
    assert plain['amount'] == expired['amount'] == 0
    later = candidate(rules, exchange=2, started_at=expired['visited_at'])
    active = append(rules, [plain, expired], later, expired['visited_at'])
    assert active['amount'] == 8 and active['rewarded_exchange_id'] == ident(2)


def test_an_ordinary_visit_before_an_exchange_does_not_block_a_later_participation(rules):
    first = append(rules, [], candidate(rules, exchange=None), 99)
    second = append(rules, [first], candidate(rules), 100)
    assert first['amount'] == 0 and second['amount'] == 8


def test_same_exchange_is_not_paid_again_when_the_cn_day_changes(rules):
    boundary = 2 * 86400 - 4 * 3600
    source = candidate(rules, started_at=boundary - 10)
    first = append(rules, [], source, boundary - 1)
    second = append(rules, [first], source, boundary)
    assert visits.day(first['visited_at']) + 1 == visits.day(second['visited_at'])
    assert first['amount'] == 8 and second['amount'] == 0


def test_unpaid_eleventh_exchange_can_be_claimed_after_reset_if_it_remains_active(rules):
    boundary = 2 * 86400 - 4 * 3600
    saved = []
    for number in range(1, 12):
        saved.append(append(rules, saved, candidate(rules, str(10000000 + number + 1),
            exchange=number, started_at=boundary - 10), boundary - 1))
    assert [row['amount'] for row in saved] == [8] * 10 + [0]
    source = saved[-1]['source']
    after = append(rules, saved, source, boundary)
    assert after['amount'] == 8 and after['rewarded_exchange_id'] == source['exchange']['id']


def test_day_limit_is_per_visitor_and_does_not_charge_the_host(rules):
    saved = []
    for number in range(1, 11):
        saved.append(append(rules, saved, candidate(rules, str(10000010 + number), exchange=number), 100))
    other = candidate(rules, '10000030', visitor='10000040', exchange=30)
    row = append(rules, saved, other, 100)
    assert row['sequence'] == 1 and row['amount'] == 8
    assert visits.totals([*saved, row]) == {'10000001': 10, '10000040': 1}


def test_zero_amount_configuration_still_consumes_the_per_exchange_opportunity():
    values = tables()
    values['clue_data']['participantsBonus'] = 0
    rules = MeetingRules(values['building_data'], values['clue_data'], values['item_table']['items'], data_hash='zero-visit-data')
    source = candidate(rules)
    first = append(rules, [], source, 100)
    second = append(rules, [first], source, 101)
    assert first['amount'] == second['amount'] == 0
    assert first['rewarded_exchange_id'] == ident(1) and second['rewarded_exchange_id'] is None


@pytest.mark.parametrize('damage', ['identity', 'self', 'nonfriend', 'profile', 'avatar', 'flag', 'base',
    'exchange-owner', 'exchange-deadline', 'exchange-clues', 'exchange-credit', 'future'])
def test_unbound_or_malformed_sources_never_create_a_visit(rules, damage):
    source = candidate(rules)
    if damage == 'identity':
        source['source_identity'] = 'different-source'
    elif damage == 'self':
        source['host']['uid'] = source['visitor']['uid']
    elif damage == 'nonfriend':
        source['friend'] = 1
    elif damage == 'profile':
        source['visitor']['level'] = True
    elif damage == 'avatar':
        source['host']['avatar']['unknown'] = 'field'
    elif damage == 'flag':
        source['host']['secretarySkinSp'] = 0
    elif damage == 'base':
        source['base']['uid'] = 'different-owner'
    elif damage == 'exchange-owner':
        source['exchange']['owner_uid'] = 'different-owner'
    elif damage == 'exchange-deadline':
        source['exchange']['ends_at'] += 1
    elif damage == 'exchange-clues':
        source['exchange']['clues'].pop(next(iter(rules.types)))
    elif damage == 'exchange-credit':
        source['exchange']['credit_amount'] = True
    else:
        source['exchange']['started_at'] = 101
        source['exchange']['ends_at'] = 101 + rules.constants['communicationDuration']
    with pytest.raises(DomainError):
        append(rules, [], source, 100)


@pytest.mark.parametrize('damage', ['sequence', 'time', 'amount', 'duplicate', 'missing-reward'])
def test_changed_history_cannot_reset_an_opportunity_or_fabricate_credit(rules, damage):
    source = candidate(rules)
    first = append(rules, [], source, 100)
    second = append(rules, [first], source, 101)
    saved = copy.deepcopy([first, second])
    if damage == 'sequence':
        saved[1]['sequence'] = 3
    elif damage == 'time':
        saved[1]['visited_at'] = 99
    elif damage == 'amount':
        saved[0]['amount'] += 1
    elif damage == 'duplicate':
        saved[1]['amount'] = 8
        saved[1]['rewarded_exchange_id'] = ident(1)
    else:
        saved[0]['amount'], saved[0]['rewarded_exchange_id'] = 0, None
    with pytest.raises(DomainError):
        visits.replay(rules, 'authored-visit-source', saved)


def test_clock_rewind_is_rejected_without_modifying_the_past(rules):
    source = candidate(rules)
    first = append(rules, [], source, 101)
    frozen = copy.deepcopy(first)
    with pytest.raises(DomainError, match='更晚时间'):
        append(rules, [first], source, 100)
    assert first == frozen
