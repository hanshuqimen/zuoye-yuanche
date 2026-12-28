"""R6 capability is adopted once and is committed with each player's exact craft."""

from collections import deque
from fractions import Fraction as F

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from r6_player_fixture import assign, current_ap, make_room, tables
from test_building_workshop import balance, process
from test_friend_relations import full, post
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.gamedata.building_r6_conditions import FROST
from terralocal.server.gamedata.building_workshop_original_cost import RULE as ORIGINAL
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


def test_r6_success_boundary_wallet_AP_complete_delta_and_cached_intent(tmp_path, monkeypatch):
    for person in make_room(tmp_path):
        recipe = person.runtime.building_workshop_catalog.recipe('skill')
        prior_ap, before = current_ap(person), full(person)
        old = {ident: balance(person, ident) for ident in ('book', 'skill_result', 'secondary', '4001')}
        tickets, draws = deque([32, 0, 33]), []
        monkeypatch.setattr(processing.secrets, 'randbelow', lambda upper: draws.append(upper) or tickets.popleft())
        result = process(person, 'skill', 2, key='r6-once')
        assert result.status_code == 200 and draws == [200, 7, 200] and not tickets
        value = result.json()
        assert value['results'] == {'id': 'skill_result', 'type': 'MATERIAL', 'count': 4}
        assert value['additional'] == [{'id': 'secondary', 'type': 'MATERIAL', 'count': 1}] and value['recoverCost'] == 0
        assert balance(person, 'book') == old['book'] - 6 and balance(person, 'skill_result') == old['skill_result'] + 4
        assert balance(person, 'secondary') == old['secondary'] + 1
        assert balance(person, '4001') == old['4001'] - 2 * recipe.gold_cost
        assert current_ap(person) == prior_ap - 2 * recipe.ap_cost
        assert apply(before, value['playerDataDelta']) == full(person)
        record = command(person.runtime, workshop.history)[0].definition
        assert record['schema'] == staffed.R6_SCHEMA
        assert record['processing']['r6_quotes'][FROST]['state']['drinks'] == 4
        assert record['processing']['probability'] == {'numerator': 33, 'denominator': 200}
        assert source.r6_enabled(command(person.runtime, manufacture._point)[1].production)
        frozen = rows(person.runtime)
        monkeypatch.setattr(processing.secrets, 'randbelow', lambda upper: pytest.fail('Cached R6 craft rerolled'))
        assert process(person, 'skill', 2, key='r6-once').json() == value and rows(person.runtime) == frozen


def test_control_change_requotes_new_craft_without_rewriting_previous_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, 'randbelow', lambda upper: 0)
    for person in make_room(tmp_path):
        assert process(person, 'skill', key='four-drinks').status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        prior_ap = current_ap(person)
        before = full(person)
        moved = assign(person, 'central', ['ash', 'tachanka', 'zima', 'istina', 'gummy'], key='two-intelligence-three-drinks')
        assert moved.status_code == 200 and apply(before, moved.json()['playerDataDelta']) == full(person)
        assert current_ap(person) == prior_ap
        assert process(person, 'skill', key='new-shared-state').status_code == 200
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old
        new = records[1].definition['processing']
        assert F(**new['probability']) == F(4, 25)
        assert new['r6_quotes'][FROST]['state']['intelligence'] == 2
        assert new['r6_quotes'][FROST]['state']['drinks'] == 3
        assert old['processing']['r6_quotes'][FROST]['state']['drinks'] == 4


