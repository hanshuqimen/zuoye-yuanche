"""Authored named companions and meeting rooms, with no official table fixture."""
import copy
from fractions import Fraction as F

from control_lda_fixture import data as base_data
from control_lda_fixture import values as base_values
from meeting_fixture import tables as meeting_tables

from terralocal.server.gamedata.building_control_support import ControlSupportCatalog
from terralocal.server.gamedata.building_meeting import MeetingRules

LEE, PAIR, AAK, AMIYA = 'char_support_all', 'char_support_pair', 'char_support_peer', 'char_support_target'
HIGH, LOW, ALL, PAIR0, PAIR2 = ('support-high', 'support-low', 'support-all', 'support-pair0', 'support-pair2')


def values():
    raw, meeting = base_values(), meeting_tables()
    chars, building = raw['character_table'], raw['building_data']
    for key in ('meetingSlotId', 'meetingData'):
        building[key] = copy.deepcopy(meeting['building_data'][key])
    building['rooms']['MEETING'] = copy.deepcopy(meeting['building_data']['rooms']['MEETING'])
    raw['clue_data'] = copy.deepcopy(meeting['clue_data'])
    raw['clue_data']['cluePointLimit'] = 10000
    raw['item_table']['items']['SOCIAL_PT'] = copy.deepcopy(meeting['item_table']['items']['SOCIAL_PT'])
    for char, name in ((LEE, '整体教务'), (PAIR, '双人教务'), (AAK, '同伴乙'), (AMIYA, '同伴甲')):
        chars[char] = {**copy.deepcopy(chars['char_other']), 'name': name, 'isSpChar': False}
        building['chars'][char] = {'charId': char, 'maxManpower': 86400, 'buffChar': []}
        if 'charword_table' in raw:
            raw['charword_table']['voiceLangDict'][char] = copy.deepcopy(raw['charword_table']['voiceLangDict']['char_other'])
            raw['charword_table']['charDefaultTypeDict'][char] = raw['charword_table']['charDefaultTypeDict']['char_other']
    for ident, text in (
        (HIGH, '进驻控制中枢时，会客室线索搜集速度+25%（同种效果取最高）'),
        (LOW, '进驻控制中枢时，会客室线索搜集速度+15%（同种效果取最高）'),
        (ALL, '当与同伴乙进驻控制中枢一起工作时，控制中枢内所有干员心情每小时恢复+0.25'),
        (PAIR0, '当与同伴甲一起进驻控制中枢时，自身和同伴甲心情每小时恢复+0.05'),
        (PAIR2, '当与同伴甲一起进驻控制中枢时，自身和同伴甲心情每小时恢复+0.1'),
    ):
        building['buffs'][ident] = {'buffId': ident, 'buffName': 'Authored support ' + ident,
            'description': text, 'roomType': 'CONTROL', 'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED'}
    building['chars'][LEE]['buffChar'] = [
        {'buffData': [{'buffId': ALL, 'cond': {'phase': 0, 'level': 1}}]},
        {'buffData': [{'buffId': HIGH, 'cond': {'phase': 2, 'level': 1}}]}]
    building['chars'][PAIR]['buffChar'] = [
        {'buffData': [{'buffId': PAIR0, 'cond': {'phase': 0, 'level': 1}},
            {'buffId': PAIR2, 'cond': {'phase': 2, 'level': 1}}]},
        {'buffData': [{'buffId': LOW, 'cond': {'phase': 2, 'level': 1}}]}]
    return raw


def data(raw=None):
    result = base_data(values() if raw is None else raw)
    result.building_control_support_catalog = ControlSupportCatalog(result.building_staff_catalog,
        result.building_morale_rules, result.characters)
    result.building_meeting_rules = MeetingRules(result.raw_tables['building_data'], result.raw_tables['clue_data'],
        result.raw_tables['item_table']['items'], data_hash=result.building_morale_rules.data_hash)
    return result


def frame(*, phase=2, AP=1000):
    chars = (LEE, PAIR, AAK, AMIYA, 'char_other', 'char_synthetic')
    result = {'rooms': {'cc': {'kind': 'CONTROL', 'level': 3, 'status': 'WORKING', 'comfort': 0},
        'function_c': {'kind': 'MEETING', 'level': 1, 'status': 'WORKING', 'comfort': 0}}, 'workers': {}}
    qualifications = {}
    for i, char in enumerate(chars, 1):
        result['workers'][str(i)] = {'char_id': char, 'slot_id': 'cc' if i < 6 else 'function_c',
            'index': i - 1 if i < 6 else 0, 'ap': F(AP)}
        qualifications[str(i)] = {'phase': phase if char in (LEE, PAIR) else 0, 'level': 1}
    return result, qualifications
