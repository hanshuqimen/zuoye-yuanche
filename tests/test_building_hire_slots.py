"""Office-driven recruitment slots through native URLs and durable transactions."""
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hire_persistence_fixture import make_runtime, tables
from natural_building_fixture import command, qualify
from sqlalchemy import select
from test_social_shop import rows

from terralocal.server.domain import accounts, recruitment
from terralocal.server.domain import building_construction as construction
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


def post(office, route, body=None, key='office-test'):
    return office.client.post(route, json=body or {}, headers={'secret': office.token, 'seqnum': key})


def full(office):
    return office.runtime.sync(office.token)['user']


def states(user):
    return [slot['state'] for slot in user['recruit']['normal']['slots'].values()]


def initialize(office):
    before = full(office)
    response = post(office, '/gacha/syncNormalGacha')
    assert response.status_code == 200
    after = full(office)
    assert apply(before, response.json()['playerDataDelta']) == after
    return after


def upgrade(office, level):
    return post(office, '/building/upgradeRoom', {'roomSlotId': 'function_b', 'targetLevel': level}, 'office-up-' + str(level))


def unlocks(runtime):
    with runtime.database.transaction(write=False) as session:
        return list(session.scalars(select(m.DomainEvent.id).where(m.DomainEvent.event_type == 'RecruitOfficeSlotUnlocked')))


def test_office_does_not_initialize_recruitment_or_generate_refreshes_on_full_sync(office):
    frozen = rows(office.runtime)['recruit_slots']
    assert len(frozen) == 4
    with office.runtime.database.transaction(write=False) as session:
        assert all(row.available_tags == [] for row in session.scalars(select(m.RecruitSlot)))
    user = full(office)
    assert states(user) == [0, 0, 0, 0] and rows(office.runtime)['recruit_slots'] == frozen
    assert user['building']['rooms']['HIRE']['function_b']['refreshCount'] == 0
    assert states(initialize(office)) == [1, 1, 0, 0] and unlocks(office.runtime) == []


def test_both_office_levels_unlock_in_upgrade_delta_without_overwriting_tags_and_retries(office):
    user = initialize(office)
    tags = {key: slot['tags'] for key, slot in user['recruit']['normal']['slots'].items()}
    for level, expected in [(2, [1, 1, 1, 0]), (3, [1, 1, 1, 1])]:
        response = upgrade(office, level)
        assert response.status_code == 200
        after = full(office)
        assert states(after) == expected and apply(user, response.json()['playerDataDelta']) == after
        assert {key: slot['tags'] for key, slot in after['recruit']['normal']['slots'].items()} == tags
        frozen = rows(office.runtime)
        replay = upgrade(office, level)
        assert replay.json() == response.json() and rows(office.runtime) == frozen
        assert post(office, '/gacha/syncNormalGacha').status_code == 200
        assert rows(office.runtime) == frozen
        user = after
    assert len(unlocks(office.runtime)) == 2


def test_extra_slot_rejects_before_qualification_and_can_complete_a_real_recruitment_afterward(office):
    initialize(office)
    body = {'slotId': 3, 'tagList': [1], 'specialTagId': -1, 'duration': 600}
    before = rows(office.runtime)
    assert post(office, '/gacha/normalGacha', body, 'office-start-locked').status_code == 409
    assert rows(office.runtime) == before
    assert upgrade(office, 2).status_code == 200 and upgrade(office, 3).status_code == 200
    user = full(office)
    started = post(office, '/gacha/normalGacha', body, 'office-start')
    assert started.status_code == 200
    after = full(office)
    assert states(after)[3] == 2 and apply(user, started.json()['playerDataDelta']) == after
    boosted = post(office, '/gacha/boostNormalGacha', {'slotId': 3, 'buy': 0}, 'office-boost')
    assert boosted.status_code == 200
    user = full(office)
    result = post(office, '/gacha/finishNormalGacha', {'slotId': 3}, 'office-finish')
    assert result.status_code == 200 and result.json()['charGet']['charId'].startswith('char_office_')
    after = full(office)
    assert states(after)[3] == 1 and apply(user, result.json()['playerDataDelta']) == after
    frozen = rows(office.runtime)
    assert post(office, '/gacha/finishNormalGacha', {'slotId': 3}, 'office-finish').json() == result.json()
    assert rows(office.runtime) == frozen
    assert post(office, '/gacha/finishNormalGacha', {'slotId': 3}, 'office-finish-again').status_code == 409
    assert rows(office.runtime) == frozen


