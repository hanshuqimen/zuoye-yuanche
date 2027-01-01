"""Authored global training input on the exact joint clock."""
from types import SimpleNamespace

from worldly_clock_fixture import data as global_data
from worldly_clock_fixture import frame

from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_training_clock as training
from terralocal.server.domain import building_training_state as state
from terralocal.server.domain import building_worldly_state as worldly
from terralocal.server.gamedata.building_training import TrainingCatalog


def prepared(*, remaining=260, trainer_AP=86400, source=None):
    subject = global_data(source)
    subject.building_training_skill_catalog = subject.subject.ordinary
    raw = subject.subject.values
    reader = SimpleNamespace(table=lambda name:raw[name], character=lambda char:raw['character_table'][char],
        item=lambda ident:raw['item_table']['items'][ident],
        manifest={'hash':subject.subject.staff.data_hash})
    subject.training_catalog = TrainingCatalog(reader)
    current, qualified = frame([('world_dusk','cc',43219),('world_ling','cc',54000),
        ('world_yu','function_a',trainer_AP),('char_other','function_a',123)])
    current['rooms']['function_a'] = {'kind':'TRAINING','level':3,'status':'WORKING','comfort':0}
    qualified['4']['phase'] = 2
    members = {ident:{'char_id':row['char_id'],**qualified[ident]} for ident,row in current['workers'].items()}
    station = training.Station('function_a','3','4',training.Work(0,0,remaining) if remaining is not None else None,worldly=True)
    context = state.pack(subject,station,3,members)
    bound = skills.context(subject,{ident:{**row,'template':None} for ident,row in members.items()})
    value = skills.pack(subject,production.empty(subject,current),bound,training_context=context,
        worldly_context=worldly.context(subject))
    return subject,current,qualified,station,value
