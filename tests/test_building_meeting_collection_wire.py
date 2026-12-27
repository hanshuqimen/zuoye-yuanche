"""Saved meeting progress reaches full/delta views without granting clues."""
import json
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from meeting_collection_fixture import extras, make_runtime
from meeting_save_fixture import clue, offer
from natural_building_fixture import command
from test_building_hire_save import clock, full, post
from test_building_staffing import NOW
from test_social_shop import rows

from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_collection as collection
from terralocal.server.domain import building_meeting_work as work
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.context import Context
from terralocal.server.main import create_game_app
from terralocal.server.protocol import building_meeting_collection as wire
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def saved(tmp_path):
    runtime = make_runtime(tmp_path)
    try:
        with TestClient(create_game_app(runtime)) as client:
            yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    finally:
        runtime.database.close()


def node(user):
    return user['building']['rooms']['MEETING']['function_c']


def pool(runtime):
    point = command(runtime, lambda ctx: collection.current(ctx))
    return work.unpack(runtime.data, point.production['meeting_context'])['function_c']['pool']


def test_full_view_projects_exact_source_into_typed_progress_speed_and_time(saved):
    initial = node(full(saved))
    assert initial['processPoint'] == 0 and initial['state'] == 1
    assert initial['speed'] == pytest.approx(11.77) and initial['buff']['speed'] == pytest.approx(0.07)
    clock(saved, 3)
    view = node(full(saved))
    assert type(view['processPoint']) is int and view['processPoint'] == 35
    assert type(view['speed']) is float and type(view['buff']['speed']) is float
    assert view['lastUpdateTime'] == NOW + 3 and pool(saved.runtime).progress == F(3531, 100)
    assert 'completeWorkTime' not in view
    assert view['socialReward'] == {'daily': False, 'search': False}
    json.dumps(view, allow_nan=False)


def test_full_pool_stops_wire_work_without_changing_clue_stocks_or_credit_flags(saved):
    before = full(saved)
    clock(saved, 30)
    after = full(saved)
    view = node(after)
    assert view['processPoint'] == 91 and view['state'] == 0
    assert view['speed'] == view['buff']['speed'] == 0.0 and pool(saved.runtime).ready
    for key in ('ownStock', 'receiveStock', 'board', 'dailyReward', 'socialReward', 'infoShare'):
        assert view[key] == node(before)[key]
    assert after['inventory'] == before['inventory']


def test_a_mutation_restates_the_whole_dynamic_room_without_an_intermediate_sync(saved):
    assert post(saved, '/gacha/syncNormalGacha', {}, 'wire-recruit-init').status_code == 200
    before = full(saved)
    clock(saved, 30)
    response = post(saved, '/gacha/refreshTags', {'slotId': 0}, 'wire-refresh')
    assert response.status_code == 200
    delta = response.json()['playerDataDelta']
    after = full(saved)
    assert apply(before, delta) == after
    projected = delta['modified']['building']['rooms']['MEETING']['function_c']
    assert projected['processPoint'] == 91 and projected['state'] == 0 and projected['speed'] == 0.0
    frozen = rows(saved.runtime)
    assert post(saved, '/gacha/refreshTags', {'slotId': 0}, 'wire-refresh').json() == response.json()
    assert rows(saved.runtime) == frozen


def test_readonly_projection_uses_future_point_without_writing_cursor_or_sources(saved):
    clock(saved, 3)
    frozen = rows(saved.runtime)
    with saved.runtime.database.transaction(write=False) as session:
        projected = wire.snapshot(Context(session, saved.runtime.data, 1))
    assert projected['function_c']['processPoint'] == 35
    assert projected['function_c']['lastUpdateTime'] == NOW + 3
    assert set(projected['function_c']) == {'buff', 'state', 'processPoint', 'speed', 'lastUpdateTime'}
    assert rows(saved.runtime) == frozen


