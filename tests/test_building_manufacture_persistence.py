"""Explicit joint adoption and transactional manufacturing; native routes remain closed."""
import copy
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from test_building_manufacture_math import inputs
from test_building_staffing import NOW, start
from test_building_staffing import tables as staff_tables
from test_social_shop import rows

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.protocol.building_state import snapshot
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    values, (manufacturing, items, _) = staff_tables(), inputs()
    for key, value in manufacturing.items():
        if key != 'rooms':
            values['building_data'][key] = copy.deepcopy(value)
    for recipe in values['building_data']['manufactFormulas'].values():
        recipe['requireStages'] = []
    for ident, row in items.items():
        values['item_table']['items'][ident] = {**row, 'name': 'Authored manufacturing ' + ident}
    values['building_data']['manpowerDisplayFactor'] = 36000
    instance = start(tmp_path, values)
    instance._manufacture_reference = instance.data._accepted_snapshot
    with instance.database.transaction() as session:
        ctx = Context(session, instance.data, 1)
        construction.construct(ctx, 'output_b', 'MANUFACTURE')
        construction.construct(ctx, 'output_b', 'MANUFACTURE', target_level=2)
        staffing.assign(ctx, 'output_b', [ctx.rows(m.Operator)[0].id])
        ctx.change_item('input', 1000)
        ctx.change_item('currency', 1000)
        balances = {str(op.id): 5000 for op in ctx.rows(m.Operator)}
        current = construction.history(ctx)[-1]
        states = {slot: 'WORKING' for slot in current}
        morale.prepare(ctx, balances, states, reason='Authored explicitly empty factory/AP source, no natural initialization')
    yield instance
    instance.database.close()


def command(runtime, action):
    with runtime.database.transaction() as session:
        return action(Context(session, runtime.data, 1))


def read(runtime):
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        last, root = morale.history(ctx)
        point, frame = cursor.read(ctx, last, root)
        return {'versions': len(ctx.rows(m.BuildingMoraleVersion)), 'frame': morale._pack(frame),
            'production': copy.deepcopy(point.production), 'hash': point.state_hash,
            'observed_at': point.observed_at, 'schema': last.definition['schema'],
            'balances': {key: ctx.balance(key) for key in ('input', 'currency', 'output', 'alternate')}}


def clock(runtime, delta):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = NOW + delta


def adopt(runtime):
    return command(runtime, lambda ctx: manufacture.adopt(ctx, reason='Explicit joint AP adoption with no queued products'))


def test_adoption_preserves_old_balances_and_versions_but_explicitly_stops_empty_factory(runtime):
    before = rows(runtime)
    initial = read(runtime)
    adopt(runtime)
    after = read(runtime)
    assert after['schema'] == 'building-production-morale-v2'
    assert after['frame']['workers'] == initial['frame']['workers']
    assert after['frame']['rooms']['output_b']['status'] == 'STOPPED'
    assert after['production']['queues'] == {'output_b': None}
    assert after['production']['enabled'] == {'output_b': False}
    expected = {row[0]: row for row in before['building_morale_versions']}
    actual = {row[0]: row for row in rows(runtime)['building_morale_versions']}
    assert {ident: actual[ident] for ident in expected} == expected
    assert after['balances'] == initial['balances'] and after['versions'] == initial['versions'] + 1


def test_plan_reserves_raw_materials_then_collects_only_completed_products(runtime):
    adopt(runtime)
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    planned = read(runtime)
    assert planned['balances']['input'] == before['balances']['input'] - 4
    assert planned['balances']['currency'] == before['balances']['currency'] - 14
    assert planned['balances']['output'] == before['balances']['output']
    clock(runtime, 10)
    command(runtime, morale.reconcile)
    advanced = read(runtime)
    assert advanced['production']['queues']['output_b']['output'] == 1
    assert advanced['production']['queues']['output_b']['progress'] == {'numerator': 1, 'denominator': 10}
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b']))
    collected = read(runtime)
    assert collected['balances']['output'] == before['balances']['output'] + 2
    assert collected['production']['queues']['output_b']['remaining'] == 1
    assert collected['balances']['input'] == planned['balances']['input']
    all_rows = rows(runtime)
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b']))
    assert rows(runtime) == all_rows


