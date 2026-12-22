"""Real transactions and cold loading for explicitly adopted authored trade saves."""
import copy
import json
import shutil
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_social_shop import rows
from trading_persistence_fixture import adopt, clock, command, make_runtime, read, station

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_manufacture_labor as labor
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence.migrations import BUILDING_PRODUCTION_REVISION, BUILDING_TRADING_REVISION
from terralocal.server.protocol.building_state import snapshot
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    result = make_runtime(tmp_path)
    yield result
    result.database.close()


def test_explicit_adoption_preserves_old_history_and_manufacturing_without_wallet_changes(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 3))
    before, original = read(runtime), rows(runtime)
    adopt(runtime)
    after = read(runtime)
    assert after['schema'] == 'building-production-morale-v3'
    assert after['production']['manufacture'] == before['production']
    assert after['balances'] == before['balances'] and after['labor'] == before['labor']
    assert not (Counter(original['building_morale_versions']) - Counter(rows(runtime)['building_morale_versions']))
    assert station(after)['queue']['serial'] == station(after)['choices']['draws'] == 1
    assert station(after)['queue']['stock'] == [] and station(after)['queue']['pending'] is not None


def test_completed_order_delivery_and_cold_start_keep_materials_reward_and_next_order(runtime):
    adopt(runtime)
    clock(runtime, 20000)
    command(runtime, morale.reconcile)
    before = read(runtime)
    stock = station(before)['queue']['stock']
    assert len(stock) == 2
    reward = command(runtime, lambda ctx: trading.deliver(ctx, 'output_c', stock[0]['inst_id']))
    after = read(runtime)
    assert reward == {'output_c': [{'id': '4001', 'type': 'GOLD', 'count': 1000}]}
    assert after['balances']['gold'] == before['balances']['gold'] - 2
    assert after['balances']['4001'] == before['balances']['4001'] + 1000
    assert station(after)['queue']['serial'] == 3 and station(after)['choices']['draws'] == 3
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    try:
        assert read(cold) == after and rows(cold) == frozen
    finally:
        cold.database.close()


def rejected(runtime, action, *, status=None):
    frozen = rows(runtime)
    with pytest.raises(DomainError) as caught:
        command(runtime, action)
    if status is not None:
        assert caught.value.status == status
    assert rows(runtime) == frozen
    return caught.value


def change_room(runtime, slot, *, level=1, assign=None):
    def action(ctx):
        morale.reconcile(ctx)
        for target in range(1, level + 1):
            current = construction.history(ctx)[-1].get(slot)
            if current is None or current.level < target:
                construction.construct(ctx, slot, 'TRADING', target_level=target if current is not None else None)
        if assign is not None:
            staffing.assign(ctx, slot, [assign])
        morale.refresh(ctx)
    command(runtime, action)


def fill(runtime):
    adopt(runtime)
    clock(runtime, 20000)
    command(runtime, morale.reconcile)
    return read(runtime)


def test_commands_cannot_implicitly_adopt_an_old_manufacturing_save(runtime):
    rejected(runtime, lambda ctx: trading.deliver(ctx, 'output_c', 1), status=409)
    assert read(runtime)['schema'] == 'building-production-morale-v2'