def test_pause_resume_keeps_fractional_save_and_does_not_bank_idle_time(saved):
    clock(saved, 3)
    command(saved.runtime, lambda ctx: morale.set_activity(ctx, {'function_c': 'STOPPED'}))
    clock(saved, 20)
    paused = node(full(saved))
    assert paused['processPoint'] == 35 and paused['state'] == 0 and paused['speed'] == 0.0
    assert pool(saved.runtime).progress == F(3531, 100)
    command(saved.runtime, lambda ctx: morale.set_activity(ctx, {'function_c': 'WORKING'}))
    clock(saved, 21)
    resumed = node(full(saved))
    assert resumed['processPoint'] == 47 and resumed['state'] == 1
    assert pool(saved.runtime).progress == F(1177, 25)


def test_no_adoption_retains_the_previous_room_path_and_does_not_create_a_source(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        with TestClient(create_game_app(runtime)) as client:
            legacy = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            clock(legacy, 3)
            view = node(full(legacy))
            assert view['state'] == view['processPoint'] == 0 and view['speed'] == 0.0
            frozen = rows(runtime)
            with runtime.database.transaction(write=False) as session:
                assert wire.snapshot(Context(session, runtime.data, 1)) is None
            assert command(runtime, lambda ctx: collection.current(ctx)) is None and rows(runtime) == frozen
    finally:
        runtime.database.close()


@pytest.mark.parametrize('allow_tired', [False, True])
def test_tired_rate_and_state_follow_the_explicit_saved_policy(tmp_path, allow_tired):
    runtime = make_runtime(tmp_path, adopted=False, meeting_ap=1)
    try:
        declared = extras()
        declared['function_c']['allow_tired'] = allow_tired
        command(runtime, lambda ctx: collection.adopt(ctx, reason='Explicit authored tired policy', extras=declared))
        with TestClient(create_game_app(runtime)) as client:
            actor = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            clock(actor, 2)
            view = node(full(actor))
            assert view['state'] == int(allow_tired)
            assert view['speed'] == (11.0 if allow_tired else 0.0)
            assert view['buff']['speed'] == 0.0
            assert view['processPoint'] == (22 if allow_tired else 11)
            assert not pool(runtime).ready
    finally:
        runtime.database.close()


def test_zero_rate_running_room_does_not_become_full_or_show_a_positive_rate(tmp_path):
    runtime = make_runtime(tmp_path, adopted=False)
    try:
        declared = extras()
        declared['function_c']['room_bonus'] = F(-107, 100)
        command(runtime, lambda ctx: collection.adopt(ctx, reason='Explicit signed zero-rate QA', extras=declared))
        with TestClient(create_game_app(runtime)) as client:
            actor = SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
            clock(actor, 2)
            view = node(full(actor))
            assert view['state'] == 1 and view['speed'] == 0.0 and view['buff']['speed'] == -1.0
            assert view['processPoint'] == 0 and not pool(runtime).ready
    finally:
        runtime.database.close()


def test_existing_claimed_stock_and_board_are_merged_with_collection_fields(saved):
    owned = clue(saved.runtime, 'wire-owned', record='AUTH_A1')
    received = clue(saved.runtime, 'wire-received', origin='GIFT', record='AUTH_B2')
    offer(saved.runtime, owned, received)
    command(saved.runtime, lambda ctx: meeting.claim_self(ctx, 'daily'))
    command(saved.runtime, lambda ctx: meeting.claim_gifts(ctx, [received.id]))
    command(saved.runtime, lambda ctx: board.put(ctx, owned.id))
    before = node(full(saved))
    assert len(before['ownStock']) == len(before['receiveStock']) == 1 and before['board'] == {'AUTH_A': owned.id}
    clock(saved, 3)
    after = node(full(saved))
    assert after['processPoint'] == 35 and after['speed'] == pytest.approx(11.77)
    for key in ('ownStock', 'receiveStock', 'board', 'received', 'socialReward', 'infoShare'):
        assert after[key] == before[key]


def test_cold_start_keeps_the_complete_new_view_and_all_source_rows(saved):
    clock(saved, 3)
    before, frozen = full(saved), None
    frozen = rows(saved.runtime)
    cold = Runtime(saved.runtime.settings, accepted_snapshot=saved.runtime._natural_reference)
    try:
        assert cold.sync(saved.token)['user'] == before and rows(cold) == frozen
        assert pool(cold).progress == F(3531, 100)
    finally:
        cold.database.close()
