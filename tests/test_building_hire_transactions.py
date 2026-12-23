"""Office tag refresh, room changes, concurrency and rejection atomicity."""
import copy
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hire_save_fixture import make_runtime
from natural_building_fixture import command
from test_building_hire_save import clock, full, node, post
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts
from terralocal.server.domain import building_hire as hiring
from terralocal.server.domain import building_hire_state as hire_state
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_power_ledger as power
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def office(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def initialize(office):
    assert post(office, '/gacha/syncNormalGacha', {}, 'office-init').status_code == 200


def events(runtime):
    return command(runtime, lambda ctx: [row.id for row in ctx.rows(m.DomainEvent) if row.event_type == hiring.EVENT])


def test_no_contacts_rejection_keeps_tags_ap_sources_receipts_and_all_tables(office):
    initialize(office)
    frozen = rows(office.runtime)
    response = post(office, '/gacha/refreshTags', {'slotId': 0}, 'no-contact')
    assert response.status_code == 409 and rows(office.runtime) == frozen and events(office.runtime) == []


def test_another_account_cannot_spend_the_owners_contacts(office):
    initialize(office)
    clock(office, 30)
    assert node(full(office))['refreshCount'] == 2
    with office.runtime.database.transaction() as session:
        actor = accounts.create_account(session, office.runtime.data, 'OtherOfficeQA').id
        session.add(m.StageProgress(account_id=actor, stage_id='main_00-02', stars=3, clear_count=1, unlocked=True))
        token = accounts.login(session, office.runtime.settings, name='OtherOfficeQA')['secret']
    other = SimpleNamespace(runtime=office.runtime, client=office.client, token=token)
    assert post(other, '/gacha/syncNormalGacha', {}, 'other-init').status_code == 200
    frozen = rows(office.runtime)
    assert post(other, '/gacha/refreshTags', {'slotId': 0}, 'other-refresh').status_code == 409
    assert rows(office.runtime) == frozen and events(office.runtime) == []
    assert node(full(office))['refreshCount'] == 2
    assert post(office, '/gacha/refreshTags', {'slotId': 0}, 'owner-refresh').status_code == 200
    assert node(full(office))['refreshCount'] == 1


def test_a_refresh_source_changed_after_validation_is_not_hidden_by_the_request_memo(office):
    initialize(office)
    clock(office, 30)
    assert post(office, '/gacha/refreshTags', {'slotId': 0}, 'source-to-damage').status_code == 200
    frozen = rows(office.runtime)
    with office.runtime.database.transaction() as session:
        ctx = Context(session, office.runtime.data, 1)
        morale.history(ctx)
        event = next(row for row in ctx.rows(m.DomainEvent) if row.event_type == hiring.EVENT)
        value = copy.deepcopy(event.payload)
        value['seed'] = True
        event.payload = value
        session.flush()
        with pytest.raises(DomainError) as error:
            morale.history(ctx)
        assert error.value.code == 'BUILDING_STATE'
        assert any(isinstance(cause, DomainError) and cause.code == 'BUILDING_HIRE_STATE_INVALID'
                   for cause in (error.value.__cause__, getattr(error.value.__cause__, '__cause__', None)))
        session.rollback()
    assert rows(office.runtime) == frozen


def test_a_newly_recruited_operator_keeps_the_contact_source_and_starts_with_no_fabricated_ap(office):
    initialize(office)
    clock(office, 10)
    user = full(office)
    before_ops = set(user['building']['chars'])
    assert node(user)['refreshCount'] == 1
    for key, path, body in [
        ('recruit-new', '/gacha/normalGacha', {'slotId': 0, 'tagList': [], 'duration': 600}),
        ('boost-new', '/gacha/boostNormalGacha', {'slotId': 0, 'buy': 0}),
        ('finish-new', '/gacha/finishNormalGacha', {'slotId': 0}),
    ]:
        response = post(office, path, body, key)
        assert response.status_code == 200
        after = full(office)
        assert apply(user, response.json()['playerDataDelta']) == after
        assert node(after)['refreshCount'] == 1 and node(after)['processPoint'] == 0
        user = after
    new_ops = set(user['building']['chars']) - before_ops
    assert len(new_ops) == 1
    assert user['building']['chars'][new_ops.pop()]['ap'] == 0


def test_two_instant_refreshes_cost_exactly_two_and_cannot_consume_an_empty_pool(office):
    initialize(office)
    clock(office, 30)
    before = full(office)
    for key, expected in [('first', 1), ('second', 0)]:
        response = post(office, '/gacha/refreshTags', {'slotId': 0}, key)
        assert response.status_code == 200
        after = full(office)
        assert apply(before, response.json()['playerDataDelta']) == after
        assert node(after)['refreshCount'] == expected and node(after)['processPoint'] == 0
        assert command(office.runtime, lambda ctx: manufacture._point(ctx)[2]['workers']['1']['ap']) == 980
        before = after
    frozen = rows(office.runtime)
    assert post(office, '/gacha/refreshTags', {'slotId': 0}, 'third').status_code == 409
    assert rows(office.runtime) == frozen and len(events(office.runtime)) == 2


def test_busy_locked_malformed_and_unknown_fields_never_spend_contacts(office):
    initialize(office)
    clock(office, 30)
    full(office)
    assert post(office, '/gacha/normalGacha', {'slotId': 0, 'duration': 600, 'tagList': [1]}, 'busy-start').status_code == 200
    for body, expected in [({'slotId': 0}, 409), ({'slotId': 2}, 409), ({'slotId': True}, 422),
                           ({'slotId': '0'}, 422), ({'slotId': 4}, 422), ({'slotId': 1, 'seed': 1}, 422)]:
        frozen = rows(office.runtime)
        assert post(office, '/gacha/refreshTags', body, 'reject-' + str(body)).status_code == expected
        assert rows(office.runtime) == frozen
    assert node(full(office))['refreshCount'] == 2 and events(office.runtime) == []


def test_refresh_receipt_is_account_scoped_across_a_new_login(office):
    initialize(office)
    clock(office, 30)
    full(office)
    original = post(office, '/gacha/refreshTags', {'slotId': 0}, 'persistent-refresh')
    assert original.status_code == 200
    with office.runtime.database.transaction() as session:
        token = accounts.login(session, office.runtime.settings, name='Doctor')['secret']
    relogged = SimpleNamespace(runtime=office.runtime, client=office.client, token=token)
    frozen = rows(office.runtime)
    replay = post(relogged, '/gacha/refreshTags', {'slotId': 0}, 'persistent-refresh')
    assert replay.json() == original.json() and rows(office.runtime) == frozen and len(events(office.runtime)) == 1


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_requests_have_only_one_debit_when_one_contact_exists(office, same_key):
    initialize(office)
    clock(office, 10)
    assert node(full(office))['refreshCount'] == 1
    keys = ['shared'] * 3 if same_key else ['different-' + str(i) for i in range(3)]
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda key: post(office, '/gacha/refreshTags', {'slotId': 0}, key), keys))
    assert sorted(response.status_code for response in responses) == ([200] * 3 if same_key else [200, 409, 409])
    if same_key:
        assert all(response.json() == responses[0].json() for response in responses)
    assert node(full(office))['refreshCount'] == 0 and len(events(office.runtime)) == 1