def test_observations_stay_bounded_and_full_factory_stops_charging_ap(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 9))
    initial = read(runtime)
    for delta in (10, 20, 30, 40, 100):
        clock(runtime, delta)
        command(runtime, lambda ctx: (morale.reconcile(ctx), morale.refresh(ctx)))
    final = read(runtime)
    assert final['versions'] == initial['versions']
    assert final['production']['queues']['output_b']['output'] == 3
    assert final['production']['queues']['output_b']['remaining'] == 6
    first = final['frame']['workers']['1']['ap']
    assert F(first['numerator'], first['denominator']) == 5000 - F(30, 1) / F(101, 100) * 10
    assert final['frame']['rooms']['output_b']['status'] == 'STOPPED'


def test_native_room_projection_reports_explicit_empty_queue_after_adoption(runtime):
    adopt(runtime)
    with runtime.database.transaction(write=False) as session:
        projected = snapshot(Context(session, runtime.data, 1))['rooms']['MANUFACTURE']['output_b']
    assert projected['formulaId'] == '' and projected['remainSolutionCnt'] == projected['outputSolutionCnt'] == 0
    assert projected['capacity'] == 16 and projected['state'] == 0
    assert projected['display'] == {'baseBuff': 0, 'buff': 0}


def test_same_recipe_change_collects_stock_refunds_only_unused_materials_and_keeps_progress(runtime):
    adopt(runtime)
    initial = read(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 4))
    clock(runtime, 10)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 1))
    final = read(runtime)
    assert final['balances']['input'] == initial['balances']['input'] - 4
    assert final['balances']['currency'] == initial['balances']['currency'] - 14
    assert final['balances']['output'] == initial['balances']['output'] + 2
    assert final['production']['queues']['output_b']['remaining'] == 1
    assert final['production']['queues']['output_b']['output'] == 0
    assert final['production']['queues']['output_b']['progress'] == {'numerator': 1, 'denominator': 10}


def test_changing_recipe_returns_unconsumed_reservation_and_resets_partial_work(runtime):
    adopt(runtime)
    initial = read(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 4))
    clock(runtime, 1)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 3))
    final = read(runtime)
    assert final['balances'] == initial['balances']
    assert final['production']['queues']['output_b']['formula_id'] == 'free'
    assert final['production']['queues']['output_b']['progress'] == {'numerator': 0, 'denominator': 1}
    assert final['production']['queues']['output_b']['saved_time'] == {'numerator': 0, 'denominator': 1}


def test_auto_replenishment_is_only_for_free_recipes_after_actual_collection(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    clock(runtime, 20)
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b'], auto_replenish=True))
    paid = read(runtime)
    assert paid['production']['queues']['output_b']['remaining'] == 0
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 2))
    clock(runtime, 40)
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b'], auto_replenish=True))
    free = read(runtime)
    assert free['production']['queues']['output_b']['remaining'] == 99
    assert free['frame']['rooms']['output_b']['status'] == 'WORKING'


def test_activity_pause_and_resume_preserves_progress_and_does_not_charge_idle_ap(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 9))
    clock(runtime, 5)
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_b': 'STOPPED'}))
    paused = read(runtime)
    clock(runtime, 15)
    command(runtime, morale.reconcile)
    idle = read(runtime)
    assert idle['production'] == paused['production'] and idle['frame']['workers'] == paused['frame']['workers']
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_b': 'WORKING'}))
    clock(runtime, 20)
    command(runtime, morale.reconcile)
    final = read(runtime)
    assert final['production']['queues']['output_b']['output'] == 1
    assert final['frame']['workers']['1']['ap'] == {'numerator': 4900, 'denominator': 1}


