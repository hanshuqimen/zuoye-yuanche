"""Owned synthetic carry actors, full material costs and explicit AP preparation."""
import copy

from training_assist_player_fixture import make_runtime
from training_assist_player_fixture import tables as ordinary_tables
from training_carry_fixture import TEXT

from terralocal.server.domain import building_training_state as state


def tables(*, ordinary_helper=False, first=28800):
    values = ordinary_tables()
    building = values['building_data']
    buff = copy.deepcopy(building['buffs']['training-helper'])
    buff.update(buffId='training-carry', buffName='Authored carry', description=TEXT, efficiency=0)
    building['buffs']['training-carry'] = buff
    teacher = 'char_staff_third' if ordinary_helper else 'char_other'
    building['chars'][teacher]['buffChar'] = [{'buffData': [
        {'buffId': 'training-carry', 'cond': {'phase': 0, 'level': 1}}]}]
    for character in values['character_table'].values():
        for skill in character['skills']:
            for source, duration in zip(skill['levelUpCostCond'], (first, 57600, 86400), strict=True):
                source['lvlUpTime'] = duration
    return values


def world(tmp_path, *, ordinary_helper=False, first=28800, helper_ap=86400):
    yield from make_runtime(tmp_path, values=tables(ordinary_helper=ordinary_helper, first=first),
        balances={'1': 123, '2': helper_ap, '3': 86400})


def meter(snapshot):
    context = snapshot.production['training_context']
    assert context['schema'] == state.CARRY_SCHEMA
    return context['station']['carry']
