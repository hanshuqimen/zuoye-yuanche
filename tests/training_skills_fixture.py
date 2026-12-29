"""Authored training modifiers, qualifications and exact AP; no official data."""

import copy
from types import SimpleNamespace

from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_training_skills import ALL, TrainingSkillCatalog

UNIT = 3600
IDENTITY = "authored-training-assist"


def tables():
    characters = {}
    for ident, profession, branch in (("teacher", "WARRIOR", "fighter"), ("student", "WARRIOR", "fighter"),
            ("lord", "WARRIOR", "lord"), ("sniper", "SNIPER", "fastshot"), ("caster", "CASTER", "corecaster")):
        characters[ident] = {"profession": profession, "subProfessionId": branch,
            "phases": [{"maxLevel": value} for value in (50, 70, 90)]}
    building = {"trainingData": {"basicSpeedBuff": 0.05}, "manpowerDisplayFactor": UNIT,
        "comfortManpowerRecoverFactor": 100, "controlData": {"basicCostBuff": -1}, "tiredApThreshold": 10,
        "rooms": {kind: {"id": kind, "phases": [{"maxStationedNum": capacity}]} for kind, capacity in
            (("TRAINING", 2), ("DORMITORY", 5), ("MANUFACTURE", 3), ("TRADING", 3))},
        "dormData": {"phases": [{"manpowerRecover": 10}]},
        "manufactManpowerCostByNum": [0, 0, -1, -2], "tradingManpowerCostByNum": [0, 0, -1, -2],
        "buffs": {}, "chars": {ident: {"charId": ident, "maxManpower": 24 * UNIT, "buffChar": []}
            for ident in characters}}
    values = {"building_data": building, "character_table": characters, "subclasses": {
        branch: {"subProfessionId": branch, "subProfessionName": label} for branch, label in
            (("fighter", "斗士"), ("lord", "领主"), ("fastshot", "速射手"), ("corecaster", "中坚术师"))}}
    add(values, "universal", "进驻训练室协助位时，干员的专精技能训练速度+25%", ALL, 25)
    add(values, "first", "进驻训练室协助位时，近卫干员的专精技能训练速度+30%，如果本次训练专精技能至1级，则训练速度额外+45%", ["WARRIOR"], 30)
    add(values, "branch", "进驻训练室协助位时，近卫干员的专精技能训练速度+30%，如果训练位干员分支为斗士，则训练速度额外+45%", ["WARRIOR"], 30)
    add(values, "cost", "进驻训练室协助近卫干员训练专精技能至3级时，心情每小时消耗+1", ["WARRIOR"], 0)
    add(values, "third", "进驻训练室协助位时，如果本次训练专精技能至3级，专精技能训练速度+70%", ALL, 0)
    add(values, "dual", "进驻训练室协助位时，近卫与狙击干员的专精技能训练速度+50%，心情每小时消耗+1", ["WARRIOR", "SNIPER"], 50)
    add(values, "unsupported", "进驻训练室协助位时，根据未绑定累计次数改变下一次训练", ALL, 0)
    groups(values, [("universal", 0, 1), ("first", 1, 1), ("branch", 2, 1)], [("cost", 2, 1)])
    return values


def add(values, ident, text, targets, efficiency):
    values["building_data"]["buffs"][ident] = {"buffId": ident, "buffName": "Authored " + ident,
        "roomType": "TRAINING", "buffCategory": "AUTHORED", "description": text,
        "efficiency": efficiency, "targets": list(targets)}


def groups(values, *groups, char="teacher"):
    values["building_data"]["chars"][char]["buffChar"] = [{"buffData": [
        {"buffId": ident, "cond": {"phase": phase, "level": level}} for ident, phase, level in group]} for group in groups]


def data(values=None, *, identity=IDENTITY):
    values = tables() if values is None else copy.deepcopy(values)
    staff = StaffCatalog(values["building_data"], values["character_table"], data_hash=identity)
    catalog = TrainingSkillCatalog(values["building_data"], values["character_table"], staff,
        data_hash=identity, subclasses=values["subclasses"])
    return SimpleNamespace(catalog=catalog, staff=staff, values=values)


def instructor(*, char="teacher", phase=0, level=1, ap=24 * UNIT):
    return {"char_id": char, "phase": phase, "level": level, "ap": ap}
