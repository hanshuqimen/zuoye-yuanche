"""Per-slot starter gifts, legacy boundary, atomicity and immutable provenance."""
import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from construction_fixture import tables
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_building_construction_transactions import construct, start_runtime
from test_building_control import prepare
from test_social_shop import rows

from terralocal.server.domain import building_construction as building
from terralocal.server.domain import building_initial_furniture as initial
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_initial_furniture import InitialFurnitureCatalog, validate_table
from terralocal.server.gamedata.building_initial_furniture import catalog as compile_catalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

REWARDS = [{'id': 'authored_starter_a', 'type': 'FURN', 'count': 2},
           {'id': 'authored_starter_b', 'type': 'FURN', 'count': 1}]


def catalog(values=None):
    return InitialFurnitureCatalog((values or tables())['building_data'], data_hash='authored-initial-v1')


def test_definition_counts_each_placement_and_returned_quotes_are_independent():
    source = catalog()
    quote = source.quote()
    assert quote['items'] == REWARDS and len(quote['placements']) == 3
    assert quote['prefab_id'] == 'authored_dorm'
    quote['items'][0]['count'] = 999
    quote['placements'][0]['xOffset'] = 999
    assert source.quote()['items'] == REWARDS and source.quote()['placements'][0]['xOffset'] == 1


@pytest.mark.parametrize('bad', ['prefab', 'size', 'missing_item', 'empty', 'duplicate', 'coordinate', 'bool_rarity', 'wrong_default'])
def test_malformed_default_sources_are_rejected(bad):
    values = tables()
    table = values['building_data']
    placements = table['customData']['defaultFurnitures']['authored_dorm']
    if bad == 'prefab':
        table['rooms']['DORMITORY']['defaultPrefabId'] = 'absent'
    elif bad == 'size':
        table['prefabs']['authored_dorm']['size']['col'] = 9
    elif bad == 'missing_item':
        del table['customData']['furnitures']['authored_starter_a']
    elif bad == 'empty':
        placements.clear()
    elif bad == 'duplicate':
        placements.append(copy.deepcopy(placements[0]))
    elif bad == 'coordinate':
        placements[0]['yOffset'] = True
    elif bad == 'bool_rarity':
        table['customData']['furnitures']['authored_starter_a']['rarity'] = True
    else:
        placements[0]['defaultPrefabId'] = 'other'
    with pytest.raises(ValueError):
        catalog(values)


def test_absent_optional_source_does_not_fabricate_a_default_set():
    values = tables()['building_data']
    del values['customData']['defaultFurnitures']
    assert validate_table(values) is None


def test_partial_building_data_does_not_advertise_starter_construction_support():
    assert compile_catalog(SimpleNamespace(construction_catalog=None)) is None


def gifts(runtime):
    with runtime.database.transaction(write=False) as session:
        return {r.item_id: r.count for r in session.query(m.OwnedFurniture).filter_by(account_id=1)}


def sources(runtime):
    with runtime.database.transaction(write=False) as session:
        return [(r.event_type, copy.deepcopy(r.payload)) for r in session.query(m.DomainEvent).filter(
            m.DomainEvent.account_id == 1, m.DomainEvent.event_type.in_(initial.EVENTS)).order_by(m.DomainEvent.id)]


