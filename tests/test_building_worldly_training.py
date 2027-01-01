import copy
import json
from dataclasses import replace
from fractions import Fraction

import pytest
from worldly_clock_fixture import inputs
from worldly_training_fixture import prepared

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_simulation as simulation
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as clock
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain.errors import DomainError


def test_v4_and_v13_bind_complete_global_source_and_preserve_older_source_definitions():
    subject,current,qualified,station,value = prepared()
    before = subject.building_worldly_catalog.definition()
    base,binding = skills.unpack(subject,json.loads(json.dumps(value)))
    assert clock.validate(subject,current,qualified,station) == station
    assert value['training_context']['schema'] == state.WORLDLY_SCHEMA
    assert value['training_context']['station']['schema'] == clock.WORLDLY_SCHEMA
    assert value['training_context']['station']['groups'] is False
    assert production.descriptor(value)[0] == state.WORLDLY_TRAJECTORY_SCHEMA
    assert production.is_joint({'schema':state.WORLDLY_TRAJECTORY_SCHEMA})
    assert skills.pack(subject,base,binding,training_context=value['training_context'],worldly_context=value['worldly_context']) == value
    assert subject.building_worldly_catalog.definition() == before


def test_training_uses_the_same_exact_downward_band_and_split_JSON_clock():
    subject,current,_,_,value = prepared()
    before = copy.deepcopy(current)
    whole = skills.forecast(subject,current,value,220)
    first = skills.forecast(subject,current,value,19)
    split = skills.forecast(subject,first.frame,json.loads(json.dumps(first.production)),201)
    assert whole == split and current == before
    detail = skills.details(subject,current,value,220)
    assert detail.training_completed_after is not None
    assert detail.boundaries[0].duration == 19
    assert whole.production['training_context']['station']['work']['remaining_work'] == {'numerator':0,'denominator':1}
    assert whole.frame['workers']['4']['ap'] == 123
    assert whole.frame['workers']['3']['ap'] == 86400-2*detail.training_completed_after
    assert skills.input_signature(value) == skills.input_signature(first.production) == skills.input_signature(whole.production)


def test_upward_band_right_limit_is_used_for_training_speed_at_the_exact_endpoint():
    raw,terms = inputs()
    building,chars = raw['building_data'],raw['character_table']
    building['buffs']['named-recovery']['description'] = building['buffs']['named-recovery']['description'].replace('+0.05','+0.6')
    chars['recovery_helper2'] = {**copy.deepcopy(chars['recovery_helper']),'name':'Second authored helper'}
    building['chars']['recovery_helper2'] = {**copy.deepcopy(building['chars']['recovery_helper']),'charId':'recovery_helper2'}
    subject,current,qualified,station,_ = prepared(source=(raw,terms))
    current['workers']['1']['ap'] = 11*3600
    current['workers']['2']['ap'] = 12*3600-5
    for ident,char,index in [('5','recovery_helper',2),('6','recovery_helper2',3)]:
        current['workers'][ident] = {'char_id':char,'slot_id':'cc','index':index,'ap':86400}
        qualified[ident] = {'phase':0,'level':1}
    result = simulation.advance(subject,current,{}, {'trade':None},20,qualified,enabled={},
        trading_enabled={'trade':False},training_station=station,worldly_enabled=True)
    assert result.frame['workers']['2']['ap'] == 12*3600
    assert result.training_terms.speed == Fraction(27,20)
    # The next interval must see Ling's high-band points, not the literal
    # instantaneous <= branch. No calculation probe is saved as an AP balance.
    next_result = simulation.advance(subject,result.frame,{}, {'trade':None},1,qualified,enabled={},
        trading_enabled={'trade':False},training_station=result.training,worldly_enabled=True)
    first_work = result.training.work.remaining_work-next_result.training.work.remaining_work
    assert first_work == Fraction(27,20)  # 1 + base .05 + 30 fireworks percent.
    assert next_result.frame['workers']['2']['ap'] == 12*3600+Fraction(1,4)


def test_extra_AP_applies_even_at_zero_tokens_but_never_to_idle_or_exhausted_assistant():
    subject,current,qualified,station,value = prepared(trainer_AP=12)
    for ident in ('1','2'):
        current['workers'][ident].update(slot_id='',index=-1)
    quoted = clock.terms(subject,current,qualified,station)
    assert quoted.additional_ap_per_hour == 1 and quoted.skill_speed == 0
    result = skills.details(subject,current,value,20)
    assert result.frame['workers']['3']['ap'] == 0
    assert result.frame['workers']['4']['ap'] == 123
    # At the matched fatigue threshold the effect disappears. The base
    # assistant rate can consume the residual AP to zero, then stays clamped.
    assert clock.terms(subject,result.frame,qualified,result.training).additional_ap_per_hour == 0
    idle = replace(station,work=None)
    result = simulation.advance(subject,current,{}, {'trade':None},20,qualified,enabled={},
        trading_enabled={'trade':False},training_station=idle,worldly_enabled=True)
    assert result.frame['workers']['3']['ap'] == 12


@pytest.mark.parametrize('damage',['global','source','groups','station','schema','unknown'])
def test_new_training_never_uses_missing_global_or_forged_context_as_a_legacy_success(damage):
    subject,current,qualified,station,value = prepared()
    if damage == 'global':
        value.pop('worldly_context')
    elif damage == 'source':
        value['training_context']['worldly_catalog_hash'] = 'other'
    elif damage == 'groups':
        value['training_context']['station']['groups'] = 1
    elif damage == 'station':
        value['training_context']['station'].pop('carry')
    elif damage == 'schema':
        value['training_context']['station']['schema'] = clock.SCHEMA
    else:
        raw,terms = inputs()
        raw['building_data']['buffs']['unknown-extra'] = {**raw['building_data']['buffs']['yu-training'],
            'buffId':'unknown-extra','description':'完整未实现训练后效'}
        raw['building_data']['chars']['world_yu']['buffChar'].append({'buffData':[{'buffId':'unknown-extra','cond':{'phase':2,'level':1}}]})
        with pytest.raises(DomainError):
            prepared(source=(raw,terms))
        return
    with pytest.raises(DomainError):
        skills.unpack(subject,value)
    with pytest.raises(DomainError):
        simulation.advance(subject,current,{}, {'trade':None},1,qualified,enabled={},
            trading_enabled={'trade':False},training_station=station)


def test_worldly_adoption_preserves_current_work_and_does_not_enable_other_sources():
    subject,_,_,station,_ = prepared(remaining=123)
    old = replace(station,worldly=False)
    adopted = clock.enable_worldly(subject,old)
    assert adopted == station and adopted.work is old.work
    assert not adopted.groups and adopted.carry is None
    with pytest.raises(DomainError):
        clock.enable_worldly(subject,adopted)
