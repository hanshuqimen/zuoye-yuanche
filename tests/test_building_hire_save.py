"""Office balances and tag changes use the same durable account transaction."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hire_save_fixture import make_runtime
from natural_building_fixture import command
from test_building_staffing import NOW
from test_social_shop import rows

from terralocal.server.domain import building_hire_state as state
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def office(tmp_path):
    runtime = make_runtime(tmp_path)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def clock(office, seconds):
    command(office.runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), 'fixed_at', NOW + seconds))


def full(office):
    response = office.client.post('/account/syncData', json={}, headers={'secret': office.token})
    assert response.status_code == 200
    return response.json()['user']


def post(office, route, body, key):
    return office.client.post(route, json=body, headers={'secret': office.token, 'seqnum': key})


def node(user):
    return user['building']['rooms']['HIRE']['function_b']


def test_adoption_starts_at_zero_and_full_storage_stops_actual_ap_without_banked_time(office):
    initial = full(office)
    assert node(initial)['refreshCount'] == 0 and node(initial)['processPoint'] == 0
    assert node(initial)['completeWorkTime'] == NOW + 10
    clock(office, 30)
    user = full(office)
    assert node(user)['refreshCount'] == 2 and node(user)['processPoint'] == 0
    assert node(user)['speed'] == 0 and node(user)['completeWorkTime'] == -1
    point = command(office.runtime, lambda ctx: manufacture._point(ctx))
    assert point[2]['workers']['1']['ap'] == 980
    context = state.unpack(office.runtime.data, point[1].production['hire_context'])
    assert context['function_b']['pool'].count == 2


def test_native_refresh_debits_one_contact_preserves_delta_and_reuses_the_cached_result(office):
    initialized = post(office, '/gacha/syncNormalGacha', {}, 'office-init')
    assert initialized.status_code == 200
    clock(office, 30)
    before = full(office)
    result = post(office, '/gacha/refreshTags', {'slotId': 0}, 'refresh-one')
    assert result.status_code == 200
    after = full(office)
    assert node(after)['refreshCount'] == 1 and node(after)['completeWorkTime'] == NOW + 40
    assert apply(before, result.json()['playerDataDelta']) == after
    assert len(set(after['recruit']['normal']['slots']['0']['tags'])) == 5
    frozen = rows(office.runtime)
    replay = post(office, '/gacha/refreshTags', {'slotId': 0}, 'refresh-one')
    assert replay.json() == result.json() and rows(office.runtime) == frozen
