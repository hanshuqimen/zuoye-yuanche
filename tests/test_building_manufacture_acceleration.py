"""Drone work, real wallet provenance and original URL atomicity, authored data only."""
import copy
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_building_clearing import tables as clearing_tables
from test_building_construction import accepted_authored_snapshot
from test_building_manufacture_math import inputs
from test_building_manufacture_persistence import adopt, clock, command, read
from test_building_staffing import NOW, start
from test_building_staffing import tables as staff_tables
from test_social_shop import rows

from terralocal.server.domain import accounts, building_clearing
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_manufacture_labor as labor
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def make_runtime(tmp_path, *, gate=3, leave_uncleared=False):
    values, (manufacturing, items, _) = staff_tables(), inputs()
    if gate is not None:
        manufacturing['laborAssistUnlockLevel'] = gate
    for raw in manufacturing['manufactFormulas'].values():
        raw['requireStages'], raw['costPoint'] = [], 1200
    tiny = copy.deepcopy(manufacturing['manufactFormulas']['free'])
    tiny.update(formulaId='tiny', costPoint=1)
    manufacturing['manufactFormulas']['tiny'] = tiny
    for key, value in manufacturing.items():
        if key != 'rooms':
            values['building_data'][key] = copy.deepcopy(value)
    for ident, row in items.items():
        values['item_table']['items'][ident] = {**row, 'name': 'Authored drone ' + ident}
    values['building_data']['manpowerDisplayFactor'] = 36000
    if leave_uncleared:
        coordinates = clearing_tables()['building_data']['layouts']['v0']['slots']
        for ident, slot in values['building_data']['layouts']['v0']['slots'].items():
            slot['offset'] = copy.deepcopy(coordinates[ident]['offset'])
        settings, accepted = accepted_authored_snapshot(tmp_path, values)
        runtime = Runtime(settings, accepted_snapshot=accepted)
        with runtime.database.transaction() as session:
            state = session.get(m.ServerClockState, 1)
            state.mode, state.fixed_at = 'fixed', NOW
            accounts.create_account(session, runtime.data, 'Doctor')
            ctx = Context(session, runtime.data, 1)
            ctx.rewards([{'id': char, 'type': 'CHAR', 'count': 1} for char in ('char_other', 'char_staff_third')])
            ctx.change_item('material', 500)
            ctx.change_item('book', 100)
            cleared = [ident for ident in runtime.construction_catalog.slot_ids if ident != 'output_new']
            construction.prepare(ctx, cleared, {
                'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3},
                'function_b': {'room_id': 'HIRE', 'level': 1}},
                labor_value=runtime.construction_catalog.capacity(cleared),
                reason='Explicit connected root and one uncleared room for drone/clearing interleaving QA')
            runtime._test_token = accounts.login(session, runtime.settings, name='Doctor')['secret']
    else:
        runtime = start(tmp_path, values)
    runtime._manufacture_reference = runtime.data._accepted_snapshot
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        construction.construct(ctx, 'output_b', 'MANUFACTURE')
        construction.construct(ctx, 'output_b', 'MANUFACTURE', target_level=2)
        staffing.assign(ctx, 'output_b', [ctx.rows(m.Operator)[0].id])
        ctx.change_item('input', 1000)
        ctx.change_item('currency', 1000)
        morale.prepare(ctx, {str(op.id): 5000 for op in ctx.rows(m.Operator)},
            {slot: 'WORKING' for slot in construction.history(ctx)[-1]},
            reason='Explicit authored drone QA; no natural initial state')
    adopt(runtime)
    return runtime


@pytest.fixture
def runtime(tmp_path):
    value = make_runtime(tmp_path)
    yield value
    value.database.close()


def drone_state(runtime):
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        state, _, _, _ = construction.history(ctx)
        events = [row for row in ctx.rows(m.DomainEvent) if row.event_type == labor.USED]
        return {'value': state.labor_value, 'progress': state.labor_progress,
                'at': state.last_observed_at, 'events': [copy.deepcopy(row.payload) for row in events]}


def request(client, runtime, body, key='accelerate', token=None):
    return client.post('/building/accelerateSolution', json=body,
        headers={'secret': token or runtime._test_token, 'seqnum': key})


