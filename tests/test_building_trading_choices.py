"""Local standard-library choice state: reproducibility and bounded safe codecs."""
import copy
from dataclasses import replace

import pytest

from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain.errors import DomainError


def test_peeking_and_zero_consumption_do_not_change_choices_and_segments_match():
    first = choices.create('01' * 32)
    expected = choices.peek(first, 8)
    assert expected == choices.peek(first, 8) and first.draws == 0
    middle = choices.consume(first, 3)
    assert choices.peek(middle, 5) == expected[3:]
    assert choices.consume(middle, 5) == choices.consume(first, 8)
    assert choices.consume(first, 0) == first
    assert all(0 <= value < 100 for value in expected)


def test_structural_round_trip_preserves_future_choices_without_pickle():
    state = choices.consume(choices.create('02' * 32), 17)
    raw = choices.pack(state)
    restored = choices.unpack(copy.deepcopy(raw))
    assert restored == state and choices.peek(restored, 10) == choices.peek(state, 10)
    assert len(raw['payload']) == choices.PAYLOAD_CHARACTERS


@pytest.mark.parametrize('seed', [None, 1, True, '', '00', 'Z' * 64, 'A' * 64])
def test_seed_must_be_explicit_canonical_local_provenance(seed):
    with pytest.raises(DomainError):
        choices.create(seed)


@pytest.mark.parametrize('damage', ['schema', 'length', 'alphabet', 'count-bool', 'count-negative', 'extra'])
def test_malformed_state_is_rejected(damage):
    raw = choices.pack(choices.create('03' * 32))
    if damage == 'schema':
        raw['schema'] = 'unknown'
    elif damage == 'length':
        raw['payload'] = raw['payload'][:-1]
    elif damage == 'alphabet':
        raw['payload'] = '!' + raw['payload'][1:]
    elif damage == 'count-bool':
        raw['draws'] = True
    elif damage == 'count-negative':
        raw['draws'] = -1
    else:
        raw['unsafe'] = 'ignored-fields-are-not-accepted'
    with pytest.raises(DomainError):
        choices.unpack(raw)


def test_invalid_state_preview_limit_and_counter_exhaustion_fail_explicitly():
    initial = choices.create('04' * 32)
    for count in (True, -1, choices.MAX_PREVIEW + 1):
        with pytest.raises(DomainError):
            choices.peek(initial, count)
    with pytest.raises(DomainError):
        choices.peek(None, 1)
    exhausted = replace(initial, draws=choices.MAX_COUNT)
    assert choices.peek(exhausted, 0) == ()
    with pytest.raises(DomainError):
        choices.consume(exhausted, 1)
