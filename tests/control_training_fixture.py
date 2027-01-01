"""Authored three auras and an explicit three-member LGD term."""
import copy
from types import SimpleNamespace

from training_assist_player_fixture import SLOT
from training_assist_player_fixture import tables as ordinary_tables

from terralocal.server.gamedata.building_control_training import ControlTrainingCatalog
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_skill_effects import SkillEffectCatalog
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_trading import TradingCatalog
from terralocal.server.gamedata.building_training import TrainingCatalog
from terralocal.server.gamedata.building_training_skills import TrainingSkillCatalog


def values():
    result = ordinary_tables()
    building,chars = result['building_data'],result['character_table']
    building['rooms']['CONTROL']['phases'][2]['maxStationedNum'] = 5
    building['rooms']['DORMITORY']['phases'][0]['maxStationedNum'] = 5
    names = {'a':'教务甲','b':'教务乙','c':'教务丙','lgd1':'同事甲','lgd2':'同事乙','lgd3':'同事丙','alter':'同事甲异格'}
    for ident,name in names.items():
        char = 'char_control_'+ident
        chars[char] = {**copy.deepcopy(chars['char_other']),'name':name,'isNotObtainable':False}
        building['chars'][char] = {'charId':char,'maxManpower':86400,'buffChar':[]}
        if 'charword_table' in result:
            words = result['charword_table']
            words['voiceLangDict'][char] = copy.deepcopy(words['voiceLangDict']['char_other'])
            words['charDefaultTypeDict'][char] = words['charDefaultTypeDict']['char_other']
    def add(ident,char,text,phase=0):
        building['buffs'][ident] = {'buffId':ident,'buffName':ident,'roomType':'CONTROL','description':text,
            'targets':[],'efficiency':0,'buffCategory':'AUTHORED'}
        building['chars'][char]['buffChar'].append({'buffData':[{'buffId':ident,'cond':{'phase':phase,'level':1}}]})
    for ident in ('a','b','c'):
        add('control-train-'+ident,'char_control_'+ident,
            '进驻控制中枢时，如训练室有干员在进行技能专精，则该干员的专精技能训练速度+5%（同种效果取最高）')
    add('control-LGD','char_control_c','当与<$cc.g.lgd>龙门近卫局</>干员进驻控制中枢一起工作时，所有制造站生产力+3%（同种效果取最高）',2)
    add('fixed-manufacture','char_staff_third','进驻控制中枢时，所有制造站生产力+2%（同种效果取最高）')
    result['gamedata_const']['termDescriptionDict'] = {'cc.g.lgd':{'termId':'cc.g.lgd','termName':'龙门近卫局',
        'description':'包含以下干员\n同事甲、同事乙、同事丙'}}
    return result


def data(raw=None):
    raw = values() if raw is None else copy.deepcopy(raw)
    building,chars = raw['building_data'],raw['character_table']
    staff = StaffCatalog(building,chars,data_hash='authored-control-training')
    morale = MoraleRules(building,staff)
    subject = SimpleNamespace(raw_tables=raw,table=lambda name:raw[name],character=lambda char:chars[char],
        item=lambda ident:raw['item_table']['items'][ident],manifest={'hash':staff.data_hash},characters=chars,
        constants=raw['gamedata_const'],building_staff_catalog=staff,building_morale_rules=morale,
        building_skill_effects_catalog=SkillEffectCatalog(staff),
        building_manufacture_catalog=ManufactureCatalog(building,raw['item_table']['items'],raw['stage_table']['stages'],data_hash=staff.data_hash),
        building_trading_catalog=TradingCatalog(building,raw['item_table']['items'],data_hash=staff.data_hash))
    subject.building_training_skill_catalog = TrainingSkillCatalog(building,chars,staff,data_hash=staff.data_hash,
        subclasses={'fighter':{'subProfessionId':'fighter','subProfessionName':'斗士'}})
    subject.training_catalog = TrainingCatalog(subject)
    subject.building_control_training_catalog = ControlTrainingCatalog(staff,morale,subject.constants['termDescriptionDict'],chars)
    return subject


def frame(specs=(), *, helper=True, helper_AP=10000):
    rooms = {'cc':{'kind':'CONTROL','level':3,'status':'WORKING','comfort':0},
        SLOT:{'kind':'TRAINING','level':3,'status':'WORKING','comfort':0},
        'factory':{'kind':'MANUFACTURE','level':1,'status':'STOPPED','comfort':0}}
    workers = {'1':{'char_id':'char_synthetic','slot_id':SLOT,'index':1,'ap':123},
        '2':{'char_id':'char_other','slot_id':SLOT if helper else '', 'index':0 if helper else -1,'ap':helper_AP}}
    qualified = {'1':{'phase':2,'level':1},'2':{'phase':0,'level':1}}
    for ident,(char,AP,phase) in enumerate(specs,3):
        workers[str(ident)] = {'char_id':char,'slot_id':'cc','index':ident-3,'ap':AP}
        qualified[str(ident)] = {'phase':phase,'level':1}
    return {'rooms':rooms,'workers':workers},qualified
