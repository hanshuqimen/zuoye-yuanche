"""Real URLs, payment, clock boundaries, role changes and atomic carry rollback."""
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest
from training_assist_player_fixture import NOW, assign, begin, clock, inspect, sql_rows
from training_carry_player_fixture import meter
from training_carry_player_fixture import world as make_world

from terralocal.server.domain import building_training_assist as assist
from terralocal.server.domain import building_training_journal as journal
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


@pytest.fixture
def world(tmp_path):
    yield from make_world(tmp_path)


def test_paid_next_lesson_consumes_one_full_material_cost_and_one_ready_credit(world):
    assert assign(world).status_code == 200
    first_reply = begin(world)
    assert first_reply.status_code == 200
    first = inspect(world)
    assert first.jobs[0]['due_at'] == NOW+27429
    assert meter(first)['initial_credit']['numerator'] == 0
    clock(world, 27429)
    world.runtime.sync(world.token)
    completed = inspect(world)
    assert completed.masteries[(1, 'skill')] == 1
    assert meter(completed)['elapsed'] == {'numerator': 18000, 'denominator': 1}
    response = begin(world, key='begin-second')
    assert response.status_code == 200
    started = inspect(world)
    second = next(job for job in started.jobs if job['initial_level'] == 1)
    assert second['definition']['assistance']['schema'] == journal.CARRY_JOB_SCHEMA
    assert meter(started)['initial_credit'] == {'numerator': 28800, 'denominator': 1}
    assert meter(started)['elapsed']['numerator'] == 0
    assert started.production['training_context']['station']['work']['remaining_work']['numerator'] == 28800
    assert second['due_at'] == NOW+27429+27429
    costs = {row['id']: row['count'] for row in second['definition']['source']['levelUpCost']}
    assert (started.books, started.material, started.gold) == (
        completed.books-costs.get('book', 0), completed.material-costs.get('material', 0), completed.gold-costs.get('4001', 0))
    assert begin(world, key='begin-second').json() == response.json()
    repeated = inspect(world)
    assert repeated.jobs == started.jobs and (repeated.books, repeated.material, repeated.gold) == (started.books, started.material, started.gold)
    assert meter(repeated) == meter(started)
    assert assign(world, trainer=-1, key='leave-after-credit').status_code == 200
    departed = inspect(world)
    assert meter(departed)['initial_credit']['numerator'] == 28800
    assert meter(departed)['pair'] is None
    assert departed.jobs[1]['definition'] == second['definition']
    clock(world, 27429+28800)
    world.runtime.sync(world.token)
    done = inspect(world)
    assert done.masteries[(1, 'skill')] == 2 and done.completions == 2
    assert done.books == started.books and done.material == started.material and done.gold == started.gold
    assert done.frame['workers']['1']['ap'] == {'numerator': 123, 'denominator': 1}


def test_leaving_before_next_start_clears_ready_and_reentry_does_not_restore_it(world):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 27429)
    world.runtime.sync(world.token)
    assert assign(world, trainer=-1, key='leave-ready').status_code == 200
    assert assign(world, key='return-carry').status_code == 200
    before = inspect(world)
    assert meter(before)['elapsed']['numerator'] == 0
    assert begin(world, key='start-without-charge').status_code == 200
    current = inspect(world)
    assert meter(current)['initial_credit']['numerator'] == 0
    assert current.production['training_context']['station']['work']['remaining_work']['numerator'] == 57600


