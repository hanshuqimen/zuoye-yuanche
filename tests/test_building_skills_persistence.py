"""Versioned adoption and original-route consumption, authored local accounts."""
import copy
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from skill_persistence_fixture import clock, make_runtime, tables
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_skills as skills
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_NATURAL_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    result = make_runtime(tmp_path)
    yield result
    result.database.close()


@pytest.fixture
def client(runtime):
    with TestClient(create_game_app(runtime)) as value:
        yield value


def full(client, runtime):
    response = client.post('/account/syncData', json={}, headers={'secret': runtime._test_token})
    assert response.status_code == 200
    return response.json()['user']


def adopt(runtime, key='skills-adopt'):
    return runtime.mutate(runtime._test_token, None, key, 'authored-skills-adoption', {},
        lambda ctx: skills.adopt(ctx, reason='Explicit authored fixed-skill boundary'), account_scoped=True)


def test_adoption_closes_old_work_without_refill_or_rewriting_prior_versions(runtime, client):
    clock(runtime, 100)
    before = full(client, runtime)
    old = command(runtime, lambda ctx: [(v.id, copy.deepcopy(v.definition)) for v in ctx.rows(m.BuildingMoraleVersion)])
    response = adopt(runtime)
    after = full(client, runtime)
    assert apply(before, response['playerDataDelta']) == after
    assert after['building']['chars']['1']['ap'] == before['building']['chars']['1']['ap'] == 9900
    assert after['building']['rooms']['MANUFACTURE']['output_b']['capacity'] == 4
    assert after['building']['rooms']['MANUFACTURE']['output_b']['buff'] == {'speed': 0.23, 'capacity': 2}
    assert after['building']['rooms']['TRADING']['output_c']['stockLimit'] == 3
    assert after['building']['rooms']['TRADING']['output_c']['next']['speed'] == 1.21
    assert command(runtime, lambda ctx: [(v.id, v.definition) for v in ctx.rows(m.BuildingMoraleVersion) if v.id in {i for i, _ in old}]) == old
    frozen = rows(runtime)
    assert adopt(runtime) == response and rows(runtime) == frozen


def test_elapsed_skill_work_reaches_original_collect_and_delivery_routes_and_survives_cold(runtime, client):
    full(client, runtime)
    adopt(runtime)
    clock(runtime, 200)
    user = full(client, runtime)
    assert user['building']['chars']['1']['ap'] == 9850
    assert user['building']['rooms']['MANUFACTURE']['output_b']['outputSolutionCnt'] == 2
    assert user['building']['rooms']['MANUFACTURE']['output_b']['processPoint'] == 46
    reply = client.post('/building/settleManufacture', json={'roomSlotIdList': ['output_b'], 'supplement': 0},
        headers={'secret': runtime._test_token, 'seqnum': 'collect'})
    assert reply.status_code == 200
    after = full(client, runtime)
    assert apply(user, reply.json()['playerDataDelta']) == after and after['inventory']['gold'] == 2
    clock(runtime, 8000)
    user = full(client, runtime)
    stock = user['building']['rooms']['TRADING']['output_c']['stock']
    assert stock and stock[0]['instId'] == 1
    reply = client.post('/building/deliveryOrder', json={'slotId': 'output_c', 'orderId': 1},
        headers={'secret': runtime._test_token, 'seqnum': 'delivery'})
    assert reply.status_code == 200
    after = full(client, runtime)
    assert apply(user, reply.json()['playerDataDelta']) == after and after['inventory'].get('gold', 0) == 0
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(runtime._test_token)['user'] == after and rows(cold) == frozen
    finally:
        cold.database.close()
    assert command(runtime, lambda ctx: morale.history(ctx)[0].definition['schema']) == 'building-production-morale-v4'


def post(client, runtime, path, body, key):
    return client.post('/building/' + path, json=body, headers={'secret': runtime._test_token, 'seqnum': key})


def test_without_explicit_adoption_new_schema_keeps_old_base_only_work(runtime, client):
    clock(runtime, 100)
    user = full(client, runtime)
    assert user['building']['chars']['1']['ap'] == 9900
    assert user['building']['rooms']['MANUFACTURE']['output_b']['buff'] == {'speed': 0.01, 'capacity': 0}
    assert user['building']['rooms']['MANUFACTURE']['output_b']['processPoint'] == 1
    assert command(runtime, lambda ctx: morale.history(ctx)[0].definition['schema']) == 'building-production-morale-v3'


