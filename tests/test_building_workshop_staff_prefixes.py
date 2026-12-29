"""One complete staff replay must preserve every craft's historical checks."""
import pytest
from natural_building_fixture import command
from test_building_workshop import process
from test_social_shop import rows
from workshop_fixture import make_room

from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


@pytest.fixture
def room(tmp_path):
    generator = make_room(tmp_path)
    person = next(generator)
    try:
        assert process(person, key='prefix-empty').status_code == 200
        command(person.runtime, lambda ctx: staff.assign(ctx, 'central', [1]))
        assert process(person, key='prefix-central').status_code == 200
        assert process(person, key='prefix-central-repeat').status_code == 200
        command(person.runtime, lambda ctx: staff.assign(ctx, 'output_a', [1]))
        assert process(person, key='prefix-power').status_code == 200
        command(person.runtime, lambda ctx: staff.assign(ctx, 'central', [1]))
        yield person
    finally:
        generator.close()


def original_prefixes(data, state, rooms, records, get, cuts):
    return [staff.validate(data, state, rooms[:room], records[:count], get)[0] for room, count in cuts]


def check(ctx):
    return workshop.validate(ctx.data, ctx.account_id, ctx.session.get(m.Account, ctx.account_id).uid,
        ctx.session.get(m.NativeBuildingAccount, ctx.account_id), ctx.rows(m.BuildingRoomVersion),
        ctx.rows(m.BuildingStaffVersion), ctx.rows(m.BuildingWorkshopCraft), ctx.session.get,
        [event.id for event in ctx.rows(m.DomainEvent) if event.event_type in workshop.EVENTS],
        diy_records=ctx.rows(m.BuildingDiyVersion))


def test_complete_craft_history_has_one_staff_replay_and_matches_the_original_per_craft_path(room, monkeypatch):
    frozen = rows(room.runtime)
    with room.runtime.database.transaction(write=False) as session:
        ctx = Context(session, room.runtime.data, 1)
        original, calls = staff.validate, []

        def count(*args):
            calls.append((len(args[2]), len(args[3])))
            return original(*args)

        monkeypatch.setattr(staff, 'validate', count)
        actual = [workshop.payload(row) for row in check(ctx)]
        assert len(calls) == 1 and calls[0][1] == 2
        assert [row['staff_cut'] for row in actual] == [0, 1, 1, 2]
        calls.clear()
        monkeypatch.setattr(staff, 'prefix_layouts', original_prefixes)
        assert [workshop.payload(row) for row in check(ctx)] == actual
        assert len(calls) == 4
    assert rows(room.runtime) == frozen


@pytest.mark.parametrize('damage', ['nonmonotone-staff', 'staff-type', 'staff-cut', 'staff-event',
    'craft-event', 'craft-definition', 'room-boundary', 'member-character'])
def test_original_and_single_replay_reject_the_same_damaged_graph_and_rollback(room, monkeypatch, damage):
    frozen = rows(room.runtime)

    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        with room.runtime.database.transaction() as session:
            ctx = Context(session, room.runtime.data, 1)
            check(ctx)  # Warm the exact same cuts; later changes must still be read.
            crafts = sorted(ctx.rows(m.BuildingWorkshopCraft), key=lambda row: row.sequence)
            placements = sorted(ctx.rows(m.BuildingStaffVersion), key=lambda row: row.sequence)
            last = crafts[-1]
            if damage == 'nonmonotone-staff':
                last.staff_cut = 0
            elif damage == 'staff-type':
                last.staff_cut = True
            elif damage == 'staff-cut':
                last.staff_version_id = placements[-1].id  # Future assignment is not part of this receipt.
            elif damage == 'staff-event':
                event = session.get(m.DomainEvent, placements[0].event_id)
                event.payload['value'] = True
                assert event not in session.dirty
            elif damage == 'craft-event':
                event = session.get(m.DomainEvent, last.event_id)
                event.payload['value'] = True
                assert event not in session.dirty
            elif damage == 'craft-definition':
                last.definition['debits'][0]['count'] += 1
            elif damage == 'room-boundary':
                last.room_cut = 1
            else:
                session.get(m.Operator, 1).char_id = 'authored-mismatched-character'
            with pytest.raises(DomainError):
                check(ctx)
            with monkeypatch.context() as patch:
                patch.setattr(staff, 'prefix_layouts', original_prefixes)
                with pytest.raises(DomainError):
                    check(ctx)
            raise Rollback
    assert rows(room.runtime) == frozen


def test_later_invalid_assignment_does_not_become_an_earlier_crafts_qualification(room, monkeypatch):
    with room.runtime.database.transaction() as session:
        ctx = Context(session, room.runtime.data, 1)
        later = max(ctx.rows(m.BuildingStaffVersion), key=lambda row: row.sequence)
        later.definition['members']['1']['phase'] = True
        actual = [row.id for row in check(ctx)]
        monkeypatch.setattr(staff, 'prefix_layouts', original_prefixes)
        assert [row.id for row in check(ctx)] == actual
