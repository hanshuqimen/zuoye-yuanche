import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from threading import Barrier
from types import SimpleNamespace

import pytest

from terralocal.server.domain import building_zero_normalization as zero
from terralocal.server.domain.validation_memo import _state_key


def point():
    frame = {'rooms': {'dorm': {'kind': 'DORMITORY', 'level': 1}},
        'workers': {'1': {'char_id': 'authored', 'ap': Fraction(1, 3)}}}
    state = {'schema': 'authored', 'policy': {'enabled': True}, 'members': [1, 2], 'label': 'same value'}
    return frame, state


def fixed(data, frame, state):
    ticket = zero.begin(data, frame, state, 0)
    result = SimpleNamespace(frame=copy.deepcopy(frame), production=copy.deepcopy(state))
    assert zero.finish(ticket, result) is result
    return result


def test_exact_fixed_point_is_local_and_never_replaces_or_mutates_the_result():
    data = object()
    frame, state = point()
    before = copy.deepcopy((frame, state))
    assert zero.begin(data, frame, state, 0) is None
    with zero.capture(data) as evidence:
        fixed(data, frame, state)
        assert evidence.matches(data, copy.deepcopy(frame), copy.deepcopy(state))
    assert not evidence.matches(data, frame, state)
    assert (frame, state) == before


@pytest.mark.parametrize('damage', ['AP', 'AP-type', 'policy-type', 'member-order', 'extra-frame-field',
    'extra-state-field', 'source-label', 'room-kind'])
def test_every_current_field_and_serialized_type_participates_in_the_match(damage):
    data = object()
    frame, state = point()
    with zero.capture(data) as evidence:
        fixed(data, frame, state)
        other_frame, other_state = copy.deepcopy((frame, state))
        if damage == 'AP':
            other_frame['workers']['1']['ap'] = Fraction(1, 2)
        elif damage == 'AP-type':
            other_frame['workers']['1']['ap'] = 1 / 3
        elif damage == 'policy-type':
            other_state['policy']['enabled'] = 1
        elif damage == 'member-order':
            other_state['members'].reverse()
        elif damage == 'extra-frame-field':
            other_frame['extra'] = None
        elif damage == 'extra-state-field':
            other_state['extra'] = None
        elif damage == 'source-label':
            other_state['label'] = 'different source'
        else:
            other_frame['rooms']['dorm']['kind'] = 'CONTROL'
        assert not evidence.matches(data, other_frame, other_state)


def test_lookup_invalidates_both_finished_and_in_progress_calculations_and_keeps_arguments():
    data = object()
    frame, state = point()
    calls = []
    def get(*args, **kwargs):
        calls.append((args, kwargs))
        return 'current dependency'
    with zero.capture(data) as evidence:
        reader = evidence.reader(get)
        fixed(data, frame, state)
        assert reader('model', 5, extra=True) == 'current dependency'
        assert not evidence.matches(data, frame, state)
        ticket = zero.begin(data, frame, state, 0)
        reader('model', 6)
        zero.finish(ticket, SimpleNamespace(frame=frame, production=state))
        assert not evidence.matches(data, frame, state)
    assert calls == [(('model', 5), {'extra': True}), (('model', 6), {})]


def test_lookup_error_still_invalidates_and_does_not_hide_the_exception():
    data = object()
    frame, state = point()
    def get(*args):
        raise KeyError('missing authoritative dependency')
    with zero.capture(data) as evidence:
        fixed(data, frame, state)
        with pytest.raises(KeyError):
            evidence.reader(get)('model', 1)
        assert not evidence.matches(data, frame, state)
        assert evidence.reader(None) is None


@pytest.mark.parametrize('seconds', [1, Fraction(1, 7), False])
def test_a_later_nonzero_or_noncanonical_time_cannot_reuse_an_earlier_fixed_point(seconds):
    data = object()
    frame, state = point()
    with zero.capture(data) as evidence:
        fixed(data, frame, state)
        assert zero.begin(data, frame, state, seconds) is None
        assert not evidence.matches(data, frame, state)