def test_instant_base_work_consumes_real_drones_without_time_ap_or_inventory_grant(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    before, wallet = read(runtime), drone_state(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 2))
    after, drones = read(runtime), drone_state(runtime)
    queue = after['production']['queues']['output_b']
    assert queue['remaining'] == 2 and queue['output'] == 0
    assert queue['progress'] == {'numerator': 360, 'denominator': 1}
    assert queue['saved_time'] == {'numerator': 360, 'denominator': 1}
    assert after['frame'] == before['frame'] and after['observed_at'] == before['observed_at']
    assert after['balances'] == before['balances']
    assert drones['value'] == wallet['value'] - 2 and drones['progress'] == wallet['progress']
    assert len(drones['events']) == 1
    assert drones['events'][0]['cost'] == 2
    assert drones['events'][0]['after_version_sequence'] >= 3


def test_original_route_delta_and_retry_bind_one_debit_to_joint_version(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    with TestClient(create_game_app(runtime)) as client:
        headers = {'secret': runtime._test_token}
        before = client.post('/account/syncData', json={}, headers=headers).json()['user']
        wallet = drone_state(runtime)
        response = request(client, runtime, {'slotId': 'output_b', 'cost': 2})
        assert response.status_code == 200
        after = client.post('/account/syncData', json={}, headers=headers).json()['user']
        assert apply(before, response.json()['playerDataDelta']) == after
        assert after['building']['rooms']['MANUFACTURE']['output_b']['processPoint'] == 360.0
        assert drone_state(runtime)['value'] == wallet['value'] - 2
        saved = rows(runtime)
        assert request(client, runtime, {'slotId': 'output_b', 'cost': 2}).json() == response.json()
        assert rows(runtime) == saved


def test_last_drone_discards_excess_work_and_output_requires_separate_collection(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'tiny', 99))
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
    after = read(runtime)
    q = after['production']['queues']['output_b']
    assert (q['remaining'], q['output'], q['progress']) == (96, 3, {'numerator': 0, 'denominator': 1})
    assert after['balances'] == before['balances']
    assert after['frame']['rooms']['output_b']['status'] == 'STOPPED'
    assert q['saved_time'] == {'numerator': 3, 'denominator': 1}
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b']))
    assert read(runtime)['balances']['alternate'] == before['balances']['alternate'] + 3
    assert read(runtime)['production']['queues']['output_b']['progress']['numerator'] == 0


@pytest.mark.parametrize('body', [
    {'slotId': 'output_b', 'cost': True}, {'slotId': 'output_b', 'cost': 0},
    {'slotId': 'output_b', 'cost': -1}, {'slotId': 'output_b', 'cost': 1.0},
    {'slotId': 'output_b', 'cost': '1'}, {'slotId': 'output_b', 'cost': 2_147_483_648},
    {'slotId': '', 'cost': 1}, {'slotId': 1, 'cost': 1}, {'slotId': 'output_b'},
    {'cost': 1}, {'slotId': 'output_b', 'cost': 1, 'extra': True},
    {'slotId': 'output_b', 'roomSlotId': 'output_b', 'cost': 1},
])
def test_strict_acceleration_body_rejects_without_writes(runtime, body):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert request(client, runtime, body).status_code == 422
    assert rows(runtime) == before


def test_missing_unlock_definition_is_not_guessed_and_old_catalog_identity_is_preserved():
    table, items, stages = inputs()
    old = ManufactureCatalog(table, items, stages, data_hash='same-accepted-identity')
    assert old.labor_assist_unlock_level is None
    table['laborAssistUnlockLevel'] = 3
    new = ManufactureCatalog(table, items, stages, data_hash='same-accepted-identity')
    assert new.hash == old.hash and new.labor_assist_unlock_level == 3


def test_acceleration_cost_unit_and_base_speed_are_exact_and_do_not_multiply_staff_buffs():
    table, items, stages = inputs()
    table['manufactLaborCostUnit'], table['manufactReduceTimeUnit'] = 2, 3
    table['manufactData']['phases'][1]['speed'] = 0.5
    source = ManufactureCatalog(table, items, stages, data_hash='authored-base-drone')
    queue = factory.create(source, 'costed', 2).queue
    result = factory.accelerate(source, queue, 2, 4)
    assert result.queue.progress == F(3) and result.queue.saved_time == F(6)
    assert result.working_seconds == 0 and result.completed == 0
    with pytest.raises(DomainError):
        factory.accelerate(source, queue, 2, 3)


