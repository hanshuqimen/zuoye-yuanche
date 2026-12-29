"""Historical layouts must equal a full replay of each requested prefix."""
from types import SimpleNamespace

import pytest
from natural_building_fixture import command
from test_building_construction_transactions import construct
from test_building_staffing import assign, start
from test_social_shop import rows

from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m


@pytest.fixture
def history(tmp_path):
    runtime = start(tmp_path)
    try:
        construct(runtime, 'dorm_a', 'DORMITORY')
        first = command(runtime, lambda ctx: len(ctx.rows(m.BuildingRoomVersion)))
        assign(runtime, 'dorm_a', [1, 2, 3], key='prefix-first')
        construct(runtime, 'dorm_b', 'DORMITORY')
        second = command(runtime, lambda ctx: len(ctx.rows(m.BuildingRoomVersion)))
        assign(runtime, 'dorm_b', [1], key='prefix-move')
        construct(runtime, 'dorm_a', 'DORMITORY', 2)
        third = command(runtime, lambda ctx: len(ctx.rows(m.BuildingRoomVersion)))
        assign(runtime, 'dorm_a', [3, 2], key='prefix-order')
        yield SimpleNamespace(runtime=runtime, cuts=[(first, 0), (first, 1), (second, 1),
            (second, 2), (third, 2), (third, 3)])
    finally:
        runtime.database.close()


def inputs(ctx):
    return (ctx.session.get(m.NativeBuildingAccount, 1),
        sorted(ctx.rows(m.BuildingRoomVersion), key=lambda row: row.sequence),
        sorted(ctx.rows(m.BuildingStaffVersion), key=lambda row: row.sequence))


def separate(ctx, cuts, get=None):
    state, rooms, records = inputs(ctx)
    return [staff.validate(ctx.data, state, rooms[:room], records[:count], get or ctx.session.get)[0]
        for room, count in cuts]


def together(ctx, cuts, get=None):
    return staff.prefix_layouts(ctx.data, *inputs(ctx), get or ctx.session.get, cuts)


def test_zero_repeated_and_growing_prefixes_match_the_original_replay_at_the_same_time(history, monkeypatch):
    cuts = [cut for cut in history.cuts for _ in range(4)]
    with history.runtime.database.transaction(write=False) as session:
        ctx = Context(session, history.runtime.data, 1)
        expected = separate(ctx, cuts)
        original, calls = staff.validate, []

        def observe(*args):
            calls.append((len(args[2]), len(args[3])))
            return original(*args)

        monkeypatch.setattr(staff, 'validate', observe)
        actual = together(ctx, cuts)
        assert calls == [history.cuts[-1]]
        assert same_json_value(actual, expected)
        assert actual[4]['dorm_a'] == [1, 2, 3]
        assert actual[16]['dorm_a'] == [-1, 2, 3, -1]
        actual[4]['dorm_a'][0] = -1
        assert actual[5]['dorm_a'] == [1, 2, 3]
        assert inputs(ctx)[2][0].definition['layout']['dorm_a'] == [1, 2, 3]


def test_unreferenced_later_staff_and_room_changes_are_not_historical_craft_inputs(history):
    with history.runtime.database.transaction() as session:
        ctx = Context(session, history.runtime.data, 1)
        _, rooms, records = inputs(ctx)
        records[-1].definition['members']['2']['phase'] = True
        rooms[-1].definition['unexpected'] = True
        cuts = history.cuts[:4]
        assert same_json_value(together(ctx, cuts), separate(ctx, cuts))


@pytest.mark.parametrize('damage', ['event-payload', 'member-type', 'room-time', 'member-character', 'missing-event'])
def test_same_prefix_is_rechecked_after_untracked_JSON_or_related_row_changes_and_rolls_back(history, damage):
    frozen = rows(history.runtime)

    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        with history.runtime.database.transaction() as session:
            ctx = Context(session, history.runtime.data, 1)
            together(ctx, history.cuts)
            _, rooms, records = inputs(ctx)
            row = records[0]
            event = session.get(m.DomainEvent, row.event_id)
            if damage == 'event-payload':
                event.payload['value'] = True  # True must not equal the numeric protocol value 1.
                assert event not in session.dirty
            elif damage == 'member-type':
                row.definition['members']['1']['phase'] = True
                assert row not in session.dirty
            elif damage == 'room-time':
                next(value for value in rooms if value.id == row.room_version_id).completed_at = row.assigned_at + 1
            elif damage == 'member-character':
                session.get(m.Operator, 1).char_id = 'authored-mismatched-character'
            else:
                session.delete(event)
                session.flush()
            with pytest.raises(DomainError):
                separate(ctx, history.cuts)
            with pytest.raises(DomainError):
                together(ctx, history.cuts)
            raise Rollback
    assert rows(history.runtime) == frozen


@pytest.mark.parametrize('damage', ['room-backwards', 'staff-backwards', 'room-zero', 'room-bool',
    'staff-bool', 'staff-negative', 'staff-future', 'room-future', 'assignment-before-room'])
def test_invalid_or_nonmonotone_requests_cannot_select_an_unchecked_layout(history, damage):
    with history.runtime.database.transaction(write=False) as session:
        ctx = Context(session, history.runtime.data, 1)
        first, last = history.cuts[1], history.cuts[-1]
        cuts = {
            'room-backwards': [last, first], 'staff-backwards': [(last[0], 3), (last[0], 2)],
            'room-zero': [(0, 0)], 'room-bool': [(True, 0)], 'staff-bool': [(last[0], True)],
            'staff-negative': [(last[0], -1)], 'staff-future': [(last[0], 4)],
            'room-future': [(last[0] + 1, 3)], 'assignment-before-room': [(first[0], 3), last],
        }[damage]
        with pytest.raises(DomainError):
            together(ctx, cuts)


def test_training_exclusion_is_checked_for_earlier_layouts_as_well_as_the_last(history):
    assign(history.runtime, 'dorm_b', [], key='prefix-release-first')
    cuts = [history.cuts[1], (history.cuts[-1][0], 4)]
    with history.runtime.database.transaction(write=False) as session:
        ctx = Context(session, history.runtime.data, 1)

        def current_training(model, ident):
            return SimpleNamespace(trainee_id=1) if model is m.NativeTrainingRoom else session.get(model, ident)

        # The last layout releases learner 1, but the earlier prefix still contains it.
        assert separate(ctx, cuts[-1:], current_training)
        with pytest.raises(DomainError):
            separate(ctx, cuts[:1], current_training)
        with pytest.raises(DomainError):
            together(ctx, cuts, current_training)

        def historical(model, ident):
            return None if model is m.NativeTrainingRoom else session.get(model, ident)

        assert same_json_value(together(ctx, cuts, historical), separate(ctx, cuts, historical))


def test_empty_requests_do_not_require_or_validate_an_unreferenced_staff_history(history):
    with history.runtime.database.transaction(write=False) as session:
        ctx = Context(session, history.runtime.data, 1)
        assert together(ctx, []) == []
