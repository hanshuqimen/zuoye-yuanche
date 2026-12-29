"""Authored training work and shared production/AP sources; no native fixture."""

import copy

from meeting_fixture import tables as meeting_tables
from test_building_skill_effects import CHARS
from test_building_skill_effects import data as fixed_data
from training_fixture import tables as training_tables

from terralocal.server.domain import building_skill_simulation as clock
from terralocal.server.domain.building_training_clock import Station, Work
from terralocal.server.gamedata.building_training import TrainingCatalog
from terralocal.server.gamedata.building_training_skills import ALL, TrainingSkillCatalog

UNIT = 3600
SLOT = "function_a"


def data(*, text="进驻训练室协助位时，干员的专精技能训练速度+25%", targets=ALL,
        efficiency=25, control_cost=0, display_factor=UNIT, other_skills=(), full_consumers=False):
    authored = training_tables()

    def edit(values):
        building = values["building_data"]
        building["manpowerDisplayFactor"], building["tiredApThreshold"] = display_factor, 10
        building["controlData"]["basicCostBuff"] = control_cost
        building["trainingData"] = copy.deepcopy(authored["building_data"]["trainingData"])
        for phase in building["rooms"]["TRAINING"]["phases"]:
            phase["maxStationedNum"] = 2
        for name in ("manufactManpowerCostByNum", "tradingManpowerCostByNum"):
            building[name] = [0] * len(building[name])
        building["manufactData"]["phases"][0]["outputCapacity"] = 2
        for recipe in building["manufactFormulas"].values():
            recipe["costPoint"], recipe["weight"] = 100, 1
        if full_consumers:
            original = meeting_tables()
            building["rooms"]["MEETING"] = copy.deepcopy(building["rooms"]["HIRE"])
            building["rooms"]["MEETING"]["id"] = "MEETING"
            building["meetingSlotId"] = original["building_data"]["meetingSlotId"]
            building["meetingData"] = {"basicSpeedBuff": 0.1, "phases": [
                {"gatheringSpeed": 10, "friendSlotInc": 1, "maxVisitorNum": 2}
                for _ in building["rooms"]["MEETING"]["phases"]]}
            for phase in building["rooms"]["MEETING"]["phases"]:
                phase["maxStationedNum"] = 2
            building["hireData"] = {"basicSpeedBuff": 0.1, "phases": [
                {"economizeRate": 0, "refreshTimes": 2, "resSpeed": 10} for _ in building["rooms"]["HIRE"]["phases"]]}
            building["humanResourceLimit"] = 100
            building["powerData"], building["laborRecoverTime"] = {"basicSpeedBuff": 0.05, "phases": None}, 10
            values["clue_data"] = copy.deepcopy(original["clue_data"])
            values["clue_data"]["cluePointLimit"] = 100
            for ident in ("char_joint_office", "char_joint_meeting"):
                values["character_table"][ident] = copy.deepcopy(values["character_table"][CHARS[2]])
                building["chars"][ident] = {**copy.deepcopy(building["chars"][CHARS[2]]), "charId": ident, "buffChar": []}
        for ident, row in values["character_table"].items():
            row["phases"] = copy.deepcopy(authored["character_table"]["char_synthetic"]["phases"])
            row["profession"], row["subProfessionId"] = "WARRIOR", "fighter"
            for skill in row["skills"]:
                skill["levelUpCostCond"] = copy.deepcopy(authored["character_table"]["char_synthetic"]["skills"][0]["levelUpCostCond"])
                for phase, duration in zip(skill["levelUpCostCond"], (260, 520, 780), strict=True):
                    phase["lvlUpTime"] = duration
            if ident in building["chars"]:
                building["chars"][ident]["maxManpower"] = 24 * display_factor
        building["buffs"]["authored-0-0"]["efficiency"] = efficiency

    subject = fixed_data([[('TRAINING', text, list(targets))], [], list(other_skills)], edit=edit)
    attach(subject, subject.raw_tables)
    subject.qualifications = {"1": {"phase": 0, "level": 1}, "2": {"phase": 2, "level": 1},
        "3": {"phase": 0, "level": 1}}
    if full_consumers:
        from terralocal.server.gamedata.building_hire import HireRules
        from terralocal.server.gamedata.building_meeting import MeetingRules
        from terralocal.server.gamedata.building_power import PowerRules

        building = subject.table("building_data")
        identity = subject.manifest["hash"]
        subject.building_meeting_rules = MeetingRules(building, subject.table("clue_data"),
            subject.table("item_table")["items"], data_hash=identity)
        subject.building_hire_rules = HireRules(building, data_hash=identity)
        subject.building_power_rules = PowerRules(building, data_hash=identity)
        subject.qualifications.update({"4": {"phase": 0, "level": 1}, "5": {"phase": 0, "level": 1}})
    return subject


def attach(subject, values):
    subject.raw_tables = values
    subject.manifest = {"hash": subject.building_staff_catalog.data_hash, "tables": subject.raw_tables}
    subject.characters = subject.raw_tables["character_table"]
    subject.table = lambda name: subject.raw_tables[name]
    subject.character = lambda ident: subject.characters[ident]
    subject.item = lambda ident: subject.raw_tables["item_table"]["items"][ident]
    subject.training_catalog = TrainingCatalog(subject)
    subject.building_training_skill_catalog = TrainingSkillCatalog(subject.table("building_data"), subject.characters,
        subject.building_staff_catalog, data_hash=subject.manifest["hash"], subclasses={
            "fighter": {"subProfessionId": "fighter", "subProfessionName": "斗士"}})
    return subject


def frame(*, trainer="1", trainee="2", ap=(10000, 123, 10000), level=3):
    value = {"rooms": {SLOT: {"kind": "TRAINING", "level": level, "status": "TRAINEE", "comfort": 0}},
        "workers": {str(i): {"char_id": char, "slot_id": "", "index": -1, "ap": balance}
            for i, (char, balance) in enumerate(zip(CHARS, ap, strict=True), 1)}}
    for index, ident in enumerate((trainer, trainee)):
        if ident is not None:
            value["workers"][ident].update(slot_id=SLOT, index=index)
    return value


def station(*, trainer="1", trainee="2", remaining=260, initial=0, skill=0):
    return Station(SLOT, trainer, trainee, Work(skill, initial, remaining) if remaining is not None else None)


def run(subject, state, work, seconds, *, queues=None, stations=None, **options):
    queues, stations = queues or {}, stations or {}
    return clock.advance(subject, state, queues, stations, seconds, subject.qualifications,
        enabled={slot: True for slot in queues}, trading_enabled={slot: True for slot in stations},
        training_station=work, **options)
