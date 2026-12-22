"""Natural-source admission, transaction boundaries and existing-save continuity."""
import copy
import shutil
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_natural import client as client
from test_building_natural import enter, full, post
from test_building_natural import runtime as runtime
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_natural as natural
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_TRADING_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


def gain(runtime):
    def action(ctx):
        ctx.acquire_operator('char_staff_third')
        return {}
    return runtime.mutate(runtime._test_token, None, 'new-owned', 'authored-acquisition', {}, action, account_scoped=True)


def test_cold_and_new_local_sql_keep_traffic_first_ownership_full_user_and_receipts(runtime, client, tmp_path):
    enter(client, runtime)
    entry = post(client, runtime, 'sync').json()
    command(runtime, lambda ctx: ctx.change_item('material', 20))
    full(client, runtime)
    for slot in ('lift_z', 'lift_a', 'hall_a'):
        assert post(client, runtime, 'cleanRoomSlot', {'roomSlotId': slot}, 'clear-' + slot).status_code == 200
    gain(runtime)
    expected = full(client, runtime)
    frozen = rows(runtime)
    assert len(frozen) == 138
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        assert cold.sync(runtime._test_token)['user'] == expected and rows(cold) == frozen
        with TestClient(create_game_app(cold)) as cold_client:
            assert post(cold_client, runtime, 'sync').json() == entry
        assert rows(cold) == frozen
    finally:
        cold.database.close()
    directory = tmp_path / 'new-local-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / runtime.settings.gamedata_hash
    shutil.copytree(runtime.data.directory, target)
    with sqlite3.connect(runtime.settings.database_path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / runtime.settings.database_path.name) as destination:
            source.backup(destination)
    accepted = AcceptedDataSnapshot(target, runtime._natural_reference.reference,
        expected_hash=runtime.settings.gamedata_hash)
    local = Runtime(runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    try:
        assert local.sync(runtime._test_token)['user'] == expected and rows(local) == frozen
    finally:
        local.database.close()
    assert rows(runtime) == frozen


def test_0073_upgrade_adds_only_empty_source_table_and_stamp(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_natural_sources')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_TRADING_REVISION,))
    frozen = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    try:
        after = rows(cold)
        assert after.pop('building_natural_sources') == []
        assert after.pop('alembic_version') == [(REVISION,)]
        frozen.pop('alembic_version')
        assert after == frozen
        with cold.database.transaction(write=False) as session:
            assert session.get(m.NativeBuildingAccount, 1) is None
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['uid', 'catalog', 'null-definition', 'extra-definition', 'gate',
    'initial-member', 'initial-ap', 'event', 'orphan-event', 'missing-source', 'missing-table', 'old-stamp',
    'undeclared-grant', 'grant-source'])
def test_bad_source_or_first_ap_is_rejected_cold_without_database_writes(runtime, client, damage):
    enter(client, runtime)
    if damage in {'undeclared-grant', 'grant-source'}:
        gain(runtime)
    if damage in {'missing-table', 'old-stamp', 'undeclared-grant'}:
        with sqlite3.connect(runtime.settings.database_path) as db:
            if damage == 'missing-table':
                db.execute('DROP TABLE building_natural_sources')
            else:
                db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_TRADING_REVISION,))
    else:
        def alter(ctx):
            row = ctx.session.get(m.BuildingNaturalSource, 1)
            event = ctx.session.get(m.DomainEvent, row.event_id)
            if damage == 'uid':
                row.uid = 'different-account'
            elif damage == 'catalog':
                row.catalog_hash = '7' * 64
            elif damage == 'event':
                event.payload = {**event.payload, 'source_id': 'not-the-source'}
            elif damage == 'orphan-event':
                ctx.emit(natural.EVENT, **copy.deepcopy(event.payload))
            elif damage == 'missing-source':
                ctx.session.delete(row)
            elif damage == 'initial-ap':
                root = ctx.session.get(m.BuildingMoraleVersion, row.definition['root_morale_id'])
                value = copy.deepcopy(root.definition)
                value['frame']['workers']['1']['ap']['numerator'] -= 1
                root.definition, root.definition_hash = value, fingerprint(value)
                root_event = ctx.session.get(m.DomainEvent, root.event_id)
                root_event.payload = {**root_event.payload, 'definition_hash': root.definition_hash}
            elif damage == 'grant-source':
                grant = next(v for v in ctx.rows(m.BuildingMoraleVersion) if 'natural_ap' in v.definition['command'])
                value = copy.deepcopy(grant.definition)
                value['command']['natural_ap']['source_id'] = '00000000-0000-4000-8000-000000000000'
                grant.definition, grant.definition_hash = value, fingerprint(value)
                grant_event = ctx.session.get(m.DomainEvent, grant.event_id)
                grant_event.payload = {**grant_event.payload, 'definition_hash': grant.definition_hash}
            else:
                value = copy.deepcopy(row.definition)
                if damage == 'null-definition':
                    value = None
                elif damage == 'extra-definition':
                    value['unmatched'] = True
                elif damage == 'gate':
                    value['gate']['stars'] = 0
                else:
                    value['initial_members'][0]['gained_at'] += 1
                row.definition, row.definition_hash = value, fingerprint(value)
                event.payload = {**event.payload, 'definition_hash': row.definition_hash}
        command(runtime, alter)
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def test_declared_empty_source_table_requires_all_columns_before_migration(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_natural_sources')
        db.execute('CREATE TABLE building_natural_sources(account_id INTEGER PRIMARY KEY)')
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='初始来源'):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def test_same_entry_key_is_account_scoped_and_polling_cannot_refill_or_add_versions(runtime, client):
    first = enter(client, runtime)
    def second_account(ctx):
        account = accounts.create_account(ctx.session, ctx.data, 'SecondDoctor')
        ctx.session.add(m.StageProgress(account_id=account.id, stage_id=ctx.data.building_natural_catalog.stage_id,
            stars=1, clear_count=1, unlocked=True))
        return accounts.login(ctx.session, runtime.settings, name='SecondDoctor')['secret']
    token = command(runtime, second_account)
    runtime.sync(token)
    second = runtime.mutate(token, None, 'base-entry', 'training-sync', {}, natural.enter, account_scoped=True)
    assert second['result'] == 0
    frozen = rows(runtime)
    assert runtime.sync(runtime._test_token)['user'] == first
    runtime.sync(token)
    assert rows(runtime) == frozen
    with runtime.database.transaction(write=False) as session:
        sources = session.query(m.BuildingNaturalSource).order_by(m.BuildingNaturalSource.account_id).all()
        assert len(sources) == 2 and sources[0].id != sources[1].id and sources[0].uid != sources[1].uid
        members = [{member['id'] for member in source.definition['initial_members']} for source in sources]
        assert members[0].isdisjoint(members[1])