def test_public_slot_alias_cross_login_receipt_and_payload_conflict(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    with TestClient(create_game_app(runtime)) as client:
        result = request(client, runtime, {'roomSlotId': 'output_b', 'cost': 2}, 'alias')
        assert result.status_code == 200
        with runtime.database.transaction() as session:
            token = accounts.login(session, runtime.settings, name='Doctor')['secret']
        assert client.post('/account/syncData', json={}, headers={'secret': token}).status_code == 200
        before = rows(runtime)
        assert request(client, runtime, {'slotId': 'output_b', 'cost': 2}, 'alias', token).json() == result.json()
        assert rows(runtime) == before
        assert request(client, runtime, {'slotId': 'output_b', 'cost': 3}, 'alias', token).status_code == 409
        assert rows(runtime) == before and len(drone_state(runtime)['events']) == 1


def test_concurrent_duplicate_acceleration_spends_once(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    before = drone_state(runtime)
    body = {'slotId': 'output_b', 'cost': 2}
    calls = []

    def run(_):
        def action(ctx):
            calls.append(1)
            return manufacture.accelerate(ctx, 'output_b', 2)
        return runtime.mutate(runtime._test_token, None, 'parallel-drone', 'manufacture-accelerate',
            body, action, account_scoped=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert results[0] == results[1] and calls == [1]
    assert drone_state(runtime)['value'] == before['value'] - 2
    assert len(drone_state(runtime)['events']) == 1


@pytest.mark.parametrize('gate,status', [(4, 409), (None, 501)])
def test_current_control_gate_or_missing_source_does_not_spend(tmp_path, gate, status):
    runtime = make_runtime(tmp_path, gate=gate)
    try:
        command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
        before = rows(runtime)
        with TestClient(create_game_app(runtime)) as client:
            assert request(client, runtime, {'slotId': 'output_b', 'cost': 1}).status_code == status
        assert rows(runtime) == before
    finally:
        runtime.database.close()


@pytest.mark.parametrize('mode', ['empty', 'paused', 'unstaffed', 'full', 'excess', 'insufficient', 'foreign', 'rewind'])
def test_acceleration_business_rejections_rollback_all_rows(runtime, mode):
    if mode != 'empty':
        command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'tiny' if mode == 'full' else 'costed', 99))
    if mode == 'paused':
        command(runtime, lambda ctx: morale.set_activity(ctx, {'output_b': 'STOPPED'}))
    elif mode == 'unstaffed':
        command(runtime, lambda ctx: staffing.assign(ctx, 'output_b', []))
        command(runtime, morale.refresh)
    elif mode == 'full':
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
    elif mode == 'rewind':
        clock(runtime, 2)
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
        clock(runtime, 1)
    slot = 'foreign-slot' if mode == 'foreign' else 'output_b'
    cost = 21 if mode == 'excess' else drone_state(runtime)['value'] + 1 if mode == 'insufficient' else 1
    before = rows(runtime)
    with pytest.raises(DomainError):
        command(runtime, lambda ctx: manufacture.accelerate(ctx, slot, cost))
    assert rows(runtime) == before


def test_elapsed_recovery_and_same_second_upgrade_keep_two_distinct_room_cuts(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 99))
    initial = drone_state(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 2))
    clock(runtime, runtime.construction_catalog.labor_recover_time)

    def upgrade(ctx):
        construction.reconcile(ctx)
        morale.reconcile(ctx)
        construction.construct(ctx, 'output_b', 'MANUFACTURE', target_level=3)
        morale.refresh(ctx)
        return construction.history(ctx)[-1]['output_b'].definition['labor']

    price = command(runtime, upgrade)
    assert drone_state(runtime)['value'] == initial['value'] - 2 + 1 - price
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
    after, wallet = read(runtime), drone_state(runtime)
    assert after['frame'] == before['frame']
    assert wallet['value'] == initial['value'] - 2 + 1 - price - 1
    assert wallet['progress'] == 0 and len(wallet['events']) == 2
    assert wallet['events'][1]['after_version_sequence'] == wallet['events'][0]['after_version_sequence'] + 1