def test_unverified_nonzero_upgrade_cannot_grant_access_or_charge_the_extra_slot(tmp_path):
    runtime = make_runtime(tmp_path, delay=8)
    try:
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            initialize(office)
            frozen = rows(runtime)
            with pytest.raises(DomainError) as error:
                command(runtime, lambda ctx: construction.construct(ctx, 'function_b', 'HIRE', target_level=2))
            assert error.value.code == 'BUILDING_DURATION_UNVERIFIED' and error.value.status == 501
            assert rows(runtime) == frozen and states(full(office)) == [1, 1, 0, 0]
    finally:
        runtime.database.close()


def test_initial_story_gate_and_another_accounts_office_cannot_grant_extra_slots(tmp_path):
    runtime = make_runtime(tmp_path, level=3, story=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            assert states(initialize(office)) == [0, 0, 0, 0]
            qualify(runtime, stage='main_00-02', stars=3)
            assert states(initialize(office)) == [1, 1, 1, 1]
            with runtime.database.transaction() as session:
                other = accounts.create_account(session, runtime.data, 'Other')
                session.add(m.StageProgress(account_id=other.id, stage_id='main_00-02', stars=3, unlocked=True))
                token = accounts.login(session, runtime.settings, name='Other')['secret']
            outsider = SimpleNamespace(runtime=runtime, client=client, token=token)
            assert states(initialize(outsider)) == [1, 1, 0, 0]
            assert len(unlocks(runtime)) == 2
    finally:
        runtime.database.close()


def test_concurrent_sync_opens_each_slot_once_and_failed_command_rolls_back_all_rows(tmp_path):
    runtime = make_runtime(tmp_path, level=3)
    try:
        frozen = rows(runtime)
        def fail(ctx):
            recruitment.sync_slots(ctx)
            raise DomainError('INJECTED_OFFICE_FAILURE', 'Authored transaction rollback', 409)
        with pytest.raises(DomainError):
            runtime.mutate(runtime._test_token, None, 'office-rollback', 'office-test', {}, fail)
        assert rows(runtime) == frozen
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            with ThreadPoolExecutor(max_workers=3) as pool:
                responses = list(pool.map(lambda _: post(office, '/gacha/syncNormalGacha'), range(3)))
            assert all(response.status_code == 200 for response in responses)
            assert states(full(office)) == [1, 1, 1, 1] and len(unlocks(runtime)) == 2
    finally:
        runtime.database.close()


def test_missing_optional_office_source_preserves_the_old_two_slot_policy(tmp_path):
    values = tables()
    del values['building_data']['humanResourceLimit']
    runtime = make_runtime(tmp_path, level=3, values=values)
    try:
        assert runtime.building_hire_rules is None
        with TestClient(create_game_app(runtime)) as client:
            office = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            assert states(initialize(office)) == [1, 1, 0, 0] and unlocks(runtime) == []
    finally:
        runtime.database.close()


def test_unlocked_slots_results_and_receipts_survive_cold_open_and_new_local_sql_copy(office, tmp_path):
    initialize(office)
    assert upgrade(office, 2).status_code == 200
    receipt = upgrade(office, 3)
    assert receipt.status_code == 200
    expected, frozen = full(office), rows(office.runtime)
    cold = Runtime(office.runtime.settings, accepted_snapshot=office.runtime._natural_reference)
    try:
        assert cold.sync(office.token)['user'] == expected and rows(cold) == frozen
    finally:
        cold.database.close()
    directory = tmp_path / 'new-office-sql-copy'
    directory.mkdir()
    target = directory / 'cache' / office.runtime.settings.gamedata_hash
    shutil.copytree(office.runtime.data.directory, target)
    with sqlite3.connect(office.runtime.database.path.resolve().as_uri() + '?mode=ro', uri=True) as origin:
        with sqlite3.connect(directory / office.runtime.database.path.name) as destination:
            origin.backup(destination)
    accepted = AcceptedDataSnapshot(target, office.runtime._natural_reference.reference,
                                    expected_hash=office.runtime.settings.gamedata_hash)
    local = Runtime(office.runtime.settings.model_copy(update={'data_dir': directory}), accepted_snapshot=accepted)
    try:
        with TestClient(create_game_app(local)) as client:
            cloned = SimpleNamespace(runtime=local, client=client, token=office.token)
            assert full(cloned) == expected and rows(local) == frozen
            assert upgrade(cloned, 3).json() == receipt.json() and rows(local) == frozen
    finally:
        local.database.close()
    assert rows(office.runtime) == frozen
