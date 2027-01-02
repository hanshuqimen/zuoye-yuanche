"""Authored four-person LDA source, separate from local official tables."""
import copy

from control_group_fixture import data as base_data
from control_group_fixture import values as base_values

from terralocal.server.gamedata.building_control_lda import SKILL, ControlLDACatalog

PROVIDER = 'char_lda_provider'
PEERS = ('char_lda_peer1', 'char_lda_peer2', 'char_lda_peer3')
OUTSIDER = 'char_control_lgd2'
TEXT = ('进驻控制中枢时，控制中枢内每个<$cc.g.lda>鲤氏侦探事务所</>干员可使该派系干员额外恢复心情，'
    '同时每人可使控制中枢内所有干员的心情每小时恢复+0.2')


def values():
    raw = base_values()
    chars, building = raw['character_table'], raw['building_data']
    names = dict(zip((PROVIDER, *PEERS), ('侦探教务', '侦探甲', '侦探乙', '侦探丙'), strict=True))
    for char, name in names.items():
        chars[char] = {**copy.deepcopy(chars['char_other']), 'name': name, 'isSpChar': False}
        building['chars'][char] = {'charId': char, 'maxManpower': 86400, 'buffChar': []}
        if 'charword_table' in raw:
            raw['charword_table']['voiceLangDict'][char] = copy.deepcopy(raw['charword_table']['voiceLangDict']['char_other'])
            raw['charword_table']['charDefaultTypeDict'][char] = raw['charword_table']['charDefaultTypeDict']['char_other']
    building['buffs'][SKILL] = {'buffId': SKILL, 'buffName': 'Authored complete LDA recovery', 'roomType': 'CONTROL',
        'description': TEXT, 'targets': [], 'efficiency': 0, 'buffCategory': 'AUTHORED'}
    building['chars'][PROVIDER]['buffChar'] = [{'buffData': [{'buffId': SKILL, 'cond': {'phase': 2, 'level': 1}}]}]
    raw['gamedata_const']['termDescriptionDict']['cc.g.lda'] = {'termId': 'cc.g.lda', 'termName': '鲤氏侦探事务所',
        'description': '包含以下干员\n' + '、'.join(names.values())}
    return raw


def data(raw=None):
    subject = base_data(values() if raw is None else raw)
    subject.building_control_lda_catalog = ControlLDACatalog(subject.building_staff_catalog,
        subject.building_morale_rules, subject.constants['termDescriptionDict'], subject.characters)
    return subject


def frame(count=4, *, AP=1000):
    chars = (PROVIDER, *PEERS[:count - 1], OUTSIDER)
    current = {'rooms': {'cc': {'kind': 'CONTROL', 'level': 3, 'status': 'WORKING', 'comfort': 0}}, 'workers': {}}
    qualified = {}
    for i, char in enumerate(chars, 1):
        current['workers'][str(i)] = {'char_id': char, 'slot_id': 'cc', 'index': i - 1, 'ap': AP}
        qualified[str(i)] = {'phase': 2 if char == PROVIDER else 0, 'level': 1}
    return current, qualified
