"""v5 wallet operations use existing routes and one atomic source chronology."""
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F

import pytest
from fastapi.testclient import TestClient
from power_persistence_fixture import clock, command, create, tables
from test_building_power_persistence import wallet
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_clearing as clearing
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_construction import ConstructionCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def full(client, runtime):
    response = client.post('/account/syncData', json={}, headers={'secret': runtime._test_token})
    assert response.status_code == 200
    return response.json()['user']


def post(client, runtime, path, body, key):
    return client.post('/building/' + path, json=body, headers={'secret': runtime._test_token, 'seqnum': key})


def adopt(runtime, key='power-adopt'):
    return runtime.mutate(runtime._test_token, None, key, 'authored-power-adopt', {},
        lambda ctx: power.adopt(ctx, reason='Explicit charging source'), account_scoped=True)


def test_native_manufacture_and_trade_drones_share_charge_phase_and_exact_delta(tmp_path):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1)
        with TestClient(create_game_app(runtime)) as client:
            before = full(client, runtime)
            assert before['building']['status']['labor']['processPoint'] == 1.25
            assert before['building']['status']['labor']['buffSpeed'] == .25
            assert before['building']['rooms']['POWER']['output_a']['buff']['laborSpeed'] == .25
            first = post(client, runtime, 'accelerateSolution', {'slotId': 'output_b', 'cost': 1}, 'factory')
            assert first.status_code == 200
            middle = full(client, runtime)
            assert apply(before, first.json()['playerDataDelta']) == middle
            second = post(client, runtime, 'accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 1}, 'trade')
            assert second.status_code == 200
            after = full(client, runtime)
            assert apply(middle, second.json()['playerDataDelta']) == after
            assert after['building']['status']['labor']['value'] == 48
            assert after['building']['status']['labor']['processPoint'] == 1.25
            assert after['building']['chars'] == before['building']['chars']
            frozen = rows(runtime)
            assert post(client, runtime, 'accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 1}, 'trade').json() == second.json()
            assert rows(runtime) == frozen
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            assert cold.sync(runtime._test_token)['user'] == after and rows(cold) == frozen
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_tired_power_worker_removes_both_bonuses_but_full_storage_keeps_charge_phase(tmp_path):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1001)
        with TestClient(create_game_app(runtime)) as client:
            user = full(client, runtime)
        labor = user['building']['status']['labor']
        assert labor['value'] == min(labor['maxValue'], 175) and labor['processPoint'] == 1
        assert labor['buffSpeed'] == 0 and user['building']['rooms']['POWER']['output_a']['buff']['laborSpeed'] == 0
        assert user['building']['chars']['3']['ap'] == 0
        command(runtime, construction.history)
    finally:
        runtime.database.close()


def test_adoption_closes_legacy_recovery_before_enabling_future_skill_charge(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        def assign(ctx):
            staffing.assign(ctx, 'output_a', [3])
            morale.refresh(ctx)
        command(runtime, assign)
        clock(runtime, 8)
        command(runtime, lambda ctx: power.adopt(ctx, reason='No retroactive skill charging'))
        assert command(runtime, wallet)[2].value == 50 and command(runtime, wallet)[2].progress == 8
        clock(runtime, 10)
        command(runtime, lambda ctx: power.current(ctx, observe=True))
        assert (command(runtime, wallet)[2].value, command(runtime, wallet)[2].progress) == (51, F(1, 2))
    finally:
        runtime.database.close()


def test_legacy_and_power_drone_events_at_the_same_timestamp_have_one_global_order(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
        command(runtime, lambda ctx: power.adopt(ctx, reason='Adopt after an existing same-time debit'))
        command(runtime, lambda ctx: manufacture.accelerate(ctx, 'output_b', 1))
        value, progress, battery, debit = command(runtime, wallet)
        assert value == 48 and progress == 0 and battery.progress == 0 and debit == 2
    finally:
        runtime.database.close()


def test_new_room_cost_preserves_fractional_phase_and_replays_the_room_cut(tmp_path):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1)
        definition = runtime.data.construction_catalog.room('output_b', 'MANUFACTURE', 2)
        def build(ctx):
            for item in definition['items']:
                ctx.change_item(item['id'], item['count'])  # Explicit QA material prerequisite.
            construction.upgrade(ctx, 'output_b', 2)
        command(runtime, build)
        value, progress, battery, _ = command(runtime, wallet)
        assert (value, progress, battery.progress) == (50 - definition['labor'], 1, F(5, 4))
        assert command(runtime, lambda ctx: ctx.session.get(m.BuildingMoraleCursor, 1).production['power_context']['room_cut']) == 5
    finally:
        runtime.database.close()


def test_clearing_cost_grant_and_capacity_use_the_same_phase_and_one_new_source(tmp_path):
    values = tables()
    source = ConstructionCatalog(values['building_data'], values['item_table']['items'], data_hash='authored-slot-selection')
    cleared = [slot for slot in source.slot_ids if slot != 'function_a']
    runtime = create(tmp_path, cleared_slots=cleared, labor_value=20)
    try:
        clock(runtime, 1)
        quote = runtime.data.construction_catalog.clean('function_a', cleared)
        def clean(ctx):
            for item in quote['items']:
                ctx.change_item(item['id'], item['count'])
            clearing.clear(ctx, 'function_a')
        command(runtime, clean)
        value, progress, battery, _ = command(runtime, wallet)
        assert (value, progress, battery.progress) == (20 - quote['labor'] + quote['capacity_added'], 1, F(5, 4))
        assert battery.capacity == runtime.data.construction_catalog.capacity([*cleared, 'function_a'])
        assert command(runtime, lambda ctx: ctx.session.get(m.BuildingMoraleCursor, 1).production['power_context']['clearing_cut']) == 1
    finally:
        runtime.database.close()


def test_management_power_adoption_requires_csrf_and_records_one_audit(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            full(client, runtime)
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
            csrf = admin.get('/api/session').json()['csrf']
            path, body = '/api/accounts/1/construction/power/adopt', {'reason': 'Explicit power adoption'}
            frozen = rows(runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(runtime) == frozen
            assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 200
            after = rows(runtime)
            assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 409 and rows(runtime) == after
            assert admin.get('/api/accounts/1/construction/power').json()['adopted'] is True
        assert command(runtime, lambda ctx: ctx.session.query(m.AuditLog).filter_by(action='adopt-building-power').count()) == 1
    finally:
        runtime.database.close()


def test_concurrent_adoption_same_key_has_one_source_and_one_cached_result(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            full(client, runtime)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: adopt(runtime), range(2)))
        assert results[0] == results[1]
        sources = command(runtime, lambda ctx: [row for row in ctx.rows(m.BuildingMoraleVersion)
            if 'power' in row.definition['command']])
        assert len(sources) == 1
        frozen = rows(runtime)
        with pytest.raises(DomainError, match='不能重复采用'):
            adopt(runtime, 'another-key')
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_failed_adoption_after_observation_rolls_back_all_rows_and_allows_retry(tmp_path, monkeypatch):
    runtime = create(tmp_path, enabled=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            full(client, runtime)
        clock(runtime, 100)
        frozen = rows(runtime)
        original = Context.emit
        def fail(ctx, name, **payload):
            if name == morale.CHANGED and payload['origin'] == 'INPUTS':
                raise RuntimeError('Authored charging adoption failure')
            return original(ctx, name, **payload)
        with monkeypatch.context() as patch:
            patch.setattr(Context, 'emit', fail)
            with pytest.raises(RuntimeError, match='charging adoption failure'):
                adopt(runtime)
        assert rows(runtime) == frozen
        adopt(runtime)
        command(runtime, construction.history)
    finally:
        runtime.database.close()


def test_insufficient_drones_roll_back_new_charging_observation_and_full_delta(tmp_path):
    runtime = create(tmp_path)
    try:
        with TestClient(create_game_app(runtime)) as client:
            full(client, runtime)
            clock(runtime, 1)
            frozen = rows(runtime)
            response = post(client, runtime, 'accelerateSolution', {'slotId': 'output_b', 'cost': 500}, 'too-many')
            assert response.status_code == 409 and rows(runtime) == frozen
    finally:
        runtime.database.close()
