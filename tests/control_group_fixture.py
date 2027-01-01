"""Authored explicit membership and alter flags, separate from V077 assets."""
import copy

from control_training_fixture import data as aura_data
from control_training_fixture import values as aura_values

from terralocal.server.gamedata.building_control_groups import ControlGroupCatalog


def values():
    raw=aura_values()
    building,chars=raw['building_data'],raw['character_table']
    for char in chars:
        chars[char]['isSpChar']=char=='char_control_alter'
    names={'char_group_gnosis':'群体教务','char_group_karlan_peer':'雪地同事',
        'char_group_alter_a':'异格教务甲','char_group_alter_b':'异格教务乙','char_group_alter_c':'异格教务丙'}
    for char,name in names.items():
        chars[char]={**copy.deepcopy(chars['char_other']),'name':name,'isSpChar':'alter_' in char}
        building['chars'][char]={'charId':char,'maxManpower':86400,'buffChar':[]}
        if 'charword_table' in raw:
            words=raw['charword_table']
            words['voiceLangDict'][char]=copy.deepcopy(words['voiceLangDict']['char_other'])
            words['charDefaultTypeDict'][char]=words['charDefaultTypeDict']['char_other']
    terms=raw['gamedata_const']['termDescriptionDict']
    terms['cc.g.karlan']={'termId':'cc.g.karlan','termName':'谢拉格','description':'包含以下干员\n群体教务、雪地同事'}
    terms['cc.g.sp']={'termId':'cc.g.sp','termName':'异格','description':'包含所有异格干员'}
    for ident,term,label,owners in [
        ('group-lgd','cc.g.lgd','龙门近卫局',['char_control_lgd1']),
        ('group-karlan','cc.g.karlan','谢拉格',['char_group_gnosis']),
        ('group-alter','cc.g.sp','异格',['char_group_alter_a','char_group_alter_b','char_group_alter_c'])]:
        building['buffs'][ident]={'buffId':ident,'buffName':ident,'roomType':'CONTROL','targets':[],'efficiency':0,
            'buffCategory':'AUTHORED','description':'进驻控制中枢时，控制中枢内每个<$'+term+'>'+label+'</>干员可使控制中枢内所有干员的心情每小时恢复+0.05'}
        for char in owners:
            building['chars'][char]['buffChar'].append({'buffData':[{'buffId':ident,'cond':{'phase':0,'level':1}}]})
    return raw


def data(raw=None):
    result=aura_data(values() if raw is None else raw)
    result.building_control_group_catalog=ControlGroupCatalog(result.building_staff_catalog,
        result.building_morale_rules,result.constants['termDescriptionDict'],result.characters)
    return result


def frame(actors):
    result={'rooms':{'cc':{'kind':'CONTROL','level':3,'status':'WORKING','comfort':0}},'workers':{}}
    qualified={}
    for ident,(char,AP) in enumerate(actors,1):
        result['workers'][str(ident)]={'char_id':char,'slot_id':'cc','index':ident-1,'ap':AP}
        qualified[str(ident)]={'phase':0,'level':1}
    return result,qualified
