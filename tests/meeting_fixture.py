"""Original small meeting tables; no official clue names, IDs or resources."""
from hire_save_fixture import tables as base_tables


def tables():
    values = base_tables()
    building = values['building_data']
    building['meetingSlotId'] = 'function_c'
    building['meetingData'] = {'basicSpeedBuff': 0.07, 'phases': [
        {'gatheringSpeed': speed, 'friendSlotInc': friends, 'maxVisitorNum': visitors}
        for speed, friends, visitors in [(11, 2, 3), (17, 4, 5), (19, 6, 8)]]}
    for phase in building['rooms']['MEETING']['phases']:
        phase['maxStationedNum'] = 2
    values['item_table']['items']['SOCIAL_PT'] = {'itemId': 'SOCIAL_PT', 'itemType': 'SOCIAL_PT', 'name': 'Authored credit'}
    values['clue_data'] = {
        'clues': [{'clueId': kind + str(number), 'clueType': kind, 'clueName': 'Authored clue ' + kind,
                   'number': number} for kind in ('AUTH_A', 'AUTH_B') for number in (1, 2)],
        'clueTypes': [{'clueType': 'AUTH_A', 'clueNumber': 1}, {'clueType': 'AUTH_B', 'clueNumber': 2}],
        'receiveTimeBonus': [{'receiveTimes': 1, 'receiveBonus': 9}, {'receiveTimes': 2, 'receiveBonus': 3}],
        'messageLeaveBoardConstData': {'visitorBonus': 4, 'visitorBonusLimit': 20, 'visitorToWeek': 6, 'visitorPreWeek': 7,
            'bonusToast': 'Authored visitor credit', 'bonusLimitText': 'Authored limit {0}/{1}',
            'recordsTextBonus': 'Authored records {0}', 'recordsTextTip': 'Authored prior week'},
        'inventoryLimit': 3, 'outputBasicBonus': 6, 'outputOperatorsBonus': 7, 'cluePointLimit': 91,
        'expiredDays': 4, 'transferBonus': 9, 'recycleBonus': 2, 'expiredBonus': 3,
        'communicationDuration': 1200, 'initiatorBonus': 40, 'participantsBonus': 8, 'commuFoldDuration': 2.5}
    return values