def test_post_debit_insert_failure_rolls_back_wallet_queue_cursor_events_and_receipt(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    before = rows(runtime)

    def fail(mapper, connection, row):
        if row.event_type == labor.USED:
            raise RuntimeError('Authored drone debit insert failure')

    event.listen(m.DomainEvent, 'before_insert', fail)
    try:
        with pytest.raises(RuntimeError, match='drone debit'):
            runtime.mutate(runtime._test_token, None, 'fail-drone', 'manufacture-accelerate',
                {'slotId': 'output_b', 'cost': 2}, lambda ctx: manufacture.accelerate(ctx, 'output_b', 2),
                account_scoped=True)
    finally:
        event.remove(m.DomainEvent, 'before_insert', fail)
    assert rows(runtime) == before


def test_cold_start_and_new_local_sql_copy_keep_full_user_wallet_and_replay_receipt(runtime, tmp_path):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    with TestClient(create_game_app(runtime)) as client:
        result = request(client, runtime, {'slotId': 'output_b', 'cost': 2})
        assert result.status_code == 200
        expected = client.post('/account/syncData', json={}, headers={'secret': runtime._test_token}).json()['user']
    saved, wallet = rows(runtime), drone_state(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    try:
        assert rows(cold) == saved and drone_state(cold) == wallet
        with TestClient(create_game_app(cold)) as client:
            assert client.post('/account/syncData', json={}, headers={'secret': runtime._test_token}).json()['user'] == expected
            assert request(client, runtime, {'slotId': 'output_b', 'cost': 2}).json() == result.json()
        assert rows(cold) == saved
    finally:
        cold.database.close()
    directory = tmp_path / 'new-local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / runtime.settings.database_path.name) as dest:
            source.backup(dest)
    settings = runtime.settings.model_copy(update={'data_dir': directory})
    copied = Runtime(settings, accepted_snapshot=AcceptedDataSnapshot(
        target, runtime.data.directory, expected_hash=runtime.settings.gamedata_hash))
    try:
        assert rows(copied) == saved and drone_state(copied) == wallet
        with TestClient(create_game_app(copied)) as client:
            assert client.post('/account/syncData', json={}, headers={'secret': runtime._test_token}).json()['user'] == expected
    finally:
        copied.database.close()


@pytest.mark.parametrize('damage', ['missing-debit', 'amount', 'duplicate', 'room-cut', 'clearing-cut', 'time'])
def test_bad_drone_backlink_or_replay_cut_is_rejected_without_startup_writes(runtime, damage):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 2))
    with sqlite3.connect(runtime.settings.database_path) as db:
        ident, raw, at = db.execute('SELECT id,payload,occurred_at FROM domain_events WHERE event_type=?', (labor.USED,)).fetchone()
        value = json.loads(raw)
        if damage == 'missing-debit':
            db.execute('DELETE FROM domain_events WHERE id=?', (ident,))
        elif damage == 'duplicate':
            db.execute('INSERT INTO domain_events SELECT ?,account_id,event_type,payload,occurred_at FROM domain_events WHERE id=?',
                ('00000000-0000-4000-8000-000000000001', ident))
        elif damage == 'time':
            db.execute('UPDATE domain_events SET occurred_at=? WHERE id=?', (at + 1, ident))
        else:
            value[{'amount': 'cost', 'room-cut': 'after_version_sequence', 'clearing-cut': 'after_clearing_sequence'}[damage]] += 1
            db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(value), ident))
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    assert rows(runtime) == before


def test_paid_output_finishes_in_storage_and_uses_reserved_materials_only_once(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 1))
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 7))
    after = read(runtime)
    queue = factory.unpack(runtime.building_manufacture_catalog, after['production']['queues']['output_b'])
    assert queue.remaining == 0 and queue.output == 1 and queue.progress == 0
    assert factory.reserved(runtime.building_manufacture_catalog, queue) == {}
    assert after['balances'] == before['balances']
    assert after['frame']['workers'] == before['frame']['workers']
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b']))
    assert read(runtime)['balances']['output'] == before['balances']['output'] + 2
    assert read(runtime)['balances']['input'] == before['balances']['input']


def test_foreign_account_cannot_use_same_slot_or_receipt_to_spend_owner_drones(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, 'OtherDoctor')
        token = accounts.login(session, runtime.settings, name='OtherDoctor')['secret']
    before = rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert request(client, runtime, {'slotId': 'output_b', 'cost': 2}, token=token).status_code == 409
    assert rows(runtime) == before and not drone_state(runtime)['events']


def test_two_same_second_debits_surround_clearing_capacity_change_without_reordering(tmp_path):
    runtime = make_runtime(tmp_path, leave_uncleared=True)
    try:
        command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
        initial = drone_state(runtime)
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))

        def clear(ctx):
            building_clearing.clear(ctx, 'output_new')
            morale.refresh(ctx)
            return ctx.rows(m.BuildingSlotClearing)[0].definition

        clearing = command(runtime, clear)
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
        final = drone_state(runtime)
        assert final['value'] == initial['value'] - 2 - clearing['price']['labor'] + clearing['labor_grant']
        first, second = sorted(final['events'], key=lambda row: row['sequence'])
        assert first['after_version_sequence'] == second['after_version_sequence']
        assert first['after_clearing_sequence'] == 0 and second['after_clearing_sequence'] == 1
        saved = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
        try:
            assert drone_state(cold) == final and rows(cold) == saved
        finally:
            cold.database.close()
    finally:
        runtime.database.close()
