import copy

import pytest
from control_group_fixture import data, frame, values


def test_three_complete_sources_snapshot_members_qualifications_and_alter_flags():
    subject=data()
    source=subject.building_control_group_catalog
    assert set(source.rules)=={'group-lgd','group-karlan','group-alter'}
    assert source.members['LGD']=={'char_control_lgd1','char_control_lgd2','char_control_lgd3'}
    assert source.members['KARLAN']=={'char_group_gnosis','char_group_karlan_peer'}
    assert source.members['ALTER']=={'char_control_alter','char_group_alter_a','char_group_alter_b','char_group_alter_c'}
    frozen=source.definition()
    subject.characters['char_group_alter_a']['isSpChar']=False
    subject.building_staff_catalog.characters['char_control_lgd1']['groups'].clear()
    assert source.definition()==frozen and source.active('char_control_lgd1',phase=0,level=1)==('group-lgd',)
    frozen['members'].clear()
    assert len(source.definition()['members'])==3


@pytest.mark.parametrize('case',['self','three','tired-member','unassigned-member','inactive-provider','stopped'])
def test_LGD_counts_same_room_members_separately_from_active_provider(case):
    actors=[('char_control_lgd1',10000)]
    if case!='self':
        actors.extend([('char_control_lgd2',0 if case=='tired-member' else 10000),('char_control_lgd3',10000)])
    current,qualified=frame(actors)
    if case=='unassigned-member':
        current['workers']['3']['slot_id'],current['workers']['3']['index']='',-1
    elif case=='inactive-provider':
        current['workers']['1']['ap']=0
    elif case=='stopped':
        current['rooms']['cc']['status']='STOPPED'
    quote=data().building_control_group_catalog.quote(current,qualified)
    from fractions import Fraction

    expected=Fraction(0) if case in {'inactive-provider','stopped'} else Fraction(1 if case=='self' else 2 if case=='unassigned-member' else 3,20)
    assert quote.by_room.get('cc',0)==expected
    assert quote.by_provider.get('1',0)==expected


def test_multiple_alter_providers_sum_and_do_not_infer_LGD_membership_from_an_alter():
    subject=data()
    current,qualified=frame([('char_group_alter_a',10000),('char_group_alter_b',10000),('char_group_alter_c',0),
        ('char_control_alter',10000),('char_control_lgd1',10000)])
    quote=subject.building_control_group_catalog.quote(current,qualified)
    from fractions import Fraction

    # Four alters including a fatigued member, two active alter providers;
    # the LGD provider counts only itself, despite the authored alter's name.
    assert quote.by_room['cc']==Fraction(9,20)
    assert quote.by_provider=={'1':Fraction(1,5),'2':Fraction(1,5),'5':Fraction(1,20)}
    assert len(quote.contributions)==3


def test_Karlan_uses_the_exact_enumeration_and_does_not_count_an_unlisted_colleague():
    subject=data()
    current,qualified=frame([('char_group_gnosis',10000),('char_group_karlan_peer',0),('char_control_lgd2',10000)])
    quote=subject.building_control_group_catalog.quote(current,qualified)
    from fractions import Fraction

    assert quote.by_room['cc']==Fraction(1,10)


@pytest.mark.parametrize('damage',['missing-member','duplicate-name','unknown-flag','string-flag','alter-term','tail','target','reference'])
def test_unknown_or_partial_group_identity_is_not_silently_consumed(damage):
    raw=values()
    if damage=='missing-member':
        raw['gamedata_const']['termDescriptionDict']['cc.g.lgd']['description']+='、不存在'
    elif damage=='duplicate-name':
        raw['character_table']['char_control_lgd2']['name']='同事甲'
    elif damage in {'unknown-flag','string-flag'}:
        raw['character_table']['char_group_alter_a']['isSpChar']=None if damage=='unknown-flag' else 'true'
    elif damage=='alter-term':
        raw['gamedata_const']['termDescriptionDict']['cc.g.sp']['description']='所有编号带2的干员'
    else:
        changed=raw['building_data']['buffs']['group-lgd']
        if damage=='tail':
            changed['description']+='；另有未知恢复'
        elif damage=='target':
            changed['targets']=['WARRIOR']
        else:
            changed['description']=changed['description'].replace('cc.g.lgd','cc.g.karlan')
        source=data(raw).building_control_group_catalog
        assert 'group-lgd' not in source.rules
        return
    with pytest.raises(ValueError):
        data(raw)


def test_recovery_quote_never_mutates_AP_and_R6_student_buffs_remain_separately_owned():
    subject=data()
    current,qualified=frame([('char_control_lgd1',10000),('char_control_lgd2',10000)])
    before=copy.deepcopy((current,qualified))
    subject.building_control_group_catalog.quote(current,qualified)
    assert (current,qualified)==before
    raw=values()
    raw['building_data']['buffs']['existing-R6']={**copy.deepcopy(raw['building_data']['buffs']['group-lgd']),
        'buffId':'existing-R6','description':'进驻控制中枢时，控制中枢内每个<$cc.g.R6>彩虹小队</>干员可使控制中枢内所有干员的心情每小时恢复+0.05'}
    assert 'existing-R6' not in data(raw).building_control_group_catalog.rules