@pytest.mark.parametrize('damage', ['integer-enabled', 'missing-room', 'unsupported-strategy', 'locked-strategy', 'empty-reason'])
def test_failed_adoption_rolls_back_observation_without_leaving_random_sources(runtime, damage):
    clock(runtime, 1)
    plans, reason = {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, 'Authored adoption rejection'
    if damage == 'integer-enabled':
        plans['output_c']['enabled'] = 1
    elif damage == 'missing-room':
        plans = {'absent': plans['output_c']}
    elif damage == 'unsupported-strategy':
        plans['output_c']['strategy'] = 'O_COMPOUND'
    elif damage == 'locked-strategy':
        plans['output_c']['strategy'] = 'O_DIAMOND'
    else:
        reason = ''
    rejected(runtime, lambda ctx: trading.adopt(ctx, plans, reason=reason))


def test_existing_trade_identity_cannot_be_reseeded_by_adoption_or_initialization(runtime):
    adopt(runtime)
    clock(runtime, 10)
    rejected(runtime, lambda ctx: trading.adopt(ctx,
        {'output_c': {'strategy': 'O_GOLD', 'enabled': True}}, reason='No overwrite'))
    rejected(runtime, lambda ctx: trading.initialize(ctx, 'output_c', 'O_GOLD', enabled=True, reason='No reseeding'), status=409)


def test_new_trade_room_stays_uninitialized_until_declared_and_keeps_existing_station(runtime):
    adopt(runtime)
    existing = station(read(runtime))
    change_room(runtime, 'output_new', assign=3)
    after = read(runtime)
    assert after['production']['stations']['output_new'] is None
    assert after['production']['enabled']['output_new'] is False
    assert after['frame']['rooms']['output_new']['status'] == 'STOPPED'
    assert station(after) == existing
    command(runtime, lambda ctx: trading.initialize(ctx, 'output_new', 'O_GOLD', enabled=False, reason='Explicit second station'))
    declared = station(read(runtime), 'output_new')
    assert declared['queue']['serial'] == declared['choices']['draws'] == 0
    assert declared['queue']['pending'] is None
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_new': 'WORKING'}))
    assert station(read(runtime), 'output_new')['choices']['draws'] == 1
    assert station(read(runtime)) == existing


def test_repeated_read_forecasts_and_saved_observations_never_resample_or_grow_history(runtime):
    adopt(runtime)
    before = read(runtime)
    clock(runtime, 500)
    frozen = rows(runtime)
    for _ in range(3):
        command(runtime, trading.inspect)
        read(runtime, projected=True)
    assert rows(runtime) == frozen
    for delta in (1, 50, 500, 10000, 20000):
        clock(runtime, delta)
        command(runtime, morale.reconcile)
    after = read(runtime)
    assert after['versions'] == before['versions']
    assert station(after)['queue']['serial'] == station(after)['choices']['draws'] == 2
    expected, frozen = read(runtime), rows(runtime)
    for _ in range(3):
        command(runtime, morale.reconcile)
    assert read(runtime) == expected and rows(runtime) == frozen


def test_pause_prevents_initial_order_and_preserves_pending_progress_across_resume(runtime):
    adopt(runtime, enabled=False)
    before = read(runtime)
    clock(runtime, 1000)
    command(runtime, morale.reconcile)
    assert station(read(runtime)) == station(before)
    assert read(runtime)['frame']['workers'] == before['frame']['workers']
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'WORKING'}))
    clock(runtime, 1100)
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'STOPPED'}))
    stopped = read(runtime)
    clock(runtime, 2000)
    command(runtime, morale.reconcile)
    assert station(read(runtime)) == station(stopped)
    assert read(runtime)['frame']['workers'] == stopped['frame']['workers']
    command(runtime, lambda ctx: morale.set_activity(ctx, {'output_c': 'WORKING'}))
    assert station(read(runtime)) == station(stopped)


@pytest.mark.parametrize('damage', ['materials', 'reward-overflow', 'unknown-id', 'boolean-id'])
def test_rejected_delivery_rolls_back_every_table_including_new_observation(runtime, damage):
    current = fill(runtime)
    ident = station(current)['queue']['stock'][0]['inst_id']
    if damage == 'materials':
        command(runtime, lambda ctx: ctx.change_item('gold', -ctx.balance('gold')))
    elif damage == 'reward-overflow':
        command(runtime, lambda ctx: ctx.change_item('4001', 2_000_000_000 - ctx.balance('4001')))
    elif damage == 'unknown-id':
        ident = 99999
    else:
        ident = True
    clock(runtime, 20001)
    rejected(runtime, lambda ctx: trading.deliver(ctx, 'output_c', ident))


def test_post_debit_failure_rolls_back_orders_materials_reward_and_versions(runtime, monkeypatch):
    current = fill(runtime)
    ident = station(current)['queue']['stock'][0]['inst_id']
    original = Context.emit

    def fail(self, event_type, *args, **kwargs):
        if event_type == morale.CHANGED:
            raise RuntimeError('Authored trade post-debit failure')
        return original(self, event_type, *args, **kwargs)

    monkeypatch.setattr(Context, 'emit', fail)
    clock(runtime, 20001)
    frozen = rows(runtime)
    with pytest.raises(RuntimeError, match='post-debit'):
        command(runtime, lambda ctx: trading.deliver(ctx, 'output_c', ident))
    assert rows(runtime) == frozen