def test_staff_move_freezes_old_joint_inputs_before_unmanned_factory_stops(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 9))
    clock(runtime, 5)

    def move(ctx):
        morale.reconcile(ctx)
        staffing.assign(ctx, 'output_b', [])
        morale.refresh(ctx)

    command(runtime, move)
    moved = read(runtime)
    clock(runtime, 100)
    command(runtime, morale.reconcile)
    final = read(runtime)
    assert final['production'] == moved['production']
    assert final['frame']['workers'] == moved['frame']['workers']
    assert final['frame']['rooms']['output_b']['status'] == 'STOPPED'
    assert final['frame']['workers']['1']['slot_id'] == ''


def test_new_factory_is_added_inactive_without_initial_plan_or_stock(runtime):
    adopt(runtime)

    def build(ctx):
        morale.reconcile(ctx)
        construction.construct(ctx, 'output_c', 'MANUFACTURE')
        morale.refresh(ctx)

    command(runtime, build)
    final = read(runtime)
    assert final['production']['queues']['output_c'] is None
    assert final['production']['enabled']['output_c'] is False
    assert final['frame']['rooms']['output_c']['status'] == 'STOPPED'


@pytest.mark.parametrize('failure', ['shortage', 'overflow'])
def test_failed_inventory_changes_roll_back_observation_versions_events_and_wallet(runtime, failure):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    if failure == 'shortage':
        command(runtime, lambda ctx: ctx.change_item('input', -ctx.balance('input')))
    else:
        command(runtime, lambda ctx: ctx.change_item('output', 2_000_000_000 - ctx.balance('output')))

    def action(ctx):
        return (manufacture.plan(ctx, 'output_b', 'costed', 99) if failure == 'shortage'
                else manufacture.collect(ctx, ['output_b']))
    clock(runtime, 10)
    before = rows(runtime)
    with pytest.raises(DomainError):
        command(runtime, action)
    assert rows(runtime) == before


def test_failure_after_inventory_debit_cannot_leave_unlinked_queue_or_lost_materials(runtime, monkeypatch):
    adopt(runtime)
    before = rows(runtime)
    original = Context.emit

    def fail(self, name, *args, **kwargs):
        if name == morale.CHANGED:
            raise RuntimeError('Authored post-debit event failure')
        return original(self, name, *args, **kwargs)

    monkeypatch.setattr(Context, 'emit', fail)
    with pytest.raises(RuntimeError, match='post-debit'):
        command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    assert rows(runtime) == before


def test_concurrent_collection_grants_completed_outputs_once(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    baseline = read(runtime)['balances']['output']
    clock(runtime, 10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b'])), range(2)))
    assert results == [{}, {}]
    assert read(runtime)['balances']['output'] == baseline + 2


def test_restart_replays_joint_queue_ap_and_ledger_without_changing_rows(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 3))
    clock(runtime, 17)
    command(runtime, morale.reconcile)
    expected, before = read(runtime), rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    try:
        assert read(cold) == expected and rows(cold) == before
    finally:
        cold.database.close()


def test_new_local_sql_copy_keeps_joint_observation_and_reserved_inventory(runtime, tmp_path):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 3))
    clock(runtime, 17)
    command(runtime, morale.reconcile)
    expected, before = read(runtime), rows(runtime)
    directory = tmp_path / 'local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    path = directory / runtime.settings.database_path.name
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + '?mode=ro', uri=True) as src:
        with sqlite3.connect(path) as dest:
            src.backup(dest)
    snapshot = AcceptedDataSnapshot(target, runtime._manufacture_reference.reference,
                                   expected_hash=runtime.settings.gamedata_hash)
    settings = runtime.settings.model_copy(update={'data_dir': directory})
    copied = Runtime(settings, accepted_snapshot=snapshot)
    try:
        assert read(copied) == expected and rows(copied) == before
    finally:
        copied.database.close()
    assert rows(runtime) == before


