"""Exact validation reuse must retain types, live JSON and missing lookups."""

from fractions import Fraction
from types import SimpleNamespace

import pytest

from terralocal.server.domain import validation_memo as memo
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database


@pytest.fixture
def database(tmp_path):
    database = Database(tmp_path / "memo.sqlite3")
    database.initialize()
    try:
        yield database
    finally:
        database.close()


def context(session):
    return SimpleNamespace(session=session, data=object(), account_id=1)


@pytest.mark.parametrize("before,after", [
    (True, 1), (1, 1.0), (False, 0), (None, "None"), (b"a", "a"),
    (Fraction(1), 1), (2**80, 2**80 + 1),
    ({"x": [True]}, {"x": [1]}), ({"x": [1]}, {"x": [1.0]}),
])
def test_exact_state_keeps_each_changed_type_and_value(before, after):
    left, right = memo._state_key(before), memo._state_key(after)
    assert left is not None and right is not None and left != right


def test_alias_topology_and_equivalent_fractions_do_not_hide_a_value_change():
    shared = {"value": [Fraction(1, 3), 9]}
    value = [shared, shared]
    separated = [{"value": [Fraction(2, 6), 9]}, {"value": [Fraction(1, 3), 9]}]
    # Alias topology may conservatively miss, but a changed aliased value
    # must never hit either its old graph or the independently equal graph.
    original = memo._state_key(value)
    assert memo._state_key(Fraction(1, 3)) == memo._state_key(Fraction(2, 6))
    shared["value"][1] = 10
    assert memo._state_key(value) != original
    assert memo._state_key(value) != memo._state_key(separated)


def test_unknown_reducers_are_never_executed_by_the_state_encoder():
    calls = []

    class Unsupported:
        def __reduce_ex__(self, protocol):
            calls.append(protocol)
            raise AssertionError("The fast state path must not call custom reducers")

    assert memo._state_key({"value": Unsupported()}) is None
    assert calls == []


def test_cache_hit_skips_snapshot_copies_and_never_loads_pickle(database, monkeypatch):
    with database.transaction() as session:
        ctx = context(session)
        row = session.get(m.ServerClockState, 1)
        calls = []

        def validate(get):
            calls.append(get(m.ServerClockState, 1).offset)
            return object()

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Supported states must only capture and compare immutable state bytes")

        with monkeypatch.context() as patch:
            patch.setattr(memo, "snapshot", forbidden)
            patch.setattr(memo.copy, "deepcopy", forbidden)
            patch.setattr(memo.pickle, "loads", forbidden)
            result = memo.evaluate(ctx, "hit", [row, {"fraction": Fraction(3, 5)}], validate)
            serial = memo.witness(ctx, "hit")
            assert memo.evaluate(ctx, "hit", [row, {"fraction": Fraction(3, 5)}], validate) is result
        assert calls == [0] and memo.witness(ctx, "hit") == serial


@pytest.mark.parametrize("field,value", [("id", 2), ("mode", "fixed"), ("fixed_at", 7), ("offset", 9)])
def test_every_mapped_clock_column_participates_in_validation(database, field, value):
    with database.transaction() as session:
        ctx = context(session)
        row = session.get(m.ServerClockState, 1)
        calls = []

        def validate(_get):
            calls.append(1)
            return len(calls)

        assert memo.evaluate(ctx, "column", row, validate) == 1
        setattr(row, field, value)
        assert memo.evaluate(ctx, "column", row, validate) == 2


@pytest.mark.parametrize("tracked_dependency", [False, True])
def test_untracked_nested_JSON_and_equal_python_numbers_invalidate_the_cache(database, tracked_dependency):
    with database.transaction() as session:
        row = m.AuditLog(actor="qa", action="memo-proof", detail={"items": [[True]]}, created_at=1)
        session.add(row)
        session.flush()
        ctx = context(session)
        calls = []

        def validate(get):
            inspected = get(m.AuditLog, row.id) if tracked_dependency else row
            calls.append(inspected.detail["items"][0][0])
            return len(calls)

        inputs = {"dependency": row.id} if tracked_dependency else {"row": row}
        assert memo.evaluate(ctx, "json", inputs, validate) == 1
        assert memo.evaluate(ctx, "json", inputs, validate) == 1
        for index, replacement in enumerate((1, 1.0, Fraction(1)), start=2):
            row.detail["items"][0][0] = replacement
            assert row not in session.dirty  # No SQLAlchemy mutable-JSON instrumentation or flag_modified.
            assert memo.evaluate(ctx, "json", inputs, validate) == index
        assert [type(item) for item in calls] == [bool, int, float, Fraction]
        # Restore a JSON-serializable leaf; the mutations were deliberately not flushed.
        row.detail["items"][0][0] = 1