def test_explicit_carry_adoption_preserves_old_paid_job_and_starts_elapsed_at_zero(tmp_path):
    for world in make_world(tmp_path, ordinary_helper=True):
        assert assign(world).status_code == 200 and begin(world).status_code == 200
        original = inspect(world)
        assert original.jobs[0]['definition']['assistance']['schema'] == journal.JOB_SCHEMA
        clock(world, 1000)
        assert assign(world, trainer=3, key='enable-mid-job').status_code == 200
        adopted = inspect(world)
        assert adopted.jobs[0]['definition'] == original.jobs[0]['definition']
        assert adopted.jobs[0]['start_event_id'] == original.jobs[0]['start_event_id']
        assert meter(adopted)['elapsed']['numerator'] == meter(adopted)['initial_credit']['numerator'] == 0
        assert (adopted.books, adopted.material, adopted.gold) == (original.books, original.material, original.gold)
        assert adopted.production['training_context']['station']['work']['remaining_work'] == {'numerator': 27500, 'denominator': 1}
        clock(world, 1100)
        world.runtime.sync(world.token)
        advanced = inspect(world)
        assert meter(advanced)['elapsed'] == {'numerator': 100, 'denominator': 1}
        assert advanced.production['training_context']['station']['work']['remaining_work'] == {'numerator': 27395, 'denominator': 1}


def test_late_failure_rolls_back_credit_materials_job_event_and_all_tables(world, monkeypatch):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 27429)
    world.runtime.sync(world.token)
    before = sql_rows(world.runtime)
    original = assist.history

    def fail_after_paid_source(ctx):
        result = original(ctx)
        jobs = ctx.rows(m.TrainingJob)
        if any(job.initial_level == 1 for job in jobs):
            raise DomainError('TRAINING_CARRY_TEST_FAILURE', 'Authored late transaction fault', 409)
        return result

    monkeypatch.setattr(assist, 'history', fail_after_paid_source)
    assert begin(world, key='late-carry-start').status_code == 409
    assert sql_rows(world.runtime) == before
    monkeypatch.setattr(assist, 'history', original)
    assert begin(world, key='late-carry-start').status_code == 200
    current = inspect(world)
    assert meter(current)['initial_credit']['numerator'] == 28800 and current.starts == 2


def test_fatigue_offline_and_idle_do_not_add_qualified_carry_time(tmp_path):
    for world in make_world(tmp_path, helper_ap=1000):
        assert assign(world).status_code == 200 and begin(world).status_code == 200
        clock(world, 30000)
        world.runtime.sync(world.token)
        done = inspect(world)
        assert done.completions == 1 and meter(done)['elapsed']['numerator'] == 1000
        assert done.frame['workers']['2']['ap']['numerator'] == 0
        clock(world, 40000)
        world.runtime.sync(world.token)
        assert meter(inspect(world)) == meter(done)


def test_integer_deadline_does_not_round_the_next_lesson_meter_or_AP(world):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 27429)
    world.runtime.sync(world.token)
    assert begin(world, key='next-clock').status_code == 200
    clock(world, 27430)
    world.runtime.sync(world.token)
    current = inspect(world)
    assert meter(current)['elapsed'] == {'numerator': 1, 'denominator': 1}
    assert current.production['training_context']['station']['work']['remaining_work'] == {'numerator': 575979, 'denominator': 20}
    assert Fraction(**current.frame['workers']['2']['ap']) == 86400-Fraction(192000, 7)-1


@pytest.mark.parametrize('same_request', [False, True])
def test_concurrent_starts_spend_ready_credit_and_materials_once(world, same_request):
    assert assign(world).status_code == 200 and begin(world).status_code == 200
    clock(world, 27429)
    world.runtime.sync(world.token)
    before = inspect(world)
    keys = ['concurrent-next', 'concurrent-next' if same_request else 'concurrent-other']
    with ThreadPoolExecutor(max_workers=2) as workers:
        replies = list(workers.map(lambda key: begin(world, key=key), keys))
    assert sorted(reply.status_code for reply in replies) == ([200, 200] if same_request else [200, 409])
    if same_request:
        assert replies[0].json() == replies[1].json()
    current = inspect(world)
    jobs = [job for job in current.jobs if job['initial_level'] == 1]
    assert len(jobs) == 1 and current.starts == 2
    assert meter(current)['starts'] == 2 and meter(current)['initial_credit']['numerator'] == 28800
    prices = {item['id']: item['count'] for item in jobs[0]['definition']['source']['levelUpCost']}
    assert (current.books, current.material, current.gold) == (
        before.books-prices.get('book', 0), before.material-prices.get('material', 0), before.gold-prices.get('4001', 0))
