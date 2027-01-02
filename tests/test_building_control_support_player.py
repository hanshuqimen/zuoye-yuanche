import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F

import pytest
from control_support_fixture import AAK, AMIYA, LEE, PAIR
from control_support_player_fixture import clock, inspect, make_world, post
from natural_building_fixture import command
from training_assist_player_fixture import sql_rows

from terralocal.server.domain import building_control_support_adoption as adoption
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def test_ordinary_assignment_consumes_all_five_rules_full_delta_future_clock_and_cold(world):
    before = world.runtime.sync(world.token)['user']
    original = inspect(world)
    response = post(world, 'support-first')
    assert response.status_code == 200, response.text
    after = world.runtime.sync(world.token)['user']
    assert same_json_value(apply(before, response.json()['playerDataDelta']), after)
    point = inspect(world)
    assert point.frame['workers'] != original.frame['workers']
    assert {key: value['ap'] for key, value in point.frame['workers'].items()} == {
        key: value['ap'] for key, value in original.frame['workers'].items()}
    assert all(point.production[key] == value for key, value in original.production.items() if key.endswith('_context'))
    assert command(world.runtime, lambda ctx: morale.history(ctx)[0].definition['schema']) == 'building-production-morale-v19'
    assert after['building']['rooms']['MEETING']['function_c']['speed'] == 14.52
    clock(world, 10)
    observed = world.runtime.sync(world.token)['user']
    advanced = inspect(world)
    for char, amount in ((LEE, F(-3, 4)), (PAIR, F(-13, 20)), (AAK, F(-3, 4)), (AMIYA, F(-13, 20))):
        ident = str(world.ids[char])
        assert F(**advanced.frame['workers'][ident]['ap']) == F(5000) + 10 * amount
    assert observed['building']['rooms']['MEETING']['function_c']['processPoint'] == 145
    assert advanced.production['meeting_context']['rooms']['function_c']['pool']['progress'] == {
        'numerator': 726, 'denominator': 5}
    frozen = sql_rows(world.runtime)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert same_json_value(cold.sync(world.token)['user'], observed)
        assert sql_rows(cold) == frozen
    finally:
        cold.database.close()


def test_late_adoption_fault_all_SQL_rollback_same_key_retry_and_cached_replay(world, monkeypatch):
    append = adoption._append
    def fault(*args, **kwargs):
        append(*args, **kwargs)
        raise DomainError('AUTHORED_SUPPORT_LATE', 'Late whole support adoption QA', 409)
    frozen = sql_rows(world.runtime)
    monkeypatch.setattr(adoption, '_append', fault)
    response = post(world, 'support-retry')
    assert response.status_code == 409, response.text
    assert sql_rows(world.runtime) == frozen
    monkeypatch.setattr(adoption, '_append', append)
    before = world.runtime.sync(world.token)['user']
    response = post(world, 'support-retry')
    assert response.status_code == 200, response.text
    assert same_json_value(apply(before, response.json()['playerDataDelta']), world.runtime.sync(world.token)['user'])
    frozen = sql_rows(world.runtime)
    assert post(world, 'support-retry').json() == response.json()
    assert sql_rows(world.runtime) == frozen
    assert command(world.runtime, lambda ctx: sum('control_support' in row.definition['command']
        for row in ctx.rows(m.BuildingMoraleVersion))) == 1


def test_concurrent_same_key_creates_one_whole_context(world):
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(world, 'support-concurrent'), range(2)))
    assert all(reply.status_code == 200 for reply in replies)
    assert replies[0].json() == replies[1].json()
    assert command(world.runtime, lambda ctx: sum('control_support' in row.definition['command']
        for row in ctx.rows(m.BuildingMoraleVersion))) == 1


def test_provider_departure_keeps_other_offer_and_source_without_retroactive_work(world):
    assert post(world, 'support-before-departure').status_code == 200
    clock(world, 1)
    before = world.runtime.sync(world.token)['user']
    point = inspect(world)
    response = post(world, 'support-remove-high', [world.ids[char] for char in (PAIR, AAK, AMIYA)])
    assert response.status_code == 200, response.text
    current = world.runtime.sync(world.token)['user']
    assert same_json_value(apply(before, response.json()['playerDataDelta']), current)
    assert current['building']['rooms']['MEETING']['function_c']['speed'] == 13.42
    after = inspect(world)
    assert after.production['control_support_context'] == point.production['control_support_context']
    assert after.production['meeting_context'] == point.production['meeting_context']
    assert {key: value['ap'] for key, value in point.frame['workers'].items()} == {
        key: value['ap'] for key, value in after.frame['workers'].items()}


def test_later_qualification_replaces_pair_rule_and_unlocks_meeting_without_resetting_progress(tmp_path):
    for world in make_world(tmp_path, phase=0):
        assert post(world, 'support-initial').status_code == 200
        before = inspect(world)
        def qualify(ctx):
            for char in (LEE, PAIR):
                ctx.operator(world.ids[char]).evolve_phase = 2
            morale.refresh(ctx)
        command(world.runtime, qualify)
        after = inspect(world)
        assert after.frame == before.frame
        assert after.production['meeting_context'] == before.production['meeting_context']
        assert after.production['control_support_context'] == before.production['control_support_context']
        assert world.runtime.sync(world.token)['user']['building']['rooms']['MEETING']['function_c']['speed'] == 14.52


def test_missing_collection_source_never_becomes_a_zero_default_or_partial_assignment(tmp_path):
    for world in make_world(tmp_path, adopted=False):
        frozen = sql_rows(world.runtime)
        response = post(world, 'support-no-collection')
        assert response.status_code == 501, response.text
        assert sql_rows(world.runtime) == frozen


def test_recomputed_summary_cannot_authorize_changed_support_policy_or_cold_load(world):
    from terralocal.server.domain import building_morale_cursor as cursor

    assert post(world, 'support-before-damage').status_code == 200
    def corrupt(ctx):
        point = ctx.session.get(m.BuildingMoraleCursor, 1)
        value = copy.deepcopy(point.production)
        value['control_support_context']['policy']['native_verified'] = True
        point.production = value
        point.state_hash = cursor._hash({key: getattr(point, key) for key in (*cursor.FIELDS, 'production')})
    command(world.runtime, corrupt)
    frozen = sql_rows(world.runtime)
    with pytest.raises(DomainError):
        world.runtime.sync(world.token)
    assert sql_rows(world.runtime) == frozen
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime) == frozen
