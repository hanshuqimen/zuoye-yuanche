"""New ordinary bases use matched live consumers without a management adoption."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hire_save_fixture import make_runtime
from hire_save_fixture import tables as live_tables
from natural_building_fixture import command, qualify, start
from test_building_hire_save import clock, full, post
from test_social_shop import rows

from terralocal.server.domain import building_hire as hire
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain.errors import DomainError
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_POWER_REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def live(tmp_path):
    runtime = start(tmp_path, live_tables())
    qualify(runtime)
    qualify(runtime, stage='main_00-02', stars=3)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def transition(live, path, body, key):
    before = full(live)
    response = post(live, path, body, key)
    assert response.status_code == 200
    after = full(live)
    assert apply(before, response.json()['playerDataDelta']) == after
    return after, response


def enter(live):
    return transition(live, '/building/sync', {}, 'ordinary-live-entry')


def source(live):
    def inspect(ctx):
        last, _ = morale.history(ctx)
        return last.definition['production']
    return command(live.runtime, inspect)


def supplies(live):
    def grant(ctx):
        for item, count in [('material', 100), ('4001', 10000), ('7001', 5), ('7002', 5)]:
            ctx.change_item(item, count)
    command(live.runtime, grant)


def build_power(live):
    for slot in ('lift_z', 'lift_a', 'output_a'):
        transition(live, '/building/cleanRoomSlot', {'roomSlotId': slot}, 'clean-' + slot)
    transition(live, '/building/buildRoom', {'roomSlotId': 'output_a', 'roomId': 'POWER'}, 'build-power')


def test_new_ordinary_entry_binds_empty_v6_once_without_gm_or_a_free_contact(live):
    user, entry = enter(live)
    value = source(live)
    assert production.is_hire(value) and value['hire_context']['rooms'] == {}
    assert value['power_context']['battery']['value'] == user['building']['status']['labor']['value'] == 11
    assert set(user['building']['roomSlots']) == {'central'}
    frozen = rows(live.runtime)
    assert post(live, '/building/sync', {}, 'ordinary-live-entry').json() == entry.json()
    assert rows(live.runtime) == frozen
    assert post(live, '/building/sync', {}, 'another-entry').status_code == 200
    def counts(ctx):
        return len(ctx.rows(m.BuildingNaturalSource)), len(ctx.rows(m.BuildingMoraleVersion)), sum(
            row.action == 'adopt-building-hire' for row in ctx.rows(m.AuditLog))
    assert command(live.runtime, counts) == (1, 3, 0)


def test_naturally_built_office_refresh_and_first_owned_ap_need_no_adoption(live):
    enter(live)
    supplies(live)
    build_power(live)
    for slot in ('hall_a', 'dorm_a', 'hall_b', 'function_a'):
        transition(live, '/building/cleanRoomSlot', {'roomSlotId': slot}, 'office-clear-' + slot)
    user, _ = transition(live, '/building/buildRoom', {'roomSlotId': 'function_a', 'roomId': 'HIRE'}, 'build-office')
    assert user['building']['rooms']['HIRE']['function_a']['refreshCount'] == 0
    transition(live, '/building/assignChar', {'roomSlotId': 'function_a', 'charInstIdList': [1]}, 'staff-office')
    transition(live, '/gacha/syncNormalGacha', {}, 'recruit-initialize')
    clock(live, 20)
    before = full(live)
    assert before['building']['rooms']['HIRE']['function_a']['refreshCount'] == 2
    transition(live, '/gacha/refreshTags', {'slotId': 0}, 'ordinary-refresh')
    for label, path, body in [('start', '/gacha/normalGacha', {'slotId': 0, 'tagList': [], 'duration': 600}),
                              ('boost', '/gacha/boostNormalGacha', {'slotId': 0, 'buy': 0}),
                              ('finish', '/gacha/finishNormalGacha', {'slotId': 0})]:
        user, _ = transition(live, path, body, 'ordinary-recruit-' + label)
        assert user['building']['rooms']['HIRE']['function_a']['refreshCount'] == 1
    fresh = set(user['building']['chars']) - set(before['building']['chars'])
    assert len(fresh) == 1
    ident = next(iter(fresh))
    def maximum(ctx):
        return ctx.data.building_staff_catalog.character(ctx.session.get(m.Operator, int(ident)).char_id)['maximum_ap']
    assert user['building']['chars'][ident]['ap'] == command(live.runtime, maximum)
    assert user['building']['chars']['1']['ap'] == before['building']['chars']['1']['ap']
    frozen = rows(live.runtime)
    cold = Runtime(live.runtime.settings, accepted_snapshot=live.runtime._natural_reference)
    try:
        assert cold.sync(live.token)['user'] == user and rows(cold) == frozen
    finally:
        cold.database.close()


def test_first_natural_trade_adoption_keeps_v6_and_existing_manufacturing(live):
    enter(live)
    supplies(live)
    build_power(live)
    for slot, kind in [('output_b', 'MANUFACTURE'), ('output_new', 'TRADING')]:
        transition(live, '/building/cleanRoomSlot', {'roomSlotId': slot}, 'trade-clear-' + slot)
        transition(live, '/building/buildRoom', {'roomSlotId': slot, 'roomId': kind}, 'build-' + kind)
    for slot, ident in [('output_b', 2), ('output_new', 1)]:
        transition(live, '/building/assignChar', {'roomSlotId': slot, 'charInstIdList': [ident]}, 'trade-staff-' + slot)
    value = source(live)
    assert production.is_hire(value) and production.is_trading(value) and value['hire_context']['rooms'] == {}
    transition(live, '/building/changeManufactureSolution',
        {'roomSlotId': 'output_b', 'targetFormulaId': 'made-gold', 'solutionCount': 3}, 'ordinary-gold-plan')
    clock(live, 20000)
    user = full(live)
    assert user['building']['rooms']['MANUFACTURE']['output_b']['outputSolutionCnt'] == 2
    order = user['building']['rooms']['TRADING']['output_new']['stock'][0]
    transition(live, '/building/settleManufacture', {'roomSlotIdList': ['output_b'], 'supplement': 0}, 'ordinary-gold-collect')
    transition(live, '/building/deliveryOrder', {'slotId': 'output_new', 'orderId': order['instId']}, 'ordinary-gold-deliver')
    assert production.is_hire(source(live))


def test_failed_live_adoption_rolls_back_the_entire_ordinary_entry_and_allows_retry(live, monkeypatch):
    original = hire.adopt
    def fail(ctx, *, reason):
        original(ctx, reason=reason)
        raise DomainError('INJECTED_LIVE_ADOPTION_FAILURE', 'Authored transaction failure', 409)
    frozen = rows(live.runtime)
    with monkeypatch.context() as patch:
        patch.setattr(hire, 'adopt', fail)
        assert post(live, '/building/sync', {}, 'retry-entry').status_code == 409
    assert rows(live.runtime) == frozen
    assert post(live, '/building/sync', {}, 'retry-entry').status_code == 200
    assert production.is_hire(source(live))


@pytest.mark.parametrize('missing', ['building_skill_effects_catalog', 'building_power_rules', 'building_hire_rules'])
def test_old_optional_capabilities_and_existing_natural_sources_are_not_silently_adopted(live, monkeypatch, missing):
    with monkeypatch.context() as patch:
        patch.setattr(live.runtime.data, missing, None)
        enter(live)
        assert not production.is_hire(source(live))
    user = full(live)
    frozen = rows(live.runtime)
    assert post(live, '/building/sync', {}, 'old-natural-again').status_code == 200
    assert not production.is_hire(source(live)) and full(live) == user
    after = rows(live.runtime)
    assert len(after[m.Receipt.__tablename__]) == len(frozen[m.Receipt.__tablename__]) + 1
    exceptions = {m.Receipt.__tablename__, m.PlayerProfile.__tablename__}
    assert {key: value for key, value in after.items() if key not in exceptions} == {
        key: value for key, value in frozen.items() if key not in exceptions}


def test_existing_prepared_v3_is_not_automatically_adopted_by_the_entry(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        qualify(runtime)
        with TestClient(create_game_app(runtime)) as client:
            old = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            before = source(old)
            assert not production.is_hire(before)
            assert post(old, '/building/sync', {}, 'prepared-entry').status_code == 200
            assert source(old) == before
    finally:
        runtime.database.close()


def test_a_stale_live_schema_rejects_entry_without_a_partial_source_or_receipt(live):
    with live.runtime.database.transaction() as session:
        session.connection().exec_driver_sql('UPDATE alembic_version SET version_num=?', (BUILDING_POWER_REVISION,))
    frozen = rows(live.runtime)
    assert post(live, '/building/sync', {}, 'old-schema-entry').status_code == 503
    assert rows(live.runtime) == frozen
