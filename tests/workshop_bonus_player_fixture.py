"""Authored counter owner and qualified recipes on the existing v8 AP trajectory."""

from natural_building_fixture import command
from test_friend_relations import post
from workshop_original_cost_fixture import UNIT as UNIT
from workshop_original_cost_fixture import data as original_data
from workshop_original_cost_fixture import frame as frame
from workshop_original_cost_fixture import make_room as original_room
from workshop_original_cost_fixture import tables as original_tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import accounts
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.gamedata.building_workshop_bonus import (
    CAUSE,
    KARMA,
    KEYS,
    TERM_TEXT,
    TEXT,
    BonusCatalog,
)
from terralocal.server.persistence import models as m

OWNER = "char_staff_third"


def tables(*, cause_level=1, karma_phase=1):
    values = original_tables()
    building, terms = values["building_data"], values["gamedata_const"].setdefault("termDescriptionDict", {})
    for index, ident in enumerate((CAUSE, KARMA), 1):
        add_buff(values, ident, "Authored counter placeholder")
        building["buffs"][ident]["description"] = TEXT[ident]
        term = f"cc.w.ncdeer{index}"
        terms[term] = {"termId": term, "description": TERM_TEXT[ident]}
    building["workshopBonus"] = {OWNER: list(KEYS)}
    building["chars"][OWNER]["buffChar"] = [
        {"buffData": [{"buffId": CAUSE, "cond": {"phase": 0, "level": cause_level}}]},
        {"buffData": [{"buffId": KARMA, "cond": {"phase": karma_phase, "level": 1}}]},
    ]
    building["workshopFormulas"]["self"]["apCost"] = UNIT
    return values


def data(values=None, *, identity="authored-workshop-bonus-player"):
    values = tables() if values is None else values
    result = original_data(values, identity=identity)
    result.building_workshop_bonus_catalog = BonusCatalog(values["building_data"], values["gamedata_const"],
        result.building_workshop_catalog, result.building_staff_catalog, data_hash=identity)
    return result


def bank(person):
    return command(person.runtime, manufacture._point)[1].production["workshop_context"]["bonus"]


def make_room(tmp_path, *, values=None, phase=0, adopted=True, bonus_adopted=False, staffed=True, ap=24 * UNIT):
    values = tables() if values is None else values
    for person in original_room(tmp_path, values=values, adopted=adopted, staffed=False, ap=ap):
        if phase:
            def qualify(ctx):
                ctx.operator(3).evolve_phase = phase
                ctx.operator(3).level = 1
                ctx.session.flush()
                morale.refresh(ctx)
            command(person.runtime, qualify)
        if bonus_adopted:
            command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Explicit authored counter capability", bonus=True))
        if staffed:
            result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "bonus-fixture-assign")
            assert result.status_code == 200, result.json()
        person.rest_count = 0
        yield person


def rest(person):
    """Recover through an ordinary dorm after explicit QA time advance, never refill AP."""
    previous = bank(person)
    person.rest_count += 1
    result = post(person, "/building/assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [3]},
        f"bonus-rest-{person.rest_count}")
    assert result.status_code == 200, result.json()
    with person.runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at += 86400
        person.token = accounts.login(session, person.runtime.settings, name="Doctor")["secret"]
    result = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]},
        f"bonus-return-{person.rest_count}")
    assert result.status_code == 200, result.json()
    assert bank(person) == previous


def prime_cause(person, *, target=39):
    """Accumulate from zero through player crafts, with one ordinary dorm rest."""
    from test_building_workshop import process

    assert target in (36, 39) and bank(person)[OWNER] == [0, 0]
    assert process(person, "build", 6, key="prime-cause-24").status_code == 200
    rest(person)
    assert process(person, "build", 3, key="prime-cause-36").status_code == 200
    if target == 39:
        assert process(person, "self", 3, key="prime-cause-39").status_code == 200
    assert bank(person)[OWNER] == [target, 0]