def test_concurrent_adoption_same_key_has_one_new_source_and_cached_response(runtime, client):
    full(client, runtime)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: adopt(runtime), range(2)))
    assert replies[0] == replies[1]
    with runtime.database.transaction(write=False) as session:
        versions = session.query(m.BuildingMoraleVersion).all()
        assert sum('skills' in row.definition['command'] for row in versions) == 1
    frozen = rows(runtime)
    with pytest.raises(DomainError) as error:
        adopt(runtime, key='other-adoption')
    assert error.value.status == 409 and rows(runtime) == frozen


def test_shared_drones_use_skill_capacity_and_one_global_journal_without_advancing_ap(runtime, client):
    full(client, runtime)
    adopt(runtime)
    before = full(client, runtime)
    response = post(client, runtime, 'accelerateSolution', {'slotId': 'output_b', 'cost': 2}, 'factory-drone')
    assert response.status_code == 200
    middle = full(client, runtime)
    assert apply(before, response.json()['playerDataDelta']) == middle
    assert middle['building']['rooms']['MANUFACTURE']['output_b']['outputSolutionCnt'] == 3
    assert middle['building']['rooms']['MANUFACTURE']['output_b']['processPoint'] == 60
    response = post(client, runtime, 'accelerateOrder', {'slotId': 'output_c', 'orderId': 1, 'cost': 1}, 'trade-drone')
    assert response.status_code == 200
    after = full(client, runtime)
    assert apply(middle, response.json()['playerDataDelta']) == after
    assert after['building']['status']['labor']['value'] == before['building']['status']['labor']['value'] - 3
    assert after['building']['chars'] == before['building']['chars']
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(runtime._test_token)['user'] == after and rows(cold) == frozen
    finally:
        cold.database.close()


def test_native_batch_delivers_manufactured_gold_against_frozen_skilled_orders(runtime, client):
    full(client, runtime)
    adopt(runtime)
    clock(runtime, 16000)
    user = full(client, runtime)
    assert len(user['building']['rooms']['TRADING']['output_c']['stock']) == 2
    reply = post(client, runtime, 'settleManufacture', {'roomSlotIdList': ['output_b'], 'supplement': 0}, 'collect-for-batch')
    assert reply.status_code == 200
    before = full(client, runtime)
    assert before['inventory']['gold'] == 4
    money = command(runtime, lambda ctx: ctx.balance('4001'))
    reply = post(client, runtime, 'deliveryBatchOrder', {'slotList': ['output_c']}, 'batch')
    assert reply.status_code == 200
    after = full(client, runtime)
    assert apply(before, reply.json()['playerDataDelta']) == after and after['inventory'].get('gold', 0) == 0
    assert command(runtime, lambda ctx: ctx.balance('4001')) == money + 2000
    assert after['building']['rooms']['TRADING']['output_c']['stock'] == []
    frozen = rows(runtime)
    assert post(client, runtime, 'deliveryBatchOrder', {'slotList': ['output_c']}, 'batch').json() == reply.json()
    assert rows(runtime) == frozen


def test_management_adoption_requires_csrf_and_keeps_audit_and_duplicate_rejection_atomic(runtime, client):
    full(client, runtime)
    path = '/api/accounts/1/construction/skills/adopt'
    body = {'reason': 'Explicit fixed-skill management source'}
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        csrf = admin.get('/api/session').json()['csrf']
        frozen = rows(runtime)
        assert admin.post(path, json=body).status_code == 403 and rows(runtime) == frozen
        assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 200
        after = rows(runtime)
        assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 409 and rows(runtime) == after
        assert admin.get('/api/accounts/1/construction/skills').json()['adopted'] is True
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(action='adopt-building-skills').count() == 1


def test_failure_after_new_ap_boundary_rolls_back_every_row_and_allows_same_key_retry(runtime, client, monkeypatch):
    full(client, runtime)
    clock(runtime, 100)
    frozen = rows(runtime)
    original = Context.emit
    def fail(ctx, name, **payload):
        if name == morale.CHANGED and payload['origin'] == 'INPUTS':
            raise RuntimeError('Authored skill adoption failure after observation')
        return original(ctx, name, **payload)
    with monkeypatch.context() as patch:
        patch.setattr(Context, 'emit', fail)
        with pytest.raises(RuntimeError, match='skill adoption failure'):
            adopt(runtime)
    assert rows(runtime) == frozen
    assert adopt(runtime)['result'] == 0
    assert full(client, runtime)['building']['chars']['1']['ap'] == 9900