def test_failure_after_tag_and_event_creation_rolls_back_everything_and_allows_same_key_retry(office, monkeypatch):
    initialize(office)
    clock(office, 30)
    full(office)
    frozen = rows(office.runtime)
    def fail(*args, **kwargs):
        raise RuntimeError('Authored office failure after tag/event change')
    with monkeypatch.context() as patch:
        patch.setattr(hiring, '_commit', fail)
        with pytest.raises(RuntimeError, match='Authored office failure'):
            office.runtime.mutate(office.token, None, 'retry-after-failure', 'recruit-refresh-tags', {'slotId': 0},
                lambda ctx: hiring.refresh_tags(ctx, 0), account_scoped=True)
    assert rows(office.runtime) == frozen and events(office.runtime) == []
    assert post(office, '/gacha/refreshTags', {'slotId': 0}, 'retry-after-failure').status_code == 200
    assert node(full(office))['refreshCount'] == 1 and len(events(office.runtime)) == 1


def test_management_combined_adoption_is_csrf_protected_zero_based_and_audited_once(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as admin:
            csrf = admin.get('/api/session').json()['csrf']
            path, body = '/api/accounts/1/construction/hire/adopt', {'reason': 'Explicit audited office adoption'}
            frozen = rows(runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(runtime) == frozen
            assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 200
            after = rows(runtime)
            assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 409
            assert rows(runtime) == after
            assert admin.get('/api/accounts/1/construction/hire').json()['context']['rooms']['function_b']['pool']['count'] == 0
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.AuditLog).filter_by(account_id=1, action='adopt-building-hire').count() == 1
    finally:
        runtime.database.close()


def test_adoption_from_existing_power_keeps_old_work_and_does_not_refill_ap(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False, staffed=False)
    try:
        command(runtime, lambda ctx: power.adopt(ctx, reason='Existing shared charging source'))
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            clock(office, 5)
            full(office)
            before = command(runtime, lambda ctx: manufacture._point(ctx)[2]['workers']['1']['ap'])
            command(runtime, lambda ctx: hiring.adopt(ctx, reason='Preserve existing v5 and elapsed work'))
            assert command(runtime, lambda ctx: manufacture._point(ctx)[2]['workers']['1']['ap']) == before == 1000
            runtime.mutate(office.token, None, 'hire-staff', 'qa-office-staff', {},
                           lambda ctx: staffing.assign(ctx, 'function_b', [1]))
            assert node(full(office))['refreshCount'] == 0
            clock(office, 15)
            assert node(full(office))['refreshCount'] == 1
    finally:
        runtime.database.close()


def test_newly_constructed_office_has_a_room_bound_zero_source_before_first_staffing(tmp_path):
    runtime = make_runtime(tmp_path, office_present=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            before = full(office)
            built = post(office, '/building/buildRoom', {'roomSlotId': 'function_b', 'roomId': 'HIRE'}, 'new-office')
            assert built.status_code == 200
            after = full(office)
            assert apply(before, built.json()['playerDataDelta']) == after
            assert node(after)['refreshCount'] == 0 and node(after)['speed'] == 0
            initializations = command(runtime, lambda ctx: [r.definition['command']['hire'] for r in ctx.rows(m.BuildingMoraleVersion)
                if r.definition['command'].get('hire', {}).get('op') == 'INITIALIZE'])
            assert len(initializations) == 1
            runtime.mutate(office.token, None, 'staff-new-office', 'qa-office-staff', {},
                           lambda ctx: staffing.assign(ctx, 'function_b', [1]))
            clock(office, 10)
            assert node(full(office))['refreshCount'] == 1
    finally:
        runtime.database.close()


def test_room_upgrade_preserves_exact_partial_contact_and_updates_its_real_speed(office):
    initialize(office)
    clock(office, 5)
    before = full(office)
    assert node(before)['processPoint'] == 45.5
    upgraded = post(office, '/building/upgradeRoom', {'roomSlotId': 'function_b', 'targetLevel': 2}, 'upgrade-with-progress')
    assert upgraded.status_code == 200
    after = full(office)
    assert apply(before, upgraded.json()['playerDataDelta']) == after
    assert node(after)['processPoint'] == 45.5 and node(after)['refreshCount'] == 0 and node(after)['speed'] == 14.3
    point = command(office.runtime, lambda ctx: manufacture._point(ctx))
    assert hire_state.unpack(office.runtime.data, point[1].production['hire_context'])['function_b']['pool'].progress == F(91, 2)


def test_cold_and_new_local_sql_copy_preserve_contacts_tags_and_cached_refresh_receipt(office, tmp_path):
    initialize(office)
    clock(office, 30)
    full(office)
    receipt = post(office, '/gacha/refreshTags', {'slotId': 0}, 'saved-refresh')
    assert receipt.status_code == 200
    expected, frozen = full(office), rows(office.runtime)
    cold = Runtime(office.runtime.settings, accepted_snapshot=office.runtime._natural_reference)
    try:
        assert cold.sync(office.token)['user'] == expected and rows(cold) == frozen
    finally:
        cold.database.close()
    directory = tmp_path / 'new-office-save-sql'
    directory.mkdir()
    target = directory / 'cache' / office.runtime.settings.gamedata_hash
    shutil.copytree(office.runtime.data.directory, target)
    with sqlite3.connect(office.runtime.database.path.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(directory / office.runtime.database.path.name) as destination:
            source.backup(destination)
    accepted = AcceptedDataSnapshot(target, office.runtime._natural_reference.reference,
                                    expected_hash=office.runtime.settings.gamedata_hash)
    local = Runtime(office.runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    try:
        with TestClient(create_game_app(local)) as client:
            restored = SimpleNamespace(runtime=local, client=client, token=office.token)
            assert full(restored) == expected and rows(local) == frozen
            assert post(restored, '/gacha/refreshTags', {'slotId': 0}, 'saved-refresh').json() == receipt.json()
            assert rows(local) == frozen
    finally:
        local.database.close()
    assert rows(office.runtime) == frozen
