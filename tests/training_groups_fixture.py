"""Authored term membership and placement roles; no imported game files."""

import copy
from types import SimpleNamespace

from training_skills_fixture import add, data, groups, tables

from terralocal.server.gamedata.building_training_groups import TrainingGroupCatalog
from terralocal.server.gamedata.building_training_skills import ALL


def values():
    result = tables()
    labels = {"teacher": "导师", "student": "学员", "lord": "领主", "sniper": "狙击", "caster": "术师"}
    for ident, row in result["character_table"].items():
        row.update(name=labels[ident], isNotObtainable=False, groupId="same-unrelated-affiliation")
    result["character_table"]["outsider"] = {**copy.deepcopy(result["character_table"]["student"]), "name": "外人"}
    result["building_data"]["chars"]["outsider"] = {"charId": "outsider", "maxManpower": 86400, "buffChar": []}
    add(result, "group_a", "进驻训练室协助位时，基建内（不包含副手及活动室使用者）每名"
        "<$authored.a><@cc.kw>群体甲</></>干员为当前干员的专精技能训练速度+10%（最多生效2名）", ALL, 0)
    add(result, "group_b", "进驻训练室协助位时，心情每小时消耗+1，基建内（不包含副手及活动室使用者）每名"
        "<$authored.b><@cc.kw>群体乙</></>干员为当前干员的专精技能训练速度+5%（最多生效1名）", ALL, 0)
    groups(result, [("universal", 0, 1)], [("group_a", 1, 1)], [("group_b", 2, 1)])
    result["terms"] = {
        "authored.a": {"termId": "authored.a", "termName": "群体甲", "description": "包含以下干员\n导师、学员、领主"},
        "authored.b": {"termId": "authored.b", "termName": "群体乙", "description": "包含以下干员\n狙击、术师"}}
    return result


def source(inputs=None, *, identity="authored-training-groups"):
    inputs = values() if inputs is None else copy.deepcopy(inputs)
    subject = data(inputs, identity=identity)
    catalog = TrainingGroupCatalog(subject.catalog, inputs["terms"], inputs["character_table"])
    return SimpleNamespace(catalog=catalog, ordinary=subject.catalog, staff=subject.staff, values=inputs)