def test_new_local_sql_copy_keeps_skilled_frames_sources_queues_wallet_and_receipts(runtime, client, tmp_path):
    full(client, runtime)
    receipt = adopt(runtime)
    clock(runtime, 200)
    expected, frozen = full(client, runtime), rows(runtime)
    directory = tmp_path / 'new-local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    with sqlite3.connect(runtime.database.path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / runtime.database.path.name) as destination:
            source.backup(destination)
    accepted = AcceptedDataSnapshot(target, runtime._natural_reference.reference, expected_hash=runtime.settings.gamedata_hash)
    local = Runtime(runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    local._test_token = runtime._test_token
    try:
        assert local.sync(local._test_token)['user'] == expected and rows(local) == frozen
        assert adopt(local) == receipt and rows(local) == frozen
    finally:
        local.database.close()
    assert rows(runtime) == frozen


def test_0074_upgrade_changes_only_the_stamp_and_never_enables_skills(runtime):
    with sqlite3.connect(runtime.database.path) as db:
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_NATURAL_REVISION,))
    before = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        after = rows(cold)
        assert after.pop('alembic_version') == [(REVISION,)]
        before.pop('alembic_version')
        assert after == before
        assert not command(cold, lambda ctx: skills.inspect(ctx))['adopted']
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['old-stamp', 'catalog', 'qualification', 'extra-context', 'null-state', 'null-qualifications', 'event'])
def test_invalid_skill_source_is_rejected_before_cold_migration_and_any_write(runtime, client, damage):
    full(client, runtime)
    adopt(runtime)
    if damage == 'old-stamp':
        with sqlite3.connect(runtime.database.path) as db:
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_NATURAL_REVISION,))
    else:
        def alter(ctx):
            row = next(row for row in ctx.rows(m.BuildingMoraleVersion) if 'skills' in row.definition['command'])
            value = copy.deepcopy(row.definition)
            if damage == 'catalog':
                value['production']['skill_context']['catalog_hash'] = '0' * 64
            elif damage == 'qualification':
                value['production']['skill_context']['qualifications']['1']['level'] = 2
            elif damage == 'extra-context':
                value['production']['skill_context']['unmatched'] = True
            elif damage == 'null-state':
                value['production'] = None
            elif damage == 'null-qualifications':
                value['production']['skill_context']['qualifications'] = None
            else:
                value['command']['skills']['reason'] = 'Altered source after commit'
            row.definition, row.definition_hash = value, fingerprint(value)
            event = ctx.session.get(m.DomainEvent, row.event_id)
            if damage == 'event':
                event.payload = {**event.payload, 'sequence': 999}
            else:
                event.payload = {**event.payload, 'definition_hash': row.definition_hash}
        command(runtime, alter)
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def test_invalid_skill_restore_is_rejected_before_safety_backup_and_keeps_live_save(runtime, client, monkeypatch):
    from terralocal.server.services import backups

    full(client, runtime)
    adopt(runtime)
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261222T080000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_NATURAL_REVISION,))
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    monkeypatch.setattr(service, '_create', lambda *args, **kwargs: pytest.fail('Safety backup must follow admission'))
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='技能联合'):
        service.restore(path.name)
    assert rows(runtime) == frozen


def qualification_values(*, unknown=False):
    values = tables()
    building = values['building_data']
    upgraded = copy.deepcopy(building['buffs']['authored-0-0'])
    upgraded['buffId'] = 'authored-upgraded'
    upgraded['description'] = ('进驻制造站时，生产力+40%，未知条件' if unknown else
        '进驻制造站时，生产力+40%，仓库容量上限+2，心情每小时消耗-0.25')
    building['buffs'][upgraded['buffId']] = upgraded
    building['chars']['char_synthetic']['buffChar'][0]['buffData'].append(
        {'buffId': upgraded['buffId'], 'cond': {'phase': 0, 'level': 2}})
    return values


