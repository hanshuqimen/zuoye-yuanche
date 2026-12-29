"""Authored paid training through normal URLs; explicit base, people and AP."""

import copy
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from fastapi.testclient import TestClient
from natural_building_fixture import command, start
from training_fixture import tables as mastery_tables
from workshop_consumer_fixture import tables as base_tables

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_training as training
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.building_training_skills import ALL
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m

NOW = 1_800_300_000
SLOT = "function_c"


def tables():
    values, authored = base_tables(), mastery_tables()
    building = values["building_data"]
    building["trainingData"] = copy.deepcopy(authored["building_data"]["trainingData"])
    building["manpowerDisplayFactor"], building["controlData"]["basicCostBuff"] = 3600, 0
    building["tiredApThreshold"] = 0
    building["buffs"] = {"training-helper": {"buffId": "training-helper", "buffName": "Authored helper",
        "roomType": "TRAINING", "buffCategory": "AUTHORED", "description": "进驻训练室协助位时，干员的专精技能训练速度+25%",
        "efficiency": 25, "targets": list(ALL)}}
    for phase in building["rooms"]["TRAINING"]["phases"]:
        phase["maxStationedNum"] = 2
    for char_id, character in values["character_table"].items():
        reference = authored["character_table"]["char_synthetic"]
        character["phases"] = copy.deepcopy(reference["phases"])
        character["allSkillLvlup"] = copy.deepcopy(reference["allSkillLvlup"])
        character["profession"], character["subProfessionId"] = "WARRIOR", "fighter"
        for skill in character["skills"]:
            skill["levelUpCostCond"] = copy.deepcopy(reference["skills"][0]["levelUpCostCond"])
            for condition, duration in zip(skill["levelUpCostCond"], (260, 520, 780), strict=True):
                condition["lvlUpTime"] = duration
        if char_id in building["chars"]:
            building["chars"][char_id]["maxManpower"], building["chars"][char_id]["buffChar"] = 86400, []
    building["chars"]["char_other"]["buffChar"] = [{"buffData": [
        {"buffId": "training-helper", "cond": {"phase": 0, "level": 1}}]}]
    return values


def make_runtime(tmp_path, *, balances=None, values=None, ap_prepared=True):
    runtime = start(tmp_path, tables() if values is None else values)

    def prepare(ctx):
        for item_id in ("material", "book"):
            ctx.change_item(item_id, 1000)
        ctx.change_item("4001", 100000)
        ctx.operator(1).evolve_phase, ctx.operator(1).skill_level = 2, 7
        placements = {"central": {"room_id": "CONTROL", "level": 3},
            "output_a": {"room_id": "POWER", "level": 3}, "function_b": {"room_id": "HIRE", "level": 1},
            SLOT: {"room_id": "TRAINING", "level": 3}, "dorm_a": {"room_id": "DORMITORY", "level": 1}}
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids), placements,
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason="Authored assistant transaction QA; room/material/qualification preparation is explicit")
        training._room(ctx)
        if ap_prepared:
            morale.prepare(ctx, {"1": 123, "2": 10000, "3": 10000} if balances is None else balances,
                {"central": "WORKING", "output_a": "WORKING", "function_b": "STOPPED", SLOT: "TRAINEE", "dorm_a": "REST"},
                reason="Explicit authored AP; no maximum refill or retail opening claim")

    command(runtime, prepare)
    with TestClient(create_game_app(runtime)) as client:
        yield SimpleNamespace(runtime=runtime, client=client, token=runtime._test_token)
    runtime.database.close()


def post(world, route, body, key):
    return world.client.post("/building/" + route, json=body, headers={"secret": world.token, "seqnum": key})


def assign(world, trainer=2, trainee=1, key="assign-helper"):
    return post(world, "assignChar", {"roomSlotId": SLOT, "charInstIdList": [trainer, trainee]}, key)


def begin(world, key="begin-mastery"):
    return post(world, "upgradeSpecialization", {"skillIndex": 0}, key)


def clock(world, offset):
    command(world.runtime, lambda ctx: setattr(ctx.session.get(m.ServerClockState, 1), "fixed_at", NOW + offset))


def inspect(world):
    with world.runtime.database.transaction(write=False) as session:
        ctx = Context(session, world.runtime.data, 1)
        room, jobs, trained = training.history(ctx)
        point = session.get(m.BuildingMoraleCursor, 1)
        return SimpleNamespace(room=copy.deepcopy(room.definition), jobs=[{
            column.name: copy.deepcopy(getattr(job, column.name)) for column in m.TrainingJob.__table__.columns} for job in jobs],
            masteries={key: skill.mastery for key, skill in trained.items()},
            books=ctx.balance("book"), material=ctx.balance("material"), gold=ctx.balance("4001"),
            frame=copy.deepcopy(point.frame), production=copy.deepcopy(point.production),
            starts=len([row for row in ctx.rows(m.DomainEvent) if row.event_type == training.STARTED]),
            completions=len([row for row in ctx.rows(m.DomainEvent) if row.event_type == training.COMPLETED]),
            source_count=len(ctx.rows(m.TrainingAssistVersion)))


def sql_rows(runtime):
    with closing(sqlite3.connect(runtime.database.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'")]
        return {name: db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names}
