"""Authored recipes and two independent qualification groups; no official resources."""

from workshop_processing_fixture import UNIT as UNIT
from workshop_processing_fixture import add_buff
from workshop_processing_fixture import data as fixed_data
from workshop_processing_fixture import tables as fixed_tables

from terralocal.server.gamedata.building_workshop_bonus import (
    CAUSE,
    KARMA,
    KEYS,
    TERM_TEXT,
    TEXT,
    BonusCatalog,
)

OWNER = "char_synthetic"


def tables():
    values = fixed_tables()
    building, terms = values["building_data"], values["gamedata_const"].setdefault("termDescriptionDict", {})
    for index, ident in enumerate((CAUSE, KARMA), 1):
        add_buff(values, ident, "Authored counter placeholder")
        building["buffs"][ident]["description"] = TEXT[ident]
        term = f"cc.w.ncdeer{index}"
        terms[term] = {"termId": term, "description": TERM_TEXT[ident]}
    building["workshopBonus"] = {OWNER: list(KEYS)}
    # Authored phase1 unlock models gating; the retail phase2 owner is checked separately.
    building["chars"][OWNER]["buffChar"] = [
        {"buffData": [{"buffId": CAUSE, "cond": {"phase": 0, "level": 1}}]},
        {"buffData": [{"buffId": KARMA, "cond": {"phase": 1, "level": 1}}]},
    ]
    return values


def data(values=None, *, identity="authored-workshop-bonus"):
    values = tables() if values is None else values
    result = fixed_data(values, identity=identity)
    result.building_workshop_bonus_catalog = BonusCatalog(values["building_data"], values["gamedata_const"],
        result.building_workshop_catalog, result.building_staff_catalog, data_hash=identity)
    return result


def catalog(values=None, *, identity="authored-workshop-bonus"):
    return data(values, identity=identity).building_workshop_bonus_catalog
