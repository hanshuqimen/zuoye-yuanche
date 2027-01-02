"""Authored whole single-dorm rules, immutable sources and group replacement."""
import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from test_building_skill_effects import buff, data

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_dorm_single import DormSingleCatalog, catalog, compile_rule
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog, compile_buff
from terralocal.server.gamedata.building_staff import StaffCatalog

PREFIX='进驻宿舍时，使该宿舍内除自身以外心情未满的某个干员每小时恢复'


def description(other='+0.375',own='+0.125'):
    return PREFIX+other+'（同种效果取最高）'+('；同时自身心情每小时恢复'+own if own is not None else '')


@pytest.mark.parametrize('other,own', [('+0.125',None),('+0.375','+0.125'),('+0.125','+0.375'),('+1','+0.125')])
def test_complete_single_and_optional_self_are_exact_independent_terms(other,own):
    raw=buff('DORMITORY',description(other,own))
    rule=compile_rule(raw)
    assert rule.other==F(other) and rule.own==(F(own) if own else 0)
    assert compile_buff(raw) is None  # Never silently change the historical fixed catalog.
    assert rule.definition()['other_hourly']=={'numerator':rule.other.numerator,'denominator':rule.other.denominator}


@pytest.mark.parametrize('edit',[
    lambda raw:raw.update(roomType='CONTROL'),
    lambda raw:raw.update(targets=['unverified-group']),
    lambda raw:raw.update(efficiency=1),
    lambda raw:raw.update(efficiency=False),
    lambda raw:raw.update(description=description()+'，如果目标是某阵营，则额外+0.5'),
    lambda raw:raw.update(description=description()+'，同时提供未知副作用'),
    lambda raw:raw.update(description=description().replace('除自身以外','')),
    lambda raw:raw.update(description=description().replace('同种效果取最高','同种效果叠加')),
    lambda raw:raw.update(description=description(other='-0.375')),
    lambda raw:raw.update(description=description(own='-0.125')),
    lambda raw:raw.update(description=description()+'<malformed'),
])
def test_unknown_or_partial_conditions_never_compile_as_a_known_prefix(edit):
    raw=buff('DORMITORY',description())
    edit(raw)
    assert compile_rule(raw) is None


@pytest.mark.parametrize('other,own',[('+0','+0.1'),('+11',None),('+0.1','+11')])
def test_recognized_whole_rule_rejects_unsupported_numeric_ranges(other,own):
    with pytest.raises(ValueError):
        compile_rule(buff('DORMITORY',description(other,own)))


def source():
    return data([[('DORMITORY',description(),[])],[],[]])


def test_immutable_source_copies_and_original_staff_mutation_do_not_change_rules():
    value=source()
    original=copy.deepcopy(value.building_staff_catalog.__dict__)
    result=DormSingleCatalog(value.building_staff_catalog)
    identity=result.hash
    definition=result.definition()
    definition['rules'].clear()
    definition['policy']['saved_trajectories_enabled']=True
    assert value.building_staff_catalog.__dict__==original
    value.building_staff_catalog.buffs['authored-0-0']['description']='mutated after compile'
    value.building_staff_catalog.characters['char_synthetic']['groups'].clear()
    assert result.hash==identity and result.active('char_synthetic',phase=0,level=1)==('authored-0-0',)
    assert result.definition()['rules'] and not result.definition()['policy']['saved_trajectories_enabled']
    with pytest.raises(TypeError):
        result.rules['other']=result.rules['authored-0-0']
    with pytest.raises(FrozenInstanceError):
        result.hash='different'
    with pytest.raises(FrozenInstanceError):
        result.rules['authored-0-0'].own=F(3)


def test_latest_qualified_group_entry_replaces_earlier_even_when_new_rule_is_unknown():
    value=source()
    values=value.raw_tables
    table=values['building_data']
    table['buffs']['replacement']=buff('DORMITORY','Authored unsupported dorm condition',ident='replacement')
    table['chars']['char_synthetic']['buffChar'][0]['buffData'].append(
        {'buffId':'replacement','cond':{'phase':1,'level':1}})
    result=DormSingleCatalog(StaffCatalog(table,values['character_table'],data_hash='authored-dorm'))
    assert result.active('char_synthetic',phase=0,level=1)==('authored-0-0',)
    assert result.active('char_synthetic',phase=1,level=1)==('replacement',)
    assert 'replacement' not in result.rules


@pytest.mark.parametrize('char,phase,level',[
    ('missing',0,1),('char_synthetic',True,1),('char_synthetic',0,True),
    ('char_synthetic',-1,1),('char_synthetic',0,0),('char_synthetic',0,10**6)])
def test_qualification_types_and_matched_limits_remain_strict(char,phase,level):
    result=DormSingleCatalog(source().building_staff_catalog)
    with pytest.raises(DomainError):
        result.active(char,phase=phase,level=level)


def test_optional_catalog_never_changes_legacy_fixed_identity_or_activates_state():
    value=source()
    old=value.building_skill_effects_catalog.definition
    result=catalog(value)
    assert result is not None and result.definition()['policy']['saved_trajectories_enabled'] is False
    assert SkillEffectCatalog(value.building_staff_catalog).definition==old
    assert catalog(None) is None and catalog(SimpleNamespace()) is None
    assert catalog(data([[],[],[]])) is None