def test_admin_grant_uses_first_owned_ap_and_keeps_an_audit_record(runtime, client):
    before = enter(client, runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
        csrf = admin.get('/api/session').json()['csrf']
        response = admin.post('/api/gm', json={'accountId': 1, 'action': 'grant-operator', 'id': 'char_staff_third'},
            headers={'x-csrf-token': csrf})
    assert response.status_code == 200
    after = full(client, runtime)
    assert after['building']['chars']['3']['ap'] == 43200
    assert after['building']['chars']['1'] == before['building']['chars']['1']
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.AuditLog).filter_by(action='grant-operator').count() == 1


def test_invalid_natural_source_restore_is_rejected_before_safety_backup_or_live_replacement(runtime, client, monkeypatch):
    from terralocal.server.services import backups

    enter(client, runtime)
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261222T040000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM building_natural_sources')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    monkeypatch.setattr(service, '_create', lambda *args, **kwargs: pytest.fail('Safety backup must not precede admission'))
    frozen = rows(runtime)
    with pytest.raises(ValueError, match='初始来源'):
        service.restore(path.name)
    assert rows(runtime) == frozen


@pytest.mark.parametrize('checkpoint', ['base', 'morale', 'source-event', 'manufacture'])
def test_entry_failure_rolls_back_base_ap_sources_audit_wallet_and_receipt(runtime, client, monkeypatch, checkpoint):
    from natural_building_fixture import qualify

    qualify(runtime)
    full(client, runtime)
    frozen = rows(runtime)
    with monkeypatch.context() as patch:
        if checkpoint in {'base', 'source-event'}:
            original = Context.emit
            def fail(ctx, name, **payload):
                if name == (construction.PREPARED if checkpoint == 'base' else natural.EVENT):
                    raise RuntimeError('Authored natural entry checkpoint')
                return original(ctx, name, **payload)
            patch.setattr(Context, 'emit', fail)
        else:
            module, name = (morale, 'prepare') if checkpoint == 'morale' else (manufacture, 'adopt')
            original = getattr(module, name)
            def fail(*args, **kwargs):
                original(*args, **kwargs)
                raise RuntimeError('Authored natural entry checkpoint')
            patch.setattr(module, name, fail)
        with pytest.raises(RuntimeError, match='natural entry checkpoint'):
            post(client, runtime, 'sync')
    assert rows(runtime) == frozen
    assert post(client, runtime, 'sync').status_code == 200
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingNaturalSource).count() == 1


@pytest.mark.parametrize('damage', ['missing-source', 'orphan-event'])
def test_live_missing_or_extra_source_event_is_rejected_without_committing_observation(runtime, client, damage):
    enter(client, runtime)
    def alter(ctx):
        source = ctx.session.get(m.BuildingNaturalSource, 1)
        if damage == 'missing-source':
            ctx.session.delete(source)
        else:
            event = ctx.session.get(m.DomainEvent, source.event_id)
            ctx.emit(natural.EVENT, **copy.deepcopy(event.payload))
    command(runtime, alter)
    frozen = rows(runtime)
    with pytest.raises(DomainError) as error:
        runtime.sync(runtime._test_token)
    assert error.value.status == 503 and rows(runtime) == frozen