@pytest.mark.parametrize('damage', ['queue', 'missing-production', 'undeclared-v2', 'missing-column'])
def test_corrupt_joint_observation_is_rejected_before_cold_start_writes(runtime, damage):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 3))
    clock(runtime, 10)
    command(runtime, morale.reconcile)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.row_factory = sqlite3.Row
        if damage == 'missing-column':
            db.execute('ALTER TABLE building_morale_cursors DROP COLUMN production')
        elif damage == 'undeclared-v2':
            db.execute("UPDATE alembic_version SET version_num='0071_building_morale_cursor'")
        else:
            row = dict(db.execute('SELECT * FROM building_morale_cursors WHERE account_id=1').fetchone())
            row['frame'], row['production'] = json.loads(row['frame']), json.loads(row['production'])
            if damage == 'queue':
                row['production']['queues']['output_b']['remaining'] += 1
            else:
                row['production'] = None
            digest = cursor._hash(row)
            db.execute('UPDATE building_morale_cursors SET production=?,state_hash=? WHERE account_id=1',
                       (json.dumps(row['production']), digest))
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    assert rows(runtime) == before


def test_legacy_0071_migration_only_adds_nullable_state_and_preserves_v1_hash(runtime):
    initial = read(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('ALTER TABLE building_morale_cursors DROP COLUMN production')
        db.execute("UPDATE alembic_version SET version_num='0071_building_morale_cursor'")
    migrated = Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    try:
        assert read(migrated) == initial
        assert read(migrated)['production'] is None
    finally:
        migrated.database.close()


@pytest.mark.parametrize('damage', ['unknown-room', 'duplicate-room', 'integer-auto', 'bool-quantity', 'integer-enabled', 'repeat-adopt'])
def test_rejected_commands_roll_back_old_observation_and_every_other_table(runtime, damage):
    adopt(runtime)
    clock(runtime, 1)
    before = rows(runtime)

    def action(ctx):
        if damage == 'unknown-room':
            return manufacture.collect(ctx, ['foreign-room'])
        if damage == 'duplicate-room':
            return manufacture.collect(ctx, ['output_b', 'output_b'])
        if damage == 'integer-auto':
            return manufacture.collect(ctx, ['output_b'], auto_replenish=1)
        if damage == 'bool-quantity':
            return manufacture.plan(ctx, 'output_b', 'costed', True)
        if damage == 'integer-enabled':
            return manufacture.plan(ctx, 'output_b', 'costed', 1, enabled=1)
        return manufacture.adopt(ctx, reason='Must not overwrite existing state')

    with pytest.raises(DomainError):
        command(runtime, action)
    assert rows(runtime) == before


def test_recomputed_definition_and_event_checksums_do_not_authorize_forged_inventory_delta(runtime):
    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM building_morale_versions WHERE account_id=1 ORDER BY sequence DESC LIMIT 1').fetchone()
        value = json.loads(row['definition'])
        value['command']['inventory_delta']['input'] = 1000
        digest = fingerprint(value)
        db.execute('UPDATE building_morale_versions SET definition=?,definition_hash=? WHERE id=?',
                   (json.dumps(value), digest, row['id']))
        event = db.execute('SELECT payload FROM domain_events WHERE id=?', (row['event_id'],)).fetchone()
        payload = json.loads(event['payload'])
        payload['definition_hash'] = digest
        db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(payload), row['event_id']))
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._manufacture_reference)
    assert rows(runtime) == before


def test_invalid_joint_restore_is_refused_before_safety_backup_or_live_save_change(runtime, monkeypatch):
    from terralocal.server.services import backups

    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 2))
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261221T090000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('UPDATE building_morale_cursors SET production=NULL WHERE account_id=1')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    monkeypatch.setattr(service, '_create', lambda *args, **kwargs: pytest.fail('Admission must precede safety backup'))
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        service.restore(path.name)
    assert rows(runtime) == before


def test_character_projection_uses_joint_stop_rates_without_writing_observation(runtime):
    from terralocal.server.protocol.building_morale import snapshot as characters

    adopt(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 9))
    clock(runtime, 100)
    before = rows(runtime)
    with runtime.database.transaction(write=False) as session:
        projected = characters(Context(session, runtime.data, 1))
    expected = 5000 - F(30) / F(101, 100) * 10
    assert projected['1']['ap'] == expected.numerator // expected.denominator
    assert projected['1']['changeScale'] == 0 and projected['1']['roomSlotId'] == 'output_b'
    assert rows(runtime) == before
