"""Corrupt v5 sources are refused before migration; local SQL copies stay usable."""
import copy
import shutil
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from power_persistence_fixture import clock, command, create
from test_social_shop import rows

from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_production_state as production
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_SKILL_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


def checksum(row):
    values = {key: getattr(row, key) for key in cursor.FIELDS}
    values['production'] = row.production
    row.state_hash = cursor._hash(values)


@pytest.mark.parametrize('case', ['old-stamp', 'catalog', 'fraction', 'debit-cut', 'native-phase', 'native-value'])
def test_invalid_power_save_is_refused_before_any_cold_start_write(tmp_path, case):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1)
        command(runtime, lambda ctx: power.current(ctx, observe=True))
        with runtime.database.transaction() as session:
            if case == 'old-stamp':
                session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (BUILDING_SKILL_REVISION,))
            elif case.startswith('native-'):
                native = session.get(m.NativeBuildingAccount, 1)
                if case == 'native-phase':
                    native.labor_progress = 0
                else:
                    native.labor_value += 1
            else:
                point = session.get(m.BuildingMoraleCursor, 1)
                value = copy.deepcopy(point.production)
                context = value['power_context']
                if case == 'catalog':
                    context['catalog_hash'] = 'unmatched-power-source'
                elif case == 'fraction':
                    context['battery']['progress'] = {'numerator': 10, 'denominator': 8}
                else:
                    context['debit_cut'] = True
                point.production = value
                checksum(point)
        frozen = rows(runtime)
        with pytest.raises(ValueError):
            Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_consistent_new_phase_checksums_cannot_replace_the_legacy_initial_drone_balance(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        command(runtime, lambda ctx: power.adopt(ctx, reason='Cross-ledger initial balance check'))
        with runtime.database.transaction() as session:
            point = session.get(m.BuildingMoraleCursor, 1)
            root = session.get(m.BuildingMoraleVersion, point.version_id)
            definition = copy.deepcopy(root.definition)
            definition['command']['power']['context']['battery']['value'] += 1
            definition['production']['power_context']['battery']['value'] += 1
            root.definition, root.definition_hash = definition, fingerprint(definition)
            event = session.get(m.DomainEvent, root.event_id)
            event.payload = {**event.payload, 'definition_hash': root.definition_hash}
            point.production = copy.deepcopy(definition['production'])
            checksum(point)
            session.get(m.NativeBuildingAccount, 1).labor_value += 1
        frozen = rows(runtime)
        with pytest.raises(ValueError):
            Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()


def test_0075_upgrade_changes_only_the_stamp_and_never_adopts_power(tmp_path):
    runtime = create(tmp_path, enabled=False)
    try:
        with runtime.database.transaction() as session:
            session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (BUILDING_SKILL_REVISION,))
        before = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
        try:
            after = rows(cold)
            assert after.pop('alembic_version') == [(REVISION,)]
            assert after == {key: value for key, value in before.items() if key != 'alembic_version'}
            assert command(cold, lambda ctx: production.is_power(ctx.session.get(m.BuildingMoraleCursor, 1).production)) is False
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_new_local_sql_copy_preserves_full_user_exact_phase_and_cached_receipts(tmp_path):
    runtime = create(tmp_path)
    try:
        clock(runtime, 1)
        with TestClient(create_game_app(runtime)) as client:
            assert client.post('/account/syncData', json={}, headers={'secret': runtime._test_token}).status_code == 200
            body, headers = {'slotId': 'output_b', 'cost': 1}, {'secret': runtime._test_token, 'seqnum': 'copied-drone'}
            response = client.post('/building/accelerateSolution', json=body, headers=headers)
            assert response.status_code == 200
            user = client.post('/account/syncData', json={}, headers={'secret': runtime._test_token}).json()['user']
        frozen = rows(runtime)
        source, target = runtime.settings.data_dir, tmp_path / 'new-local-sql-copy'
        target.mkdir()
        for path in source.iterdir():
            if path.name.startswith(('terralocal.sqlite3', '.save-owner.')):
                continue
            shutil.copytree(path, target / path.name) if path.is_dir() else shutil.copy2(path, target / path.name)
        with closing(sqlite3.connect(runtime.database.path)) as original, closing(sqlite3.connect(target / 'terralocal.sqlite3')) as saved:
            original.backup(saved)
        accepted = AcceptedDataSnapshot(target / 'cache' / runtime.settings.gamedata_hash,
            runtime._natural_reference.reference, expected_hash=runtime.settings.gamedata_hash)
        settings = runtime.settings.model_copy(update={'data_dir': target})
        local = Runtime(settings, accepted_snapshot=accepted)
        try:
            assert local.sync(runtime._test_token)['user'] == user and rows(local) == frozen
            with TestClient(create_game_app(local)) as client:
                assert client.post('/building/accelerateSolution', json=body, headers=headers).json() == response.json()
            assert rows(local) == frozen and rows(runtime) == frozen
        finally:
            local.database.close()
    finally:
        runtime.database.close()