def test_admin_R6_session_CSRF_duplicate_and_single_audit(tmp_path):
    for person in make_room(tmp_path, control=(), staffed=False):
        prior = command(person.runtime, manufacture._point)
        assert not source.r6_enabled(prior[1].production)
        with TestClient(create_admin_app(person.runtime), base_url='http://127.0.0.1:8080') as admin:
            path, body = '/api/accounts/1/construction/workshop/r6/adopt', {'reason': 'Explicit authored R6 sources'}
            assert admin.post(path, json=body).status_code == 401
            csrf = admin.get('/api/session').json()['csrf']
            frozen = rows(person.runtime)
            assert admin.post(path, json=body).status_code == 403 and rows(person.runtime) == frozen
            adopted = admin.post(path, json=body, headers={'x-csrf-token': csrf})
            assert adopted.status_code == 200
            inspection = adopted.json()['workshop']
            assert inspection['r6Adopted'] is True and inspection['r6Rules'] == 8 and inspection['r6WorkshopRules'] == 1
            assert inspection['fullWorkshopBuffProjectionImplemented'] is False
            frozen = rows(person.runtime)
            assert admin.post(path, json=body, headers={'x-csrf-token': csrf}).status_code == 409
            assert rows(person.runtime) == frozen
            with person.runtime.database.transaction(write=False) as session:
                assert session.query(m.AuditLog).filter_by(account_id=1, action='adopt-building-r6').count() == 1
        after = command(person.runtime, manufacture._point)
        assert before_AP(prior[2]) == before_AP(after[2])


def before_AP(frame):
    return {ident: worker['ap'] for ident, worker in frame['workers'].items()}


def test_ordinary_assignment_adopts_once_without_refill_or_client_source_fields(tmp_path):
    for person in make_room(tmp_path, control=(), staffed=False, adopted=False):
        old_ap = current_ap(person)
        assert not source.enabled(command(person.runtime, manufacture._point)[1].production)
        full(person)
        assert not source.r6_enabled(command(person.runtime, manufacture._point)[1].production)
        result = assign(person, 'function_a', ['frost'], key='first-r6-workshop')
        assert result.status_code == 200 and current_ap(person) == old_ap
        point = command(person.runtime, manufacture._point)[1]
        assert source.r6_enabled(point.production) and not source.original_cost_enabled(point.production)
        frozen = rows(person.runtime)
        refused = post(person, '/building/workshopSynthesis', {'formulaId': 'skill', 'times': 1, 'r6': True}, 'client-r6-field')
        assert refused.status_code == 422 and rows(person.runtime) == frozen


@pytest.mark.parametrize('r6_first', [False, True])
def test_learning_order_preserves_every_prior_source_and_old_receipt(tmp_path, monkeypatch, r6_first):
    from building_r6_fixture import CHARACTERS
    from workshop_environment_fixture import DORM4
    from workshop_family_fixture import IRON_FAMILY
    from workshop_outcome_fixture import POLY
    from workshop_selected_fixture import IRON

    values = tables()
    for rule in (IRON, IRON_FAMILY, DORM4, POLY, ORIGINAL):
        values['building_data']['chars'][CHARACTERS['frost']]['buffChar'].append({'buffData': [
            {'buffId': rule, 'cond': {'phase': 0, 'level': 3 if r6_first else 1}}]})
    monkeypatch.setattr(processing.secrets, 'randbelow', lambda upper: 0)
    for person in make_room(tmp_path, values=values, control=(), frost_phase=2 if r6_first else 0):
        assert process(person, 'skill', key='before-r6-learning-order').status_code == 200
        old = command(person.runtime, workshop.history)[0].definition
        assert old['schema'] == (staffed.R6_SCHEMA if r6_first else staffed.ORIGINAL_COST_SCHEMA)
        prior_ap = current_ap(person)

        def learn(ctx):
            op = ctx.operator(person.ids['frost'])
            op.evolve_phase, op.level = 2, 3
            ctx.session.flush()
            morale.refresh(ctx)

        command(person.runtime, learn)
        point = command(person.runtime, manufacture._point)[1]
        assert all(check(point.production) for check in (source.selection_enabled, source.family_enabled,
            source.environment_enabled, source.outcome_enabled, source.original_cost_enabled, source.r6_enabled))
        assert current_ap(person) == prior_ap
        before = full(person)
        result = process(person, 'skill', key='after-r6-learning-order')
        assert result.status_code == 200 and apply(before, result.json()['playerDataDelta']) == full(person)
        records = command(person.runtime, workshop.history)
        assert records[0].definition == old and records[1].definition['schema'] == staffed.R6_SCHEMA
        # This authored "skill" identifier is an F_EVOLVE iron-family recipe:
        # base 10% * (1 + Frost 50% + family 90% + original-cost 40%).
        new = records[1].definition['processing']
        assert F(**new['probability']) == F(7, 25)
        assert new['original_cost_quotes'][ORIGINAL]['original_ap_cost'] == 2 * person.unit
        assert F(**new['unit_ap_cost']) == person.unit
        assert current_ap(person) == prior_ap - person.unit