def test_changed_qualification_closes_old_interval_and_freezes_new_skill_without_rewriting_history(tmp_path):
    runtime = make_runtime(tmp_path, qualification_values())
    try:
        runtime.sync(runtime._test_token)
        adopt(runtime)
        old = command(runtime, lambda ctx: [(r.id, copy.deepcopy(r.definition)) for r in ctx.rows(m.BuildingMoraleVersion)])
        clock(runtime, 100)
        runtime.mutate(runtime._test_token, None, 'qualification', 'authored-qualification', {},
            lambda ctx: (setattr(ctx.operator(1), 'level', 2) or {}), account_scoped=True)
        clock(runtime, 200)
        user = runtime.sync(runtime._test_token)['user']
        node = user['building']['rooms']['MANUFACTURE']['output_b']
        assert node['outputSolutionCnt'] == 2 and node['processPoint'] == 66
        assert node['buff']['speed'] == 0.43 and user['building']['chars']['1']['ap'] == 9850
        assert command(runtime, lambda ctx: [(r.id, r.definition) for r in ctx.rows(m.BuildingMoraleVersion) if r.id in {i for i, _ in old}]) == old
        assert command(runtime, lambda ctx: morale.history(ctx)[0].definition['production']['skill_context']['qualifications']['1']['level']) == 2
    finally:
        runtime.database.close()


def test_new_unsupported_qualification_rejects_the_whole_mutation_and_old_observation(tmp_path):
    runtime = make_runtime(tmp_path, qualification_values(unknown=True))
    try:
        runtime.sync(runtime._test_token)
        adopt(runtime)
        clock(runtime, 100)
        frozen = rows(runtime)
        with pytest.raises(DomainError) as error:
            runtime.mutate(runtime._test_token, None, 'qualification', 'authored-qualification', {},
                lambda ctx: (setattr(ctx.operator(1), 'level', 2) or {}), account_scoped=True)
        assert error.value.status == 501 and rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_natural_first_owned_ap_source_survives_the_skilled_manufacture_only_trajectory(tmp_path):
    from natural_building_fixture import qualify, start

    runtime = start(tmp_path, tables())
    try:
        qualify(runtime)
        with TestClient(create_game_app(runtime)) as game:
            full(game, runtime)
            assert post(game, runtime, 'sync', {}, 'natural-entry').status_code == 200
            before = full(game, runtime)
            adopt(runtime)
            def gain(ctx):
                ctx.acquire_operator('char_staff_third')
                return {}
            reply = runtime.mutate(runtime._test_token, None, 'gain-third', 'authored-acquisition', {}, gain, account_scoped=True)
            after = full(game, runtime)
            assert after['building']['chars']['3']['ap'] == 43200
            assert after['building']['chars']['1'] == before['building']['chars']['1']
            assert apply(before, reply['playerDataDelta']) == after
            frozen = rows(runtime)
            cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
            try:
                assert cold.sync(runtime._test_token)['user'] == after and rows(cold) == frozen
            finally:
                cold.database.close()
    finally:
        runtime.database.close()


def test_natural_new_factory_and_trade_room_remain_skilled_and_need_no_second_adoption(tmp_path):
    from natural_building_fixture import qualify, start

    runtime = start(tmp_path, tables())
    try:
        qualify(runtime)
        with TestClient(create_game_app(runtime)) as game:
            full(game, runtime)
            assert post(game, runtime, 'sync', {}, 'natural-entry').status_code == 200
            adopt(runtime)
            command(runtime, lambda ctx: ctx.change_item('material', 40))
            full(game, runtime)
            for slot in ('lift_z', 'lift_a', 'output_a'):
                assert post(game, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'clear-' + slot).status_code == 200
            assert post(game, runtime, 'buildRoom', {'roomSlotId': 'output_a', 'roomId': 'POWER'}, 'power').status_code == 200
            for slot, kind in [('output_b', 'MANUFACTURE'), ('output_new', 'TRADING')]:
                assert post(game, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'clear-' + slot).status_code == 200
                assert post(game, runtime, 'buildRoom', {'roomSlotId': slot, 'roomId': kind}, 'build-' + slot).status_code == 200
            for slot, ident in [('output_b', 1), ('output_new', 2)]:
                assert post(game, runtime, 'assignChar', {'roomSlotId': slot, 'charInstIdList': [ident]}, 'assign-' + slot).status_code == 200
            assert post(game, runtime, 'changeManufactureSolution',
                {'roomSlotId': 'output_b', 'targetFormulaId': 'made-gold', 'solutionCount': 3}, 'plan').status_code == 200
            user = full(game, runtime)
            assert user['building']['rooms']['MANUFACTURE']['output_b']['capacity'] == 4
            assert user['building']['rooms']['MANUFACTURE']['output_b']['buff']['speed'] == 0.21
            assert user['building']['rooms']['TRADING']['output_new']['stockLimit'] == 3
            assert user['building']['rooms']['TRADING']['output_new']['next']['speed'] == 1.21
            assert command(runtime, lambda ctx: morale.history(ctx)[0].definition['schema']) == 'building-production-morale-v4'
    finally:
        runtime.database.close()