def test_concurrent_delivery_grants_one_reward_and_rejects_the_removed_order(runtime):
    current = fill(runtime)
    ident = station(current)['queue']['stock'][0]['inst_id']

    def deliver(_):
        try:
            command(runtime, lambda ctx: trading.deliver(ctx, 'output_c', ident))
            return 200
        except DomainError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(deliver, range(2))) == [200, 404]
    after = read(runtime)
    assert after['balances']['gold'] == current['balances']['gold'] - 2
    assert after['balances']['4001'] == current['balances']['4001'] + 1000
    rejected(runtime, lambda ctx: trading.deliver(ctx, 'output_c', ident), status=404)


def test_deleting_completed_stock_never_debits_or_rewards_and_does_not_reuse_identity(runtime):
    current = fill(runtime)
    ident = station(current)['queue']['stock'][0]['inst_id']
    command(runtime, lambda ctx: trading.delete(ctx, 'output_c', ident))
    after = read(runtime)
    assert after['balances'] == current['balances']
    assert station(after)['queue']['serial'] == 3
    assert station(after)['queue']['pending']['order']['inst_id'] == 3
    rejected(runtime, lambda ctx: trading.delete(ctx, 'output_c', ident), status=404)


def test_strategy_change_preserves_current_gold_order_and_delivers_later_shards_as_orundum(runtime):
    adopt(runtime)
    original = station(read(runtime))['queue']['pending']
    change_room(runtime, 'output_c', level=3)
    command(runtime, lambda ctx: trading.change_strategy(ctx, 'output_c', 'O_DIAMOND'))
    assert station(read(runtime))['queue']['pending'] == original
    clock(runtime, 20000)
    command(runtime, morale.reconcile)
    current = read(runtime)
    stock = station(current)['queue']['stock']
    assert [order['rule_id'] for order in stock] == ['GOLD_2', 'DIAMOND_2']
    command(runtime, lambda ctx: trading.deliver(ctx, 'output_c', stock[1]['inst_id']))
    after = read(runtime)
    assert after['balances']['shard'] == current['balances']['shard'] - 2
    assert after['balances']['4003'] == current['balances']['4003'] + 20
    assert after['balances']['gold'] == current['balances']['gold']
    assert after['balances']['4001'] == current['balances']['4001']


def test_batch_follows_declared_room_order_and_frozen_affordable_selection(runtime):
    change_room(runtime, 'output_new', assign=3)
    command(runtime, lambda ctx: trading.adopt(ctx, {
        slot: {'strategy': 'O_GOLD', 'enabled': True} for slot in ('output_c', 'output_new')}, reason='Two authored stations'))
    clock(runtime, 20000)
    command(runtime, morale.reconcile)
    command(runtime, lambda ctx: ctx.change_item('gold', 5 - ctx.balance('gold')))
    before = read(runtime)
    delivered = command(runtime, lambda ctx: trading.batch(ctx, ['output_new', 'output_c']))
    after = read(runtime)
    assert list(delivered) == ['output_new'] and len(delivered['output_new']) == 2
    assert after['balances']['gold'] == 1 and after['balances']['4001'] == before['balances']['4001'] + 2000
    assert station(after)['queue']['stock'] == station(before)['queue']['stock']
    action = after['definition']['command']['trading']
    assert action['balances'] == {'gold': 5} and action['selected'] == {'output_new': [1, 2], 'output_c': []}
    frozen = rows(runtime)
    assert command(runtime, lambda ctx: trading.batch(ctx, ['output_new', 'output_c'])) == {}
    assert rows(runtime) == frozen


def test_v3_room_projection_exposes_saved_stock_without_private_choice_state(runtime):
    current = fill(runtime)
    frozen = rows(runtime)
    projected = command(runtime, snapshot)['rooms']['TRADING']['output_c']
    assert [row['instId'] for row in projected['stock']] == [
        row['inst_id'] for row in station(current)['queue']['stock']]
    assert projected['next'] is None and projected['state'] == 0
    assert rows(runtime) == frozen


