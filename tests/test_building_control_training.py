import copy
import json
from fractions import Fraction

import pytest
from control_training_fixture import SLOT, data, frame, values

from terralocal.server.domain import building_control_training_state as aura
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_skill_simulation as simulation
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_state as training
from terralocal.server.domain.building_training_clock import Station, Work
from terralocal.server.domain.errors import DomainError


def run(subject,current,qualified,station,seconds):
    return simulation.advance(subject,current,{'factory':None},{},seconds,qualified,
        enabled={'factory':False},trading_enabled={},training_station=station,control_training_enabled=True)


def test_all_three_complete_aura_shapes_and_LGD_companion_preserve_explicit_members():
    subject = data()
    source = subject.building_control_training_catalog
    assert len(source.rules)==4 and source.lgd=={'char_control_lgd1','char_control_lgd2','char_control_lgd3'}
    assert 'char_control_alter' not in source.lgd
    before = source.definition()
    subject.building_staff_catalog.characters['char_control_a']['groups'].clear()
    assert source.active('char_control_a',phase=0,level=1)==('control-train-a',)
    assert source.definition()==before
    before['rules'].clear()
    assert len(source.rules)==4


def test_same_kind_training_uses_highest_and_adds_to_ordinary_helper():
    subject = data()
    current,qualified = frame([('char_control_a',10000,0),('char_control_b',10000,0)])
    result = run(subject,current,qualified,Station(SLOT,'2','1',Work(0,0,260)),10)
    assert result.training_terms.speed==Fraction(27,20)
    assert result.training.work.remaining_work==Fraction(493,2)
    assert result.frame['workers']['1']['ap']==123
    assert current['workers']['2']['ap']==10000


@pytest.mark.parametrize('helper_AP',[0,10000])
def test_global_offer_does_not_require_an_effective_assistant(helper_AP):
    subject = data()
    current,qualified = frame([('char_control_a',10000,0)],helper=False,helper_AP=helper_AP)
    result = run(subject,current,qualified,Station(SLOT,None,'1',Work(0,0,260)),10)
    assert result.training_terms.speed==Fraction(21,20)
    assert result.frame['workers']['2']['ap']==helper_AP


def test_provider_fatigue_is_an_exact_boundary_and_split_clock_has_identical_work_AP():
    subject = data()
    current,qualified = frame([('char_control_a',10,0)])
    station = Station(SLOT,'2','1',Work(0,0,260))
    whole = run(subject,current,qualified,station,30)
    first = run(subject,current,qualified,station,10)
    split = run(subject,first.frame,qualified,first.training,20)
    assert whole.frame==split.frame and whole.training==split.training and whole.rates==split.rates
    assert [row.duration for row in whole.boundaries]==[10,20]
    assert whole.training.work.remaining_work==Fraction(441,2)
    assert whole.training_terms.speed==Fraction(13,10)


def test_a_fatigued_but_still_stationed_helper_does_not_disable_the_control_offer():
    subject = data()
    current,qualified = frame([('char_control_a',10000,0)],helper_AP=0)
    result = run(subject,current,qualified,Station(SLOT,'2','1',Work(0,0,260)),10)
    assert result.training_terms.speed==Fraction(21,20)
    assert result.training.work.remaining_work==Fraction(499,2)
    assert result.frame['workers']['2']['ap']==0


def test_conditional_LGD_manufacture_work_switches_to_fixed_offer_at_exact_provider_fatigue():
    from terralocal.server.domain import building_manufacture_math as factory

    subject = data()
    current,qualified = frame([('char_control_c',10,2),('char_control_lgd1',10000,0),
        ('char_staff_third',10000,0)],helper=False)
    current['rooms'].pop(SLOT)
    current['workers']['1']['slot_id'],current['workers']['1']['index'] = 'factory',0
    current['rooms']['factory']['status'] = 'WORKING'
    source = subject.building_manufacture_catalog
    queue = factory.create(source,'made-gold',2).queue
    def forecast(state,queue,seconds):
        return simulation.advance(subject,state,{'factory':queue},{},seconds,qualified,
            enabled={'factory':True},trading_enabled={},control_training_enabled=True)
    whole = forecast(current,queue,30)
    first = forecast(current,queue,10)
    split = forecast(first.frame,first.queues['factory'],20)
    assert whole.queues==split.queues and whole.frame==split.frame
    assert [boundary.duration for boundary in whole.boundaries]==[10,20]
    # One ordinary worker throughout; conditional 3% for ten seconds then
    # fixed 2% for twenty seconds. No inventory grant is made by this clock.
    assert whole.queues['factory'].progress==30*(source.phase(1)[1]+source.worker_speed)+Fraction(7,10)
    assert whole.queues['factory'].output==0
    assert whole.effects.rooms['factory'].manufacture_speed==Fraction(1,50)


