import copy
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest
from control_lda_fixture import OUTSIDER, PEERS, PROVIDER, values
from natural_building_fixture import command
from training_assist_player_fixture import clock, inspect, make_runtime, post, sql_rows

from terralocal.server.domain import building_control_lda_adoption as adoption
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def make_world(tmp_path, *, phase=2, raw=None):
    for world in make_runtime(tmp_path, values=values() if raw is None else raw):
        def acquire(ctx):
            result = {}
            for char in (PROVIDER, PEERS[0], OUTSIDER):
                op, _ = ctx.acquire_operator(char)
                op.evolve_phase = phase if char == PROVIDER else 0
                result[char] = op.id
            morale.refresh(ctx)
            return result
        world.ids = command(world.runtime, acquire)
        response = post(world, 'assignChar', {'roomSlotId': 'dorm_a', 'charInstIdList': list(world.ids.values())}, 'lda-rest')
        assert response.status_code == 200, response.text
        clock(world, 50)
        world.runtime.sync(world.token)
        yield world


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def user(world):
    return world.runtime.sync(world.token)['user']


def central(world, key):
    return post(world, 'assignChar', {'roomSlotId': 'central', 'charInstIdList': list(world.ids.values())}, key)


def test_first_normal_assignment_has_whole_delta_future_AP_and_cold_preservation(world):
    before = user(world)
    history = command(world.runtime, lambda ctx: [(row.id, copy.deepcopy(row.definition)) for row in ctx.rows(m.BuildingMoraleVersion)])
    previous = inspect(world)
    response = central(world, 'lda-first')
    assert response.status_code == 200, response.text
    after = user(world)
    assert apply(before, response.json()['playerDataDelta']) == after
    current = inspect(world)
    assert 'control_lda_context' in current.production
    assert {ident: worker['ap'] for ident, worker in current.frame['workers'].items()} == {
        ident: worker['ap'] for ident, worker in previous.frame['workers'].items()}
    assert command(world.runtime, lambda ctx: [(row.id, row.definition) for row in ctx.rows(m.BuildingMoraleVersion)
        if row.id in {ident for ident, _ in history}]) == history
    clock(world, 60)
    expected = user(world)
    elapsed = inspect(world)
    for char, rate in ((PROVIDER, Fraction(-1, 2)), (PEERS[0], Fraction(-1, 2)), (OUTSIDER, Fraction(-9, 10))):
        ident = str(world.ids[char])
        assert Fraction(**elapsed.frame['workers'][ident]['ap']) == Fraction(**current.frame['workers'][ident]['ap']) + 10 * rate
    frozen = sql_rows(world.runtime)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.token)['user'] == expected and sql_rows(cold) == frozen
    finally:
        cold.database.close()


def test_late_whole_adoption_failure_rolls_back_all_SQL_then_same_key_retries_and_replays(world, monkeypatch):
    original = adoption._append
    def fault(*args, **kwargs):
        original(*args, **kwargs)
        raise DomainError('AUTHORED_LDA_LATE', 'Explicit whole LDA late adoption fault', 409)
    frozen = sql_rows(world.runtime)
    monkeypatch.setattr(adoption, '_append', fault)
    response = central(world, 'lda-rollback')
    assert response.status_code == 409, response.text
    assert sql_rows(world.runtime) == frozen
    monkeypatch.setattr(adoption, '_append', original)
    before = user(world)
    response = central(world, 'lda-rollback')
    assert response.status_code == 200, response.text
    assert apply(before, response.json()['playerDataDelta']) == user(world)
    frozen = sql_rows(world.runtime)
    assert central(world, 'lda-rollback').json() == response.json()
    assert sql_rows(world.runtime) == frozen
    versions = command(world.runtime, lambda ctx: ctx.rows(m.BuildingMoraleVersion))
    assert sum('control_lda' in row.definition['command'] for row in versions) == 1


def test_concurrent_same_key_commits_one_complete_source(world):
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: central(world, 'lda-concurrent'), range(2)))
    assert all(reply.status_code == 200 for reply in replies)
    assert replies[0].json() == replies[1].json()
    versions = command(world.runtime, lambda ctx: ctx.rows(m.BuildingMoraleVersion))
    assert sum('control_lda' in row.definition['command'] for row in versions) == 1


def test_current_qualification_adopts_both_terms_without_retroactive_balance_changes(tmp_path):
    for world in make_world(tmp_path, phase=1):
        assert central(world, 'lda-before-learning').status_code == 200
        before = inspect(world)
        assert before.production is None or 'control_lda_context' not in before.production
        def learn(ctx):
            ctx.operator(world.ids[PROVIDER]).evolve_phase = 2
            ctx.session.flush()
            morale.refresh(ctx)
        command(world.runtime, learn)
        after = inspect(world)
        assert 'control_lda_context' in after.production and after.frame == before.frame
        assert user(world)['building']['chars'][str(world.ids[PROVIDER])]['changeScale'] == 0


def test_later_single_dorm_adoption_preserves_lda_context_and_saved_version(tmp_path):
    raw = values()
    ident = 'authored-lda-followed-by-single-dorm'
    raw['building_data']['buffs'][ident] = {'buffId': ident, 'buffName': ident, 'roomType': 'DORMITORY',
        'description': '进驻宿舍时，使该宿舍内除自身以外心情未满的某个干员每小时恢复+0.5（同种效果取最高）；同时自身心情每小时恢复+0.25',
        'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED'}
    raw['building_data']['chars']['char_other']['buffChar'].append(
        {'buffData': [{'buffId': ident, 'cond': {'phase': 0, 'level': 1}}]})
    for world in make_world(tmp_path, raw=raw):
        assert central(world, 'lda-before-dorm').status_code == 200
        bound = copy.deepcopy(inspect(world).production['control_lda_context'])
        before = user(world)
        response = post(world, 'assignChar', {'roomSlotId': 'dorm_a',
            'charInstIdList': [2, world.ids[PEERS[0]]]}, 'lda-after-dorm')
        assert response.status_code == 200, response.text
        assert apply(before, response.json()['playerDataDelta']) == user(world)
        current = inspect(world)
        assert current.production['control_lda_context'] == bound and 'dorm_single_context' in current.production
        assert command(world.runtime, lambda ctx: morale.history(ctx)[0].definition['schema']) == 'building-production-morale-v18'


def test_recomputed_cursor_summary_cannot_authorize_a_changed_lda_policy(world):
    assert central(world, 'lda-before-corruption').status_code == 200
    def damage(ctx):
        point = ctx.session.get(m.BuildingMoraleCursor, 1)
        value = copy.deepcopy(point.production)
        value['control_lda_context']['policy']['native_verified'] = True
        point.production = value
        point.state_hash = cursor._hash({key: getattr(point, key) for key in (*cursor.FIELDS, 'production')})
    command(world.runtime, damage)
    frozen = sql_rows(world.runtime)
    with pytest.raises(DomainError):
        user(world)
    assert sql_rows(world.runtime) == frozen
    with pytest.raises(ValueError):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert sql_rows(world.runtime) == frozen