def test_v3_drone_use_interleaves_with_old_and_new_manufacturing_in_one_global_sequence(runtime):
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'free', 9))
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
    adopt(runtime)
    command(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 2))
    command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
    after = read(runtime)
    assert after['labor'][0] == before['labor'][0] - 4
    assert [kind for kind, _ in after['labor_events']] == [labor.USED, labor.TRADING_USED, labor.USED]
    assert [payload['sequence'] for _, payload in after['labor_events']] == [1, 2, 3]
    assert after['frame']['workers'] == before['frame']['workers']
    assert after['production']['manufacture']['queues']['output_b']['progress'] == {'numerator': 360, 'denominator': 1}
    assert station(after)['queue']['pending']['progress'] == {'numerator': 360, 'denominator': 1}
    assert after['labor_events'][1][1]['order_id'] == 1
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    try:
        assert read(cold) == after and rows(cold) == frozen
    finally:
        cold.database.close()


def test_drone_completion_creates_stock_and_next_identity_without_time_or_ap_change(runtime):
    adopt(runtime)
    before = read(runtime)
    command(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 48))
    after = read(runtime)
    assert after['labor'][0] == before['labor'][0] - 48
    assert after['observed_at'] == before['observed_at'] and after['frame']['workers'] == before['frame']['workers']
    assert after['balances'] == before['balances']
    assert [order['inst_id'] for order in station(after)['queue']['stock']] == [1]
    assert station(after)['queue']['serial'] == station(after)['choices']['draws'] == 2


def test_drone_journal_failure_rolls_back_the_queue_wallet_and_ap_boundary(runtime, monkeypatch):
    adopt(runtime)
    original = Context.emit

    def fail(self, event_type, *args, **kwargs):
        if event_type == labor.TRADING_USED:
            raise RuntimeError('Authored shared drone journal failure')
        return original(self, event_type, *args, **kwargs)

    monkeypatch.setattr(Context, 'emit', fail)
    frozen = rows(runtime)
    with pytest.raises(RuntimeError, match='journal failure'):
        command(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 1))
    assert rows(runtime) == frozen


def test_short_drone_wallet_cannot_commit_a_partial_order_or_observation(runtime):
    adopt(runtime)
    clock(runtime, 1)
    error = rejected(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 100000), status=409)
    assert error.code == 'INSUFFICIENT_LABOR'


def test_v3_manufacturing_collection_and_cancel_keep_trade_identity_and_refund_only_unused_materials(runtime):
    adopt(runtime)
    before = read(runtime)
    command(runtime, lambda ctx: manufacture.plan(ctx, 'output_b', 'costed', 3))
    clock(runtime, 1200)
    command(runtime, morale.reconcile)
    pending = station(read(runtime))
    command(runtime, lambda ctx: manufacture.collect(ctx, ['output_b']))
    command(runtime, lambda ctx: manufacture.cancel(ctx, 'output_b'))
    after = read(runtime)
    assert after['production']['manufacture']['queues']['output_b'] is None
    assert after['balances']['input'] == before['balances']['input'] - 2
    assert after['balances']['4001'] == before['balances']['4001'] - 7
    assert after['balances']['output'] == before['balances']['output'] + 2
    assert station(after) == pending
    frozen = rows(runtime)
    command(runtime, lambda ctx: manufacture.cancel(ctx, 'output_b'))
    assert rows(runtime) == frozen


@pytest.mark.parametrize('damage', ['missing-event', 'wrong-order', 'sequence-gap', 'wrong-event-kind'])
def test_trade_drone_backlinks_are_enforced_by_readonly_startup_preflight(runtime, damage):
    adopt(runtime)
    command(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 1))
    with sqlite3.connect(runtime.settings.database_path) as db:
        row = db.execute('SELECT id,payload FROM domain_events WHERE event_type=?', (labor.TRADING_USED,)).fetchone()
        value = json.loads(row[1])
        if damage == 'missing-event':
            db.execute('DELETE FROM domain_events WHERE id=?', (row[0],))
        elif damage == 'wrong-order':
            value['order_id'] += 1
            db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(value), row[0]))
        elif damage == 'sequence-gap':
            value['sequence'] = 2
            db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(value), row[0]))
        else:
            db.execute('UPDATE domain_events SET event_type=? WHERE id=?', (labor.USED, row[0]))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    assert rows(runtime) == frozen