def test_missing_dependency_appearance_mutation_and_deletion_each_revalidate(database):
    with database.transaction() as session:
        ctx = context(session)
        calls = []

        def validate(get):
            row = get(m.ServerClockState, 2)
            calls.append(None if row is None else row.offset)
            return len(calls)

        assert memo.evaluate(ctx, "lookup", {}, validate) == 1
        assert memo.evaluate(ctx, "lookup", {}, validate) == 1
        row = m.ServerClockState(id=2, mode="fixed", fixed_at=1, offset=3)
        session.add(row)
        session.flush()
        assert memo.evaluate(ctx, "lookup", {}, validate) == 2
        row.offset = 4
        assert memo.evaluate(ctx, "lookup", {}, validate) == 3
        session.delete(row)
        session.flush()
        assert memo.evaluate(ctx, "lookup", {}, validate) == 4
        assert calls == [None, 3, 4, None]


def test_account_type_data_identity_and_transaction_changes_reset_scope(database):
    calls = []

    def validate(_get):
        calls.append(1)
        return len(calls)

    with database.transaction() as session:
        ctx = context(session)
        assert memo.evaluate(ctx, "scope", [], validate) == 1
        ctx.account_id = True
        assert memo.evaluate(ctx, "scope", [], validate) == 2
        ctx.data = object()
        assert memo.evaluate(ctx, "scope", [], validate) == 3
        assert memo.evaluate(ctx, "scope", [], validate) == 3
    with database.transaction() as session:
        ctx.session = session
        assert memo.evaluate(ctx, "scope", [], validate) == 4


def test_failing_revalidation_discards_the_old_result_and_witness(database):
    with database.transaction() as session:
        ctx = context(session)
        assert memo.evaluate(ctx, "failure", [1], lambda _get: "old") == "old"

        def invalid(_get):
            raise ValueError("Changed graph is invalid")

        with pytest.raises(ValueError, match="Changed graph"):
            memo.evaluate(ctx, "failure", [2], invalid)
        assert memo.value(ctx, "failure") is None and memo.witness(ctx, "failure") == 0
        assert memo.evaluate(ctx, "failure", [2], lambda _get: "validated-again") == "validated-again"


def test_nan_uses_the_original_identity_and_equality_comparison(database):
    with database.transaction() as session:
        ctx = context(session)
        inputs = [float("nan")]
        calls = []

        def validate(_get):
            calls.append(1)
            return len(calls)

        assert memo.evaluate(ctx, "nan", inputs, validate) == 1
        assert ctx._validation_memo["nan"]["state_key"] is None
        assert memo.evaluate(ctx, "nan", inputs, validate) == 1
        inputs[0] = float("nan")
        assert memo.evaluate(ctx, "nan", inputs, validate) == 2


def test_unknown_mutable_leaves_and_dictionary_keys_keep_the_original_deepcopy_contract(database):
    class Mutable:
        def __init__(self, value):
            self.value = value

        def __eq__(self, other):
            return type(self) is type(other) and self.value == other.value

        def __hash__(self):
            return 1

    with database.transaction() as session:
        ctx = context(session)
        calls = []

        def validate(_get):
            calls.append(1)
            return len(calls)

        key = Mutable([1])
        inputs = {key: Mutable([2])}
        assert memo.evaluate(ctx, "keys", inputs, validate) == 1
        assert memo.evaluate(ctx, "keys", inputs, validate) == 1
        assert ctx._validation_memo["keys"]["state_key"] is None
        key.value[0] = 3
        assert memo.evaluate(ctx, "keys", inputs, validate) == 2
        calls.clear()
        value = Mutable([4])
        assert memo.evaluate(ctx, "fallback", [value], validate) == 1
        assert ctx._validation_memo["fallback"]["state_key"] is None
        assert memo.evaluate(ctx, "fallback", [value], validate) == 1
        value.value[0] = 5
        assert memo.evaluate(ctx, "fallback", [value], validate) == 2


@pytest.mark.parametrize("padding", [0, 255, 65525, 65536, 65543, 131072])
def test_nonfinite_values_at_binary_buffer_boundaries_use_the_original_comparison(padding):
    for value in (float("nan"), float("inf"), float("-inf")):
        assert memo._state_key(["x" * padding, value]) is None
    assert memo._state_key(["x" * padding, 3.25]) is not None


def test_incidental_nonfinite_binary_prefix_only_falls_back_and_mutations_still_revalidate(database):
    with database.transaction() as session:
        ctx = context(session)
        inputs = [b"G\x7f\xf8authored-bytes"]
        calls = []

        def validate(_get):
            calls.append(1)
            return len(calls)

        assert memo._state_key(inputs) is None
        assert memo.evaluate(ctx, "binary-fallback", inputs, validate) == 1
        assert memo.evaluate(ctx, "binary-fallback", inputs, validate) == 1
        inputs[0] += b"changed"
        assert memo.evaluate(ctx, "binary-fallback", inputs, validate) == 2