def test_office_manufacture_and_finite_ETA_use_the_bound_R6_source(tmp_path):
    for person in make_room(tmp_path):
        assert assign(person, 'function_b', ['blitz'], key='r6-office-worker').status_code == 200
        before = full(person)
        changed = assign(person, 'output_b', ['fuze'], key='r6-factory-worker')
        assert changed.status_code == 200 and apply(before, changed.json()['playerDataDelta']) == full(person)
        _, point, frame = command(person.runtime, manufacture._point)
        result = skills.details(person.runtime.data, frame, point.production, 0)
        assert result.effects.rooms['function_b'].hire_speed == F(2, 5)
        assert result.effects.rooms['output_b'].manufacture_speed == F(1, 5)
        assert result.effects.rooms['output_b'].manufacture_capacity == 8
        catalog = person.runtime.building_manufacture_catalog
        queue = result.queues['output_b']
        recipe = catalog.recipe(queue.formula_id)
        capacity, speed, _ = catalog.phase(frame['rooms']['output_b']['level'])
        count = min(queue.remaining, (capacity + 8) // recipe.weight - queue.output)
        finish = (count * recipe.cost_point - queue.progress) / (speed + catalog.worker_speed + F(1, 5))
        expected = -(-finish.numerator // finish.denominator)
        assert skills.deadlines(person.runtime.data, frame, point.production)['output_b'] == expected


def test_positive_control_recovery_persists_across_hour_and_cold_restart(tmp_path):
    from terralocal.server.services.runtime import Runtime

    control = ('ash', 'blitz', 'tachanka', 'frost', 'doc')
    for person in make_room(tmp_path, positive_control=True, ap=10, control=control, staffed=False, adopted=False):
        assert source.r6_enabled(command(person.runtime, manufacture._point)[1].production)
        with person.runtime.database.transaction() as session:
            clock = session.get(m.ServerClockState, 1)
            clock.fixed_at += 3600  # Explicit QA virtual time, not a real hour of native play.
        full(person)
        assert all(current_ap(person, key) == F(41, 4) * person.unit for key in control)
        expected, frozen = full(person), rows(person.runtime)
        person.runtime.database.close()
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)['user'] == expected and rows(cold) == frozen
        finally:
            cold.database.close()


@pytest.mark.parametrize('kind,person_key,slot', [('WORKSHOP', 'frost', 'function_a'), ('CONTROL', 'ela', 'central')])
def test_unknown_skill_rolls_back_assignment_and_capability_adoption(tmp_path, kind, person_key, slot):
    from building_r6_fixture import CHARACTERS

    values = tables()
    ident = 'authored-r6-player-unknown'
    values['building_data']['buffs'][ident] = {'buffId': ident, 'buffName': 'Authored unknown',
        'roomType': kind, 'buffCategory': 'FUNCTION', 'description': '另一个未声明的全局累计效果', 'efficiency': 0, 'targets': []}
    values['building_data']['chars'][CHARACTERS[person_key]]['buffChar'].append({'buffData': [
        {'buffId': ident, 'cond': {'phase': 0, 'level': 1}}]})
    for person in make_room(tmp_path, values=values, control=(), staffed=False, adopted=False):
        full(person)
        frozen = rows(person.runtime)
        refused = assign(person, slot, [person_key], key='unknown-r6-player-skill')
        assert refused.status_code == 501 and rows(person.runtime) == frozen
        assert not source.r6_enabled(command(person.runtime, manufacture._point)[1].production)