def test_only_actual_input_equals_output_is_a_witness_not_a_claim_of_normalization():
    data = object()
    frame, state = point()
    with zero.capture(data) as evidence:
        ticket = zero.begin(data, frame, state, 0)
        changed = copy.deepcopy(state)
        changed['label'] = 'changed by normalizing'
        zero.finish(ticket, SimpleNamespace(frame=frame, production=changed))
        assert not evidence.matches(data, frame, changed)
        assert not evidence.matches(data, frame, state)


def test_a_mutated_input_is_detected_even_when_the_result_reuses_the_same_objects():
    data = object()
    frame, state = point()
    with zero.capture(data) as evidence:
        ticket = zero.begin(data, frame, state, 0)
        state['label'] = 'in-place change'
        zero.finish(ticket, SimpleNamespace(frame=frame, production=state))
        assert not evidence.matches(data, frame, state)


def test_aliases_do_not_change_typed_values_and_existing_memo_keys_keep_their_old_mode():
    shared = ['value']
    aliased = {'a': shared, 'b': shared}
    separate = {'a': ['value'], 'b': ['value']}
    assert _state_key(aliased) != _state_key(separate)
    assert _state_key(aliased, ignore_aliases=True) == _state_key(separate, ignore_aliases=True)
    assert _state_key([True], ignore_aliases=True) != _state_key([1], ignore_aliases=True)
    assert _state_key([1], ignore_aliases=True) != _state_key([1.0], ignore_aliases=True)
    assert _state_key([1], ignore_aliases=True) != _state_key((1,), ignore_aliases=True)
    assert _state_key(Fraction(1), ignore_aliases=True) != _state_key(1, ignore_aliases=True)


@pytest.mark.parametrize('special', [float('nan'), float('inf'), float('-inf')])
def test_nonfinite_values_never_prove_a_fixed_point(special):
    data = object()
    frame, state = point()
    state['extra'] = special
    with zero.capture(data) as evidence:
        assert zero.begin(data, frame, state, 0) is None
        assert not evidence.matches(data, frame, state)


def test_unsupported_values_do_not_execute_reducers_and_cycles_use_the_original_fallback():
    class Custom:
        def __reduce__(self):
            raise AssertionError('A user reducer must never execute')
    frame, state = point()
    state['extra'] = Custom()
    data = object()
    with zero.capture(data) as evidence:
        assert zero.begin(data, frame, state, 0) is None
        assert not evidence.matches(data, frame, state)
    cyclic = []
    cyclic.append(cyclic)
    assert _state_key(cyclic, ignore_aliases=True) is None


def test_nested_scopes_other_data_exceptions_and_expired_tickets_cannot_leak_evidence():
    data, other = object(), object()
    frame, state = point()
    with zero.capture(data) as parent:
        fixed(data, frame, state)
        assert not parent.matches(other, frame, state)
        with zero.capture(other) as child:
            fixed(other, frame, state)
            assert child.matches(other, frame, state)
            assert not parent.matches(data, frame, state)
        assert not parent.matches(data, frame, state)
        ticket = zero.begin(data, frame, state, Fraction(0))
    with zero.capture(data) as current:
        zero.finish(ticket, SimpleNamespace(frame=frame, production=state))
        assert not current.matches(data, frame, state)
    with pytest.raises(RuntimeError), zero.capture(data) as failed:
        fixed(data, frame, state)
        raise RuntimeError('Abort the transition')
    assert not failed.matches(data, frame, state)


def test_concurrent_replays_keep_their_data_and_complete_values_separate():
    barrier = Barrier(2)
    data = object()
    def check(index):
        frame, state = point()
        state['label'] = str(index)
        with zero.capture(data) as evidence:
            fixed(data, frame, state)
            barrier.wait(timeout=10)
            assert evidence.matches(data, frame, state)
            wrong = {**state, 'label': str(1 - index)}
            assert not evidence.matches(data, frame, wrong)
        return True
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(check, range(2))) == [True, True]
