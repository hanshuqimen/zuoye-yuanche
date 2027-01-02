import copy

import pytest
from natural_building_fixture import command
from test_building_control_lda_player import central, make_world
from training_assist_player_fixture import sql_rows

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_production_validation as replay
from terralocal.server.domain import building_zero_normalization as zero
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def test_exact_evidence_and_original_fallback_replay_all_transitions_to_the_same_complete_result(tmp_path, monkeypatch):
    for world in make_world(tmp_path):
        assert central(world, 'zero-replay-LDA').status_code == 200
        counts = {'steps': 0, 'normal_forms': 0, 'hits': 0}
        original_step, original_form, original_match = replay.step, morale._validate_normal_form, zero.Evidence.matches
        def step(*args, **kwargs):
            counts['steps'] += 1
            return original_step(*args, **kwargs)
        def normal_form(*args, **kwargs):
            counts['normal_forms'] += 1
            return original_form(*args, **kwargs)
        def match(self, *args):
            result = original_match(self, *args)
            counts['hits'] += int(result)
            return result
        monkeypatch.setattr(replay, 'step', step)
        monkeypatch.setattr(morale, '_validate_normal_form', normal_form)
        monkeypatch.setattr(zero.Evidence, 'matches', match)
        frozen = sql_rows(world.runtime)
        def read(ctx):
            last, frame = morale.history(ctx)
            return {'id': last.id, 'frame': morale._pack(frame), 'production': copy.deepcopy(last.definition['production'])}
        current = command(world.runtime, read)
        enabled = counts.copy()
        assert enabled['hits'] > 0
        assert sql_rows(world.runtime) == frozen
        counts.update(steps=0, normal_forms=0, hits=0)
        monkeypatch.setattr(zero.Evidence, 'matches', lambda *args: False)
        control = command(world.runtime, read)
        assert same_json_value(current, control)
        assert counts['steps'] == enabled['steps']
        assert counts['normal_forms'] > enabled['normal_forms']
        assert sql_rows(world.runtime) == frozen


@pytest.mark.parametrize('damage', ['noncanonical-production', 'missing-reference'])
def test_cold_loading_still_rejects_changed_history_after_a_previous_valid_fixed_point(tmp_path, damage):
    for world in make_world(tmp_path):
        assert central(world, 'zero-before-cold-damage').status_code == 200
        world.runtime.sync(world.token)
        def corrupt(ctx):
            row = max(ctx.rows(m.BuildingMoraleVersion), key=lambda item: item.sequence)
            if damage == 'missing-reference':
                ctx.session.delete(ctx.session.get(m.DomainEvent, row.event_id))
            else:
                value = copy.deepcopy(row.definition)
                value['production']['unverified'] = True
                row.definition, row.definition_hash = value, fingerprint(value)
                ctx.session.get(m.DomainEvent, row.event_id).payload = morale._payload(row)
        command(world.runtime, corrupt)
        frozen = sql_rows(world.runtime)
        with pytest.raises(ValueError):
            Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
        assert sql_rows(world.runtime) == frozen


@pytest.mark.parametrize('damage', ['AP', 'extra-production', 'source-policy', 'missing-reference'])
def test_a_prior_fixed_point_never_authorizes_changed_fields_or_a_missing_event(tmp_path, damage):
    for world in make_world(tmp_path):
        assert central(world, 'zero-replay-before-damage').status_code == 200
        frozen = sql_rows(world.runtime)
        def corrupt(ctx):
            morale.history(ctx)
            row = max(ctx.rows(m.BuildingMoraleVersion), key=lambda item: item.sequence)
            value = copy.deepcopy(row.definition)
            if damage == 'AP':
                key = str(world.ids['char_lda_provider'])
                value['frame']['workers'][key]['ap']['numerator'] += 1
            elif damage == 'extra-production':
                value['production']['unverified'] = True
            elif damage == 'source-policy':
                value['production']['control_lda_context']['policy']['provider'] = 'always'
            else:
                ctx.session.delete(ctx.session.get(m.DomainEvent, row.event_id))
            if damage != 'missing-reference':
                row.definition, row.definition_hash = value, fingerprint(value)
                ctx.session.get(m.DomainEvent, row.event_id).payload = morale._payload(row)
            ctx.session.flush()
            morale.history(ctx)
        with pytest.raises(DomainError):
            command(world.runtime, corrupt)
        assert sql_rows(world.runtime) == frozen
