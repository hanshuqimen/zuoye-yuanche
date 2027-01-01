"""Authored paired penalty/capacity and explicit Karlan membership."""
import copy

from control_group_fixture import data as group_data
from control_group_fixture import values as group_values

from terralocal.server.gamedata.building_control_trade import ControlTradeCatalog


def values():
    raw=group_values()
    b,chars=raw['building_data'],raw['character_table']
    for char,name in [('char_trade_karlan_a','贸易同事甲'),('char_trade_karlan_b','贸易同事乙')]:
        chars[char]={**copy.deepcopy(chars['char_other']),'name':name,'isSpChar':False}
        b['chars'][char]={'charId':char,'maxManpower':86400,'buffChar':[]}
        if 'charword_table' in raw:
            words=raw['charword_table']
            words['voiceLangDict'][char]=copy.deepcopy(words['voiceLangDict']['char_other'])
            words['charDefaultTypeDict'][char]=words['charDefaultTypeDict']['char_other']
    raw['gamedata_const']['termDescriptionDict']['cc.g.karlan']['description']+='、贸易同事甲、贸易同事乙'
    b['buffs']['control-Karlan-trade']={'buffId':'control-Karlan-trade','buffName':'Authored complete calculation',
        'roomType':'CONTROL','buffCategory':'AUTHORED','efficiency':0,'targets':[],
        'description':'进驻控制中枢时，每个进驻在贸易站的<$cc.g.karlan>谢拉格</>干员，订单获取效率-15%，订单上限+6'}
    b['chars']['char_group_gnosis']['buffChar'].append({'buffData':[{'buffId':'control-Karlan-trade','cond':{'phase':2,'level':1}}]})
    return raw


def data(raw=None):
    result=group_data(values() if raw is None else raw)
    result.building_control_trade_catalog=ControlTradeCatalog(result.building_staff_catalog,
        result.building_morale_rules,result.building_control_group_catalog)
    return result


def frame(*,count=1,provider_AP=10000,provider_phase=2,target_AP=10000):
    result={'rooms':{'cc':{'kind':'CONTROL','level':3,'status':'WORKING','comfort':0},
        'trade':{'kind':'TRADING','level':3,'status':'WORKING','comfort':0}},'workers':{
        '1':{'char_id':'char_group_gnosis','slot_id':'cc','index':0,'ap':provider_AP}}}
    qualified={'1':{'phase':provider_phase,'level':1}}
    targets=('char_group_karlan_peer','char_trade_karlan_a','char_trade_karlan_b')
    for ident,char in enumerate(targets[:count],2):
        result['workers'][str(ident)]={'char_id':char,'slot_id':'trade','index':ident-2,'ap':target_AP}
        qualified[str(ident)]={'phase':0,'level':1}
    return result,qualified