def test_new_dorm_grants_exact_items_once_with_the_construction_and_relogin_receipt(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        before = rows(runtime)
        response = construct(runtime, 'dorm_a', 'DORMITORY', key='starter')
        assert gifts(runtime) == {'authored_starter_a': 2, 'authored_starter_b': 1}
        assert [kind for kind, _ in sources(runtime)] == [initial.TRACKED, initial.GRANTED]
        with runtime.database.transaction(write=False) as session:
            gift = session.query(m.DomainEvent).filter_by(account_id=1, event_type=initial.GRANTED).one()
            version = session.get(m.BuildingRoomVersion, response['room_version_id'])
            assert gift.payload['version_id'] == version.id and gift.payload['definition_hash'] == version.definition_hash
            assert version.definition[initial.MARKER]['eligible'] is True
            assert gift.payload['definition']['items'] == REWARDS
            assert session.get(m.InventoryItem, (1, 'material')).count == 499
            assert session.get(m.NativeBuildingAccount, 1).labor_value == 47
        assert all(row in rows(runtime)['building_room_versions'] for row in before['building_room_versions'])
        after = rows(runtime)
        assert construct(runtime, 'dorm_a', 'DORMITORY', key='starter') == response and rows(runtime) == after
        with runtime.database.transaction() as session:
            from terralocal.server.domain import accounts

            runtime._test_token = accounts.login(session, runtime.settings, name='Doctor')['secret']
        after = rows(runtime)
        assert construct(runtime, 'dorm_a', 'DORMITORY', key='starter') == response and rows(runtime) == after
        with pytest.raises(DomainError) as failure:
            construct(runtime, 'dorm_a', 'DORMITORY', key='again')
        assert failure.value.status == 409 and rows(runtime) == after
    finally:
        runtime.database.close()


def test_second_new_slot_gets_its_own_set_while_old_seeded_dorm_is_not_backfilled(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime, dorm=True)
        before = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        cold.database.close()
        assert rows(runtime) == before and gifts(runtime) == {}
        construct(runtime, 'central', 'CONTROL', 2, key='existing-dorm-control')
        construct(runtime, 'output_a', 'POWER', 2, key='more-power')
        construct(runtime, 'dorm_b', 'DORMITORY', key='new-slot')
        assert gifts(runtime) == {'authored_starter_a': 2, 'authored_starter_b': 1}
        assert [payload['slot_id'] for kind, payload in sources(runtime) if kind == initial.GRANTED] == ['dorm_b']
        assert all(row in rows(runtime)['building_room_versions'] for row in before['building_room_versions'])
    finally:
        runtime.database.close()


def test_two_new_slots_receive_two_sets_instead_of_an_account_wide_once_flag(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        construct(runtime, 'dorm_a', 'DORMITORY')
        construct(runtime, 'central', 'CONTROL', 2)
        construct(runtime, 'output_a', 'POWER', 2)
        construct(runtime, 'dorm_b', 'DORMITORY')
        assert gifts(runtime) == {'authored_starter_a': 4, 'authored_starter_b': 2}
        assert len(sources(runtime)) == 3
    finally:
        runtime.database.close()


def test_native_delta_and_cold_start_keep_furniture_and_all_sources(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        with TestClient(create_game_app(runtime)) as client:
            user = runtime.sync(runtime._test_token)['user']
            response = client.post('/building/buildRoom', json={'roomSlotId': 'dorm_a', 'roomId': 'DORMITORY'},
                headers={'secret': runtime._test_token, 'seqnum': 'starter-native'})
            assert response.status_code == 200
            expected = runtime.sync(runtime._test_token)['user']
            assert apply(user, response.json()['playerDataDelta']) == expected
            assert expected['building']['furniture']['authored_starter_a'] == {'count': 2, 'inUse': 0}
        before = rows(runtime)
        cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        try:
            assert rows(cold) == before and cold.sync(runtime._test_token)['user'] == expected
            assert rows(cold) == before
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


@pytest.mark.parametrize('when', [initial.TRACKED, initial.GRANTED])
def test_failure_during_tracking_or_after_gift_has_no_partial_rows(tmp_path, monkeypatch, when):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        emit = Context.emit

        def fail(ctx, name, **payload):
            emit(ctx, name, **payload)
            if name == when:
                raise RuntimeError('Authored starter failure')

        before = rows(runtime)
        monkeypatch.setattr(Context, 'emit', fail)
        with pytest.raises(RuntimeError, match='Authored starter failure'):
            construct(runtime, 'dorm_a', 'DORMITORY')
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_missing_catalog_refuses_before_any_durable_charge(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        runtime.data.initial_furniture_catalog = None
        before = rows(runtime)
        with pytest.raises(DomainError) as failure:
            construct(runtime, 'dorm_a', 'DORMITORY')
        assert failure.value.code == 'BUILDING_INITIAL_FURNITURE_UNVERIFIED' and failure.value.status == 501
        assert rows(runtime) == before
    finally:
        runtime.database.close()


def test_invalid_default_catalog_is_rejected_before_opening_a_database(tmp_path):
    values = tables()
    values['building_data']['customData']['defaultFurnitures']['authored_dorm'][0]['furnitureId'] = 'missing'
    settings, snapshot = accepted_authored_snapshot(tmp_path, values)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=snapshot)
    assert not settings.database_path.exists()


def test_account_scoped_receipts_and_initial_sets_are_independent(tmp_path):
    from terralocal.server.domain import accounts

    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        first = construct(runtime, 'dorm_a', 'DORMITORY', key='shared-starter')
        first_items = gifts(runtime)
        with runtime.database.transaction() as session:
            actor = accounts.create_account(session, runtime.data, 'OtherStarter')
            second_id = actor.id
            Context(session, runtime.data, second_id).change_item('material', 500)
            runtime._test_token = accounts.login(session, runtime.settings, name=actor.name)['secret']
        prepare(runtime, account_id=second_id)
        second = construct(runtime, 'dorm_a', 'DORMITORY', key='shared-starter')
        assert first['room_version_id'] != second['room_version_id'] and gifts(runtime) == first_items
        with runtime.database.transaction(write=False) as session:
            assert {r.item_id: r.count for r in session.query(m.OwnedFurniture).filter_by(account_id=second_id)} == first_items
            assert session.query(m.DomainEvent).filter_by(account_id=second_id, event_type=initial.GRANTED).count() == 1
    finally:
        runtime.database.close()


def test_concurrent_same_build_key_never_duplicates_a_set(tmp_path):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: construct(runtime, 'dorm_a', 'DORMITORY', key='parallel-starter'), range(2)))
        assert results[0] == results[1] and gifts(runtime) == {'authored_starter_a': 2, 'authored_starter_b': 1}
        assert len(sources(runtime)) == 2
    finally:
        runtime.database.close()


@pytest.mark.parametrize('corruption', ['drop_grant', 'drop_tracker', 'wrong_cut', 'wrong_quantity', 'wrong_slot', 'missing_marker'])
def test_invalid_source_or_marker_is_rejected_without_mutating_save(tmp_path, corruption):
    runtime = start_runtime(tmp_path)
    try:
        prepare(runtime)
        result = construct(runtime, 'dorm_a', 'DORMITORY')
        with runtime.database.transaction() as session:
            tracker = session.query(m.DomainEvent).filter_by(account_id=1, event_type=initial.TRACKED).one()
            grant = session.query(m.DomainEvent).filter_by(account_id=1, event_type=initial.GRANTED).one()
            if corruption == 'drop_grant':
                session.delete(grant)
            elif corruption == 'drop_tracker':
                session.delete(tracker)
            elif corruption == 'wrong_cut':
                tracker.payload = {**tracker.payload, 'after_version_sequence': 0}
            elif corruption in {'wrong_quantity', 'wrong_slot'}:
                value = copy.deepcopy(grant.payload)
                if corruption == 'wrong_quantity':
                    value['definition']['items'][0]['count'] += 1
                else:
                    value['slot_id'] = 'dorm_b'
                grant.payload = value
            else:
                version = session.get(m.BuildingRoomVersion, result['room_version_id'])
                value = copy.deepcopy(version.definition)
                del value[initial.MARKER]
                version.definition = value
        before = rows(runtime)
        with pytest.raises(ValueError):
            building.preflight(runtime.data, runtime.settings.database_path)
        with pytest.raises(ValueError):
            Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
        assert rows(runtime) == before
    finally:
        runtime.database.close()
