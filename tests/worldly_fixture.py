"""Explicit authored nine-rule dependencies; no imported official tables."""
import copy
from types import SimpleNamespace

from training_clock_fixture import data as ordinary_data

from terralocal.server.gamedata.building_hire import HireRules
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_training_skills import ALL, TrainingSkillCatalog
from terralocal.server.gamedata.building_worldly import WorldlyCatalog

UNIT = 3600
NAMES = {"dusk": "夕", "ling": "令", "chong": "重岳", "nothing": "乌有", "berry": "桑葚",
    "yu": "余", "nian": "年", "shu": "黍", "wang": "望"}


def values():
    result = copy.deepcopy(ordinary_data(full_consumers=True).raw_tables)
    building, chars = result["building_data"], result["character_table"]
    building["rooms"]["CONTROL"]["phases"][2]["maxStationedNum"] = 5
    for ident, row in chars.items():
        row.update(name="Authored " + ident, isNotObtainable=False)
    for ident, name in NAMES.items():
        char = "world_" + ident
        chars[char] = {**copy.deepcopy(chars["char_synthetic"]), "name": name}
        building["chars"][char] = {"charId": char, "maxManpower": 24*UNIT, "buffChar": []}

    def add(ident, kind, description, *actors):
        building["buffs"][ident] = {"buffId": ident, "buffName": ident, "buffCategory": "AUTHORED",
            "roomType": kind, "description": description, "targets": list(ALL) if kind == "TRAINING" else [], "efficiency": 0}
        for actor in actors:
            building["chars"]["world_"+actor]["buffChar"].append({"buffData": [{"buffId": ident,
                "cond": {"phase": 0 if actor != "yu" else 2, "level": 1}}]})

    fire = "<$cc.bd_b1><@cc.rem>人间烟火</></>"
    info = "<$cc.bd_a1><@cc.rem>感知信息</></>"
    sui = "<$cc.g.sui><@cc.kw>岁</></>"
    add("dusk-low", "CONTROL", "进驻控制中枢时，控制中枢内所有干员的心情每小时恢复+0.05；当自身心情处于12以下时，"+fire+"+15", "dusk")
    add("dusk-high", "CONTROL", "进驻控制中枢时，自身心情每小时消耗+0.5；当自身心情大于12时，"+info+"+10", "dusk")
    add("ling-switch", "CONTROL", "进驻控制中枢时，当自身心情大于12时，"+fire+"+15；当自身心情处于12以下时，"+info+"+10", "ling")
    add("ling-reset", "CONTROL", "进驻控制中枢时，消除当前控制中枢内所有"+sui+"干员自身心情消耗的影响", "ling")
    add("chong-count", "CONTROL", "进驻控制中枢时，自身心情每小时消耗+0.5；每个"+sui+"干员进驻在宿舍和活动室以外的设施则"+fire+"+5（最多5名）", "chong")
    add("chong-recovery", "CONTROL", "进驻控制中枢时，<$cc.c.room2>其他设施</>内处于工作状态的干员心情每小时恢复+0.05；同时每有20点"+fire+"，则额外+0.05，（与控制中枢加成有<$cc.c.sui2_1>特殊比较规则</>）", "chong")
    add("nothing-count", "TRADING", "进驻贸易站时，宿舍内每有1名干员则"+fire+"+1，同时每有1点"+fire+"，则订单获取效率+1%", "nothing")
    add("berry-slots", "HIRE", "进驻人力办公室时，每个招募位（不包含初始招募位）+10点<"+fire, "berry")
    add("yu-training", "TRAINING", "进驻训练室协助位时，心情每小时消耗+1，每1点"+fire+"+1%专精技能训练速度", "yu")
    terms = {
        "cc.g.sui": {"termId": "cc.g.sui", "termName": "岁", "description": "包含以下干员\n年、夕、令、重岳、黍、余、望"},
        "cc.bd_b1": {"termId": "cc.bd_b1", "termName": "人间烟火", "description": "可影响巫术结晶相关技能\n由以下干员的基建技能提供\n夕、令、重岳、乌有、桑葚"},
        "cc.bd_a1": {"termId": "cc.bd_a1", "termName": "感知信息", "description": "Other complete authored providers are outside this context"},
        "cc.c.room2": {"termId": "cc.c.room2", "termName": "其他设施", "description": "包含以下设施\n发电站、制造站、贸易站、人力办公室、会客室"},
        "cc.c.sui2_1": {"termId": "cc.c.sui2_1", "termName": "特殊比较规则", "description": "在公事公办，孤光共照，巴别塔之帜提供的其他设施每小时心情恢复值中取最高生效"}}
    return result, terms


def source(inputs=None):
    inputs, terms = values() if inputs is None else copy.deepcopy(inputs)
    building, chars = inputs["building_data"], inputs["character_table"]
    staff = StaffCatalog(building, chars, data_hash="authored-worldly")
    ordinary = TrainingSkillCatalog(building, chars, staff, data_hash=staff.data_hash,
        subclasses={"fighter": {"subProfessionId": "fighter", "subProfessionName": "斗士"}})
    morale = MoraleRules(building, staff)
    hire = HireRules(building, data_hash=staff.data_hash, locked_strings=["通关0-2后解锁"]*2 + ["人力办公室2级后解锁", "人力办公室3级后解锁"])
    catalog = WorldlyCatalog(staff, ordinary, morale, hire, terms, chars)
    return SimpleNamespace(catalog=catalog, ordinary=ordinary, staff=staff, morale=morale, hire=hire, values=inputs, terms=terms)


def frame():
    rooms = {"cc": {"kind": "CONTROL", "level": 3, "status": "WORKING", "comfort": 0},
        "office": {"kind": "HIRE", "level": 3, "status": "STOPPED", "comfort": 0},
        "trade": {"kind": "TRADING", "level": 1, "status": "STOPPED", "comfort": 0},
        "dorm": {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0},
        "power": {"kind": "POWER", "level": 1, "status": "WORKING", "comfort": 0},
        "function_a": {"kind": "TRAINING", "level": 3, "status": "WORKING", "comfort": 0}}
    specs = [("dusk", "cc", 0, 11*UNIT), ("ling", "cc", 1, 13*UNIT), ("chong", "cc", 2, 24*UNIT),
        ("nothing", "trade", 0, 24*UNIT), ("berry", "office", 0, 24*UNIT), ("yu", "function_a", 0, 24*UNIT),
        ("nian", "power", 0, 0), ("shu", "dorm", 0, 0), ("wang", "", -1, 24*UNIT)]
    workers = {str(i): {"char_id": "world_"+char, "slot_id": slot, "index": index, "ap": ap}
        for i, (char, slot, index, ap) in enumerate(specs, 1)}
    workers["10"] = {"char_id": "char_other", "slot_id": "function_a", "index": 1, "ap": 123}
    workers["11"] = {"char_id": "char_staff_third", "slot_id": "dorm", "index": 1, "ap": 0}
    qualifications = {ident: {"phase": 2 if ident in {"6", "10"} else 0, "level": 1} for ident in workers}
    return {"rooms": rooms, "workers": workers}, qualifications