@pytest.mark.parametrize('colleague', ['member','alter','tired','absent'])
def test_LGD_requires_another_actual_active_term_member_and_competes_with_fixed_manufacture(colleague):
    subject = data()
    specs = [('char_control_c',10000,2),('char_staff_third',10000,0)]
    if colleague!='absent':
        specs.append(('char_control_alter' if colleague=='alter' else 'char_control_lgd1',0 if colleague=='tired' else 10000,0))
    current,qualified = frame(specs)
    result = effects.compose(subject,current,qualified,control_training_enabled=True,training_enabled=True)
    assert result.rooms['factory'].manufacture_speed==(Fraction(3,100) if colleague=='member' else Fraction(1,50))


def test_global_offer_is_zero_when_idle_and_cannot_silently_run_without_bound_clock():
    subject = data()
    current,qualified = frame([('char_control_a',10000,0)])
    result = run(subject,current,qualified,Station(SLOT,'2','1',None),10)
    assert result.effects.rooms[SLOT].training_speed==0
    assert result.frame['workers']['2']['ap']==10000
    with pytest.raises(DomainError):
        simulation.advance(subject,current,{'factory':None},{},1,qualified,enabled={'factory':False},
            trading_enabled={},control_training_enabled=True)
    with pytest.raises(DomainError):
        effects.compose(subject,current,qualified)


@pytest.mark.parametrize('damage',['tail','target','term','unknown-extra'])
def test_unknown_clauses_or_wrong_members_do_not_become_a_partial_success(damage):
    raw = values()
    if damage=='term':
        raw['gamedata_const']['termDescriptionDict']['cc.g.lgd']['description']+='、不存在'
        with pytest.raises(ValueError):
            data(raw)
        return
    if damage=='tail':
        raw['building_data']['buffs']['control-train-a']['description']+='；另有未知后效'
    elif damage=='target':
        raw['building_data']['buffs']['control-train-a']['targets']=['WARRIOR']
    else:
        raw['building_data']['buffs']['extra']={**copy.deepcopy(raw['building_data']['buffs']['control-train-a']),
            'buffId':'extra','description':'未知完整技能'}
        raw['building_data']['chars']['char_control_a']['buffChar'].append({'buffData':[{'buffId':'extra','cond':{'phase':0,'level':1}}]})
    subject = data(raw)
    current,qualified = frame([('char_control_a',10000,0)])
    with pytest.raises(DomainError):
        run(subject,current,qualified,Station(SLOT,'2','1',Work(0,0,260)),1)


def test_v14_roundtrip_and_new_context_survive_member_rebind_projection_and_activity():
    subject = data()
    current,qualified = frame([('char_control_a',10000,0)])
    members = {ident:{'char_id':worker['char_id'],**qualified[ident],'template':None} for ident,worker in current['workers'].items()}
    bound = skills.context(subject,members)
    station = Station(SLOT,'2','1',Work(0,0,260))
    train = training.pack(subject,station,3,bound['qualifications'])
    value = skills.pack(subject,production.empty(subject,current),bound,training_context=train,control_training_context=aura.context(subject))
    assert production.descriptor(value)[0]==aura.TRAJECTORY_SCHEMA and production.is_joint({'schema':aura.TRAJECTORY_SCHEMA})
    base,raw = skills.unpack(subject,json.loads(json.dumps(value)))
    assert skills.pack(subject,base,raw,training_context=train,control_training_context=aura.context(subject))==value
    whole = skills.forecast(subject,current,value,100)
    first = skills.forecast(subject,current,value,33)
    split = skills.forecast(subject,first.frame,json.loads(json.dumps(first.production)),67)
    assert whole==split and skills.with_members(subject,value,members)==value
    assert skills.rebind(subject,current,value)==value
    assert skills.input_signature(value)==skills.input_signature(whole.production)
    assert skills.activity(subject,current,value,{'cc':'STOPPED'}).production['control_training_context']==value['control_training_context']
    assert skills.deadlines(subject,current,value)=={}


def test_same_named_data_with_different_morale_source_cannot_bind_the_aura():
    from terralocal.server.gamedata.building_morale import MoraleRules

    subject = data()
    changed = copy.deepcopy(subject.raw_tables['building_data'])
    changed['rooms']['CONTROL']['maxCount'] += 1
    subject.building_morale_rules = MoraleRules(changed,subject.building_staff_catalog)
    with pytest.raises(DomainError):
        aura.context(subject)