def test_0072_upgrade_changes_only_version_stamp_and_never_adopts_trading(runtime):
    initial = read(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_PRODUCTION_REVISION,))
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    try:
        actual = rows(cold)
        assert actual.pop('alembic_version') == [(BUILDING_TRADING_REVISION,)]
        frozen.pop('alembic_version')
        assert actual == frozen and read(cold) == initial
    finally:
        cold.database.close()


def test_undeclared_v3_rows_are_rejected_before_0072_migration_can_write(runtime):
    adopt(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_PRODUCTION_REVISION,))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    assert rows(runtime) == frozen


@pytest.mark.parametrize('definition', [None, []], ids=['null-definition', 'list-definition'])
def test_malformed_version_definition_is_a_controlled_readonly_startup_rejection(runtime, definition):
    adopt(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('UPDATE building_morale_versions SET definition=? WHERE account_id=1 AND sequence=1',
            (json.dumps(definition),))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    assert rows(runtime) == frozen


@pytest.mark.parametrize('damage', ['choice-counter', 'extra-stock', 'future-version'])
def test_recomputed_cursor_consistency_value_cannot_authorize_changed_order_history(runtime, damage):
    fill(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.row_factory = sqlite3.Row
        value = dict(db.execute('SELECT * FROM building_morale_cursors WHERE account_id=1').fetchone())
        value['frame'], value['production'] = json.loads(value['frame']), json.loads(value['production'])
        trade = value['production']['stations']['output_c']
        if damage == 'choice-counter':
            trade['choices']['draws'] += 1
        elif damage == 'extra-stock':
            trade['queue']['stock'].append(copy.deepcopy(trade['queue']['stock'][0]))
        else:
            value['production']['schema'] = 'building-manufacture-trading-state-v99'
        db.execute('UPDATE building_morale_cursors SET production=?,state_hash=? WHERE account_id=1',
            (json.dumps(value['production']), cursor._hash(value)))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    assert rows(runtime) == frozen


def test_replay_rejects_forged_batch_selection_even_with_consistent_record_values(runtime):
    fill(runtime)
    command(runtime, lambda ctx: trading.batch(ctx, ['output_c']))
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM building_morale_versions WHERE account_id=1 ORDER BY sequence DESC LIMIT 1').fetchone()
        value = json.loads(row['definition'])
        value['command']['trading']['selected']['output_c'] = []
        digest = fingerprint(value)
        db.execute('UPDATE building_morale_versions SET definition=?,definition_hash=? WHERE id=?',
            (json.dumps(value), digest, row['id']))
        event = db.execute('SELECT payload FROM domain_events WHERE id=?', (row['event_id'],)).fetchone()
        payload = json.loads(event['payload'])
        payload['definition_hash'] = digest
        db.execute('UPDATE domain_events SET payload=? WHERE id=?', (json.dumps(payload), row['event_id']))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._trading_reference)
    assert rows(runtime) == frozen


def test_new_local_sql_copy_preserves_orders_choices_wallet_and_shared_drone_journal(runtime, tmp_path):
    adopt(runtime)
    command(runtime, lambda ctx: trading.accelerate(ctx, 'output_c', 1, 1))
    clock(runtime, 20000)
    command(runtime, morale.reconcile)
    command(runtime, lambda ctx: trading.batch(ctx, ['output_c']))
    expected, frozen = read(runtime), rows(runtime)
    directory = tmp_path / 'new-local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / runtime.settings.database_path.name) as destination:
            source.backup(destination)
    accepted = AcceptedDataSnapshot(target, runtime._trading_reference.reference, expected_hash=runtime.settings.gamedata_hash)
    local = Runtime(runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    try:
        assert read(local) == expected and rows(local) == frozen
    finally:
        local.database.close()
    assert rows(runtime) == frozen
