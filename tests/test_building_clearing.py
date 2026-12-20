"""Clearing prices, directional access, version interleaving and grant atomicity."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from construction_fixture import tables as construction_tables
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_social_shop import clock, rows

from terralocal.server.domain import accounts, building_clearing
from terralocal.server.domain import building_construction as building
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_CONSTRUCTION_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_500_000


def tables():
    values = construction_tables()
    slots = values['building_data']['layouts']['v0']['slots']
    positions = {'central': (10, 6), 'lift_z': (9, 6), 'lift_a': (9, 4),
        'output_a': (5, 4), 'output_b': (1, 4), 'output_c': (5, 2), 'output_new': (18, 6),
        'hall_a': (10, 4), 'dorm_a': (12, 4), 'hall_b': (18, 4),
        'function_a': (20, 4), 'function_b': (24, 4), 'function_c': (28, 4), 'dorm_b': (12, 2)}
    for ident, (x, y) in positions.items():
        slots[ident]['offset'] = {'col': x, 'row': y}
    for kind, room in values['building_data']['rooms'].items():
        for phase in room['phases']:
            phase['buildCost']['time'] = 0
            if kind in {'CORRIDOR', 'ELEVATOR'}:
                phase['buildCost']['items'], phase['buildCost']['labor'] = [], 0
    return values


def make_runtime(tmp_path, *, control=3, balance=None, progress=0, adjacent_lifts=False, private_hall=False,
                 charged_transport=False):
    values = tables()
    if adjacent_lifts:
        values['building_data']['layouts']['v0']['slots']['lift_a']['offset']['row'] = 8
    if private_hall:
        layout = values['building_data']['layouts']['v0']
        layout['slots']['hall_b']['cleanCostId'] = 'CORRIDOR_P'
        del layout['cleanCosts']['HALL']['number']['1']
        layout['cleanCosts']['CORRIDOR_P'] = {'id': 'CORRIDOR_P', 'number': {'0': {'items': []}}}
    if charged_transport:
        values['building_data']['rooms']['ELEVATOR']['phases'][0]['buildCost']['labor'] = 1
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    with runtime.database.transaction() as session:
        time = session.get(m.ServerClockState, 1)
        time.mode, time.fixed_at = 'fixed', NOW
        accounts.create_account(session, runtime.data, 'Doctor')
        ctx = Context(session, runtime.data, 1)
        ctx.change_item('material', 1000)
        cap = runtime.construction_catalog.capacity(['central'])
        building.prepare(ctx, ['central'], {'central': {'room_id': 'CONTROL', 'level': control}},
            labor_value=cap if balance is None else balance, labor_progress=progress,
            reason='Authored contiguous clearing QA, explicit root and drone balance, not natural initialization')
        runtime._test_token = accounts.login(session, settings, name='Doctor')['secret']
    return runtime


@pytest.fixture
def native(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def post(native, slot, key=None):
    return native.client.post('/building/cleanRoomSlot', json={'roomSlotId': slot},
        headers={'secret': native.token, 'seqnum': key or slot})


def clear(runtime, slot, key=None):
    return runtime.mutate(runtime._test_token, None, key or slot, 'authored-clear', {'slot': slot},
        lambda ctx: building_clearing.clear(ctx, slot), account_scoped=True)


def view(runtime):
    with runtime.database.transaction(write=False) as session:
        return building.inspect(Context(session, runtime.data, 1))


def prepare_path(runtime):
    clear(runtime, 'lift_z')
    clear(runtime, 'lift_a')
    clear(runtime, 'output_a')


def test_native_clearing_then_build_interleaves_in_the_same_second_and_preserves_baseline(native):
    with native.runtime.database.transaction(write=False) as session:
        baseline = copy.deepcopy(session.get(m.NativeBuildingAccount, 1).definition)
        seed = session.query(m.BuildingRoomVersion).one()
        seed_data = {c.name: copy.deepcopy(getattr(seed, c.name)) for c in m.BuildingRoomVersion.__table__.columns}
    before = native.runtime.sync(native.token)['user']
    for slot in ('lift_z', 'lift_a', 'output_a'):
        response = post(native, slot)
        assert response.status_code == 200
        before = apply(before, response.json()['playerDataDelta'])
        assert before == native.runtime.sync(native.token)['user']
    built = native.client.post('/building/buildRoom', json={'roomSlotId': 'output_a', 'roomId': 'POWER'},
        headers={'secret': native.token, 'seqnum': 'power'})
    assert built.status_code == 200
    assert post(native, 'output_b').status_code == 200
    with native.runtime.database.transaction(write=False) as session:
        ctx = Context(session, native.runtime.data, 1)
        state, _, versions, _ = building.history(ctx)
        assert state.definition == baseline
        original = session.get(m.BuildingRoomVersion, seed_data['id'])
        assert {c.name: getattr(original, c.name) for c in m.BuildingRoomVersion.__table__.columns} == seed_data
        assert [r.after_version_sequence for r in sorted(ctx.rows(m.BuildingSlotClearing), key=lambda r: r.sequence)] == [1, 2, 3, 4]
        assert [v.room_id for v in sorted(versions, key=lambda v: v.sequence)] == ['CONTROL', 'ELEVATOR', 'ELEVATOR', 'POWER']
        assert ctx.balance('material') == 993  # Second lift 3, build 1, second output 3.
        assert state.labor_value == 25 and state.labor_progress == 0


def test_clearing_a_dormitory_does_not_skip_its_separate_build_cost(native):
    for slot in ('lift_z', 'lift_a', 'hall_a', 'dorm_a'):
        assert post(native, slot).status_code == 200
    wire = native.runtime.sync(native.token)['user']['building']
    assert wire['roomSlots']['dorm_a'] == {'level': 0, 'state': 0, 'roomId': 'NONE',
        'charInstIds': [], 'completeConstructTime': -1}
    assert 'DORMITORY' not in wire['rooms']
    with native.runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingSlotClearing).filter_by(slot_id='dorm_a').one().automatic_version_id is None


def test_clear_retry_and_cross_login_preserve_the_original_response_and_grant_once(native):
    response = post(native, 'lift_z', 'once')
    assert response.status_code == 200
    with native.runtime.database.transaction() as session:
        token = accounts.login(session, native.runtime.settings, name='Doctor')['secret']
    before = rows(native.runtime)
    repeated = native.client.post('/building/cleanRoomSlot', json={'roomSlotId': 'lift_z'},
        headers={'secret': token, 'seqnum': 'once'})
    assert repeated.status_code == 200 and repeated.json() == response.json()
    assert rows(native.runtime) == before
    refused = post(native, 'lift_z', 'different-key')
    assert refused.status_code == 409 and refused.json()['error']['code'] == 'BUILDING_SLOT_ALREADY_CLEAN'
    assert rows(native.runtime) == before


@pytest.mark.parametrize('slot', ['output_a', 'output_c', 'dorm_a', 'function_a'])
def test_uncleared_paths_and_vertical_non_elevator_edges_do_not_authorize(native, slot):
    before = rows(native.runtime)
    response = post(native, slot)
    assert response.status_code == 409 and response.json()['error']['code'] == 'BUILDING_SLOT_DISCONNECTED'
    assert rows(native.runtime) == before


def test_even_a_cleared_room_above_does_not_create_a_vertical_floor_connection(native):
    prepare_path(native.runtime)
    before = rows(native.runtime)
    response = post(native, 'output_c')
    assert response.status_code == 409 and response.json()['error']['code'] == 'BUILDING_SLOT_DISCONNECTED'
    assert rows(native.runtime) == before


def test_spatial_neighbor_on_a_locked_storey_does_not_bypass_control_level(tmp_path):
    runtime = make_runtime(tmp_path, control=1)
    try:
        before = rows(runtime)
        with pytest.raises(DomainError) as failure:
            clear(runtime, 'output_new')
        assert failure.value.code == 'BUILDING_FLOOR_LOCKED' and rows(runtime) == before
    finally:
        runtime.database.close()


def test_grant_cannot_be_borrowed_to_pay_the_upfront_drone_cost(tmp_path):
    runtime = make_runtime(tmp_path, balance=1)
    try:
        before = rows(runtime)
        with pytest.raises(DomainError) as failure:
            clear(runtime, 'lift_z')
        assert failure.value.code == 'BUILDING_LABOR_REQUIRED' and rows(runtime) == before
    finally:
        runtime.database.close()


def test_capacity_increase_preserves_recovery_fraction_and_uses_the_old_cap_before_clearing(tmp_path):
    runtime = make_runtime(tmp_path, progress=16)
    try:
        clock(runtime, NOW + 2)
        clear(runtime, 'lift_z')
        result = view(runtime)
        assert result['labor']['stored'] == 19 and result['labor']['capacity'] == 21
        assert result['labor']['progressSeconds'] == 1
    finally:
        runtime.database.close()


@pytest.mark.parametrize('boundary', ['clear-event', 'after-grant'])
def test_failures_after_debit_or_grant_roll_back_every_table(native, monkeypatch, boundary):
    before = rows(native.runtime)
    if boundary == 'clear-event':
        original = building._emit

        def fail(ctx, name, **payload):
            result = original(ctx, name, **payload)
            if name == building_clearing.CLEARED:
                raise DomainError('INJECTED_CLEAR', 'after debit/event', 503)
            return result

        monkeypatch.setattr(building, '_emit', fail)
    else:
        original = building.history

        def fail(ctx):
            result = original(ctx)
            if ctx.rows(m.BuildingSlotClearing):
                raise DomainError('INJECTED_CLEAR', 'after grant/version/slot', 503)
            return result

        monkeypatch.setattr(building, 'history', fail)
    response = post(native, 'lift_z')
    assert response.status_code == 503 and response.json()['error']['code'] == 'INJECTED_CLEAR'
    assert rows(native.runtime) == before


def test_concurrent_distinct_slots_share_one_clearing_family_price_counter(tmp_path):
    runtime = make_runtime(tmp_path, adjacent_lifts=True)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda slot: clear(runtime, slot), ['lift_z', 'lift_a']))
        assert all(result['result'] == 0 for result in results)
        with runtime.database.transaction(write=False) as session:
            ctx = Context(session, runtime.data, 1)
            quotes = [r.definition['price'] for r in ctx.rows(m.BuildingSlotClearing)]
            assert sorted(q['index'] for q in quotes) == [0, 1]
            assert ctx.balance('material') == 997
            assert session.get(m.NativeBuildingAccount, 1).labor_value == 20
            building.history(ctx)
    finally:
        runtime.database.close()


@pytest.mark.parametrize('damage', ['uid', 'grant', 'cut', 'automatic-link', 'time', 'missing-event'])
def test_corrupt_clearing_is_refused_before_startup_can_change_any_row(native, damage):
    assert post(native, 'lift_z').status_code == 200
    with native.runtime.database.transaction() as session:
        row = session.query(m.BuildingSlotClearing).one()
        if damage == 'uid':
            row.uid = 'foreign-owner'
        elif damage == 'grant':
            quote = copy.deepcopy(row.definition)
            quote['labor_grant'] += 1
            row.definition, row.definition_hash = quote, fingerprint(quote)
            event = session.get(m.DomainEvent, row.event_id)
            event.payload = {**event.payload, 'definition_hash': row.definition_hash}
        elif damage == 'cut':
            row.after_version_sequence = 3
        elif damage == 'automatic-link':
            row.automatic_version_id = session.query(m.BuildingRoomVersion).filter_by(room_id='CONTROL').one().id
        elif damage == 'time':
            row.cleared_at -= 1
        else:
            session.delete(session.get(m.DomainEvent, row.event_id))
    before = rows(native.runtime)
    with pytest.raises(ValueError, match='基建'):
        Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    assert rows(native.runtime) == before


@pytest.mark.parametrize('downgrade', [False, True])
def test_missing_clearing_table_is_not_recreated_over_existing_history(native, downgrade):
    assert post(native, 'lift_z').status_code == 200
    with sqlite3.connect(native.runtime.database.path) as db:
        db.execute('DROP TABLE building_slot_clearings')
        if downgrade:
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_CONSTRUCTION_REVISION,))
    before = rows(native.runtime)
    with pytest.raises(ValueError, match='基建'):
        Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    assert rows(native.runtime) == before


def test_additive_0066_migration_keeps_every_existing_row_and_adds_only_an_empty_ledger(native):
    with sqlite3.connect(native.runtime.database.path) as db:
        db.execute('DROP TABLE building_slot_clearings')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_CONSTRUCTION_REVISION,))
    before = rows(native.runtime)
    migrated = Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    try:
        after = rows(migrated)
        assert set(after) == set(before) | {'building_slot_clearings'}
        assert after['building_slot_clearings'] == []
        for name, value in before.items():
            if name == 'alembic_version':
                assert after[name] == [(REVISION,)]
            else:
                assert after[name] == value
    finally:
        migrated.database.close()


def test_untouched_clearing_survives_cold_start_without_new_rewards_or_events(native):
    prepare_path(native.runtime)
    before = rows(native.runtime)
    cold = Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    try:
        assert rows(cold) == before
        with cold.database.transaction(write=False) as session:
            building.history(Context(session, cold.data, 1))
        assert rows(cold) == before
    finally:
        cold.database.close()


def test_consecutive_empty_clearings_share_a_version_cut_without_losing_their_order(native):
    prepare_path(native.runtime)
    assert post(native, 'output_b').status_code == 200
    with native.runtime.database.transaction(write=False) as session:
        ctx = Context(session, native.runtime.data, 1)
        records = sorted(ctx.rows(m.BuildingSlotClearing), key=lambda r: r.sequence)
        assert [r.after_version_sequence for r in records] == [1, 2, 3, 3]
        assert [r.definition['price']['index'] for r in records[-2:]] == [0, 1]
        assert session.get(m.NativeBuildingSlot, (1, 'output_a')).current_version is None
        assert session.get(m.NativeBuildingSlot, (1, 'output_b')).current_version is None
        building.history(ctx)


def test_private_area_scope_is_rejected_explicitly_instead_of_assuming_it_is_open(tmp_path):
    runtime = make_runtime(tmp_path, private_hall=True)
    try:
        before = rows(runtime)
        with pytest.raises(DomainError) as failure:
            clear(runtime, 'hall_b')
        assert failure.value.code == 'BUILDING_PRIVATE_CLEARING_UNVERIFIED' and failure.value.status == 501
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_nonzero_transport_construction_is_not_waived_by_clearing(tmp_path):
    runtime = make_runtime(tmp_path, charged_transport=True)
    try:
        before = rows(runtime)
        with pytest.raises(DomainError) as failure:
            clear(runtime, 'lift_z')
        assert failure.value.code == 'BUILDING_STATE' and failure.value.status == 503
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_missing_material_does_not_grant_drones_or_finish_transport(native):
    assert post(native, 'lift_z').status_code == 200
    with native.runtime.database.transaction() as session:
        ctx = Context(session, native.runtime.data, 1)
        ctx.change_item('material', -ctx.balance('material'))
    before = rows(native.runtime)
    response = post(native, 'lift_a')
    assert response.status_code == 400 and response.json()['error']['code'] == 'INSUFFICIENT_ITEM'
    assert rows(native.runtime) == before


@pytest.mark.parametrize('payload', [{'roomSlotId': 'lift_z', 'free': True}, {'roomSlotId': 1}])
def test_native_clearing_dto_cannot_enable_debug_or_coerce_a_slot(native, payload):
    before = rows(native.runtime)
    response = native.client.post('/building/cleanRoomSlot', json=payload,
        headers={'secret': native.token, 'seqnum': 'bad-dto'})
    assert response.status_code == 422 and rows(native.runtime) == before


def test_same_slot_and_key_are_separate_between_account_drone_ledgers(native):
    with native.runtime.database.transaction() as session:
        other = accounts.create_account(session, native.runtime.data, 'OtherDoctor')
        ctx = Context(session, native.runtime.data, other.id)
        building.prepare(ctx, ['central'], {'central': {'room_id': 'CONTROL', 'level': 3}}, labor_value=18,
            reason='Second explicit authored root, independent balances')
        token = accounts.login(session, native.runtime.settings, name=other.name)['secret']
    assert post(native, 'lift_z', 'shared-key').status_code == 200
    response = native.client.post('/building/cleanRoomSlot', json={'roomSlotId': 'lift_z'},
        headers={'secret': token, 'seqnum': 'shared-key'})
    assert response.status_code == 200
    with native.runtime.database.transaction(write=False) as session:
        first = session.get(m.NativeBuildingAccount, 1)
        second = session.get(m.NativeBuildingAccount, other.id)
        assert first.labor_value == second.labor_value == 19
        records = session.query(m.BuildingSlotClearing).all()
        assert len(records) == 2 and {r.uid for r in records} == {first.uid, second.uid}
        assert all(r.definition['price']['index'] == 0 for r in records)


def test_empty_declared_clearing_table_still_requires_its_complete_schema(native):
    with sqlite3.connect(native.runtime.database.path) as db:
        db.execute('DROP TABLE building_slot_clearings')
        db.execute('CREATE TABLE building_slot_clearings (id TEXT PRIMARY KEY)')
    before = rows(native.runtime)
    with pytest.raises(ValueError, match='基建'):
        Runtime(native.runtime.settings, accepted_snapshot=native.runtime.data._accepted_snapshot)
    assert rows(native.runtime) == before


def test_restore_rejects_a_bad_clearing_candidate_before_replacing_live_rows(native, monkeypatch):
    from terralocal.server.services import backups

    prepare_path(native.runtime)
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    service = backups.BackupService(native.runtime)
    path = service.directory / 'manual-20261220T020000.000000Z.sqlite3'
    native.runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE building_slot_clearings SET uid='foreign'")
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(native.runtime))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    before = rows(native.runtime)
    with pytest.raises(ValueError, match='基建'):
        service.restore(path.name)
    assert rows(native.runtime) == before


def test_overlapping_clear_layout_is_rejected_before_database_open(tmp_path, monkeypatch):
    from terralocal.server.services import runtime as runtime_module

    values = tables()
    values['building_data']['layouts']['v0']['slots']['lift_z']['offset'] = {'col': 10, 'row': 6}
    settings, accepted = accepted_authored_snapshot(tmp_path, values)

    def forbidden(*args, **kwargs):
        pytest.fail('Invalid clearing layout reached the database')

    monkeypatch.setattr(runtime_module, 'Database', forbidden)
    with pytest.raises(ValueError, match='重叠'):
        Runtime(settings, accepted_snapshot=accepted)
