"""Owned group training fixtures through accepted authored snapshots, no hashing."""
import copy

from training_assist_player_fixture import make_runtime
from training_assist_player_fixture import tables as ordinary_tables
from training_group_clock_fixture import TEXT


def tables(*, old_helper=False, carry=False, unknown=False):
    values = ordinary_tables()
    building = values["building_data"]
    labels = {"char_synthetic": "学员", "char_other": "导师", "char_staff_third": "同伴"}
    for ident, row in values["character_table"].items():
        if ident in labels:
            row.update(name=labels[ident], isNotObtainable=False)
    values["gamedata_const"]["termDescriptionDict"] = {"authored.group": {
        "termId": "authored.group", "termName": "同伴", "description": "包含以下干员\n导师、同伴"}}
    building["buffs"]["authored-group"] = {**copy.deepcopy(building["buffs"]["training-helper"]),
        "buffId": "authored-group", "description": TEXT, "efficiency": 0}
    helper = "char_staff_third" if old_helper else "char_other"
    building["chars"][helper]["buffChar"] = [{"buffData": [
        {"buffId": "authored-group", "cond": {"phase": 0, "level": 1}}]}]
    if carry:
        from training_carry_fixture import TEXT as CARRY_TEXT

        building["buffs"]["authored-carry"] = {**copy.deepcopy(building["buffs"]["training-helper"]),
            "buffId": "authored-carry", "description": CARRY_TEXT, "efficiency": 0}
        building["chars"]["char_staff_third"]["buffChar"] = [{"buffData": [
            {"buffId": "authored-carry", "cond": {"phase": 0, "level": 1}}]}]
    if unknown:
        building["buffs"]["authored-unknown"] = {**copy.deepcopy(building["buffs"]["authored-group"]),
            "buffId": "authored-unknown", "description": "完整条件尚无来源的额外训练效果"}
        building["chars"][helper]["buffChar"].append({"buffData": [
            {"buffId": "authored-unknown", "cond": {"phase": 0, "level": 1}}]})
    return values


def world(tmp_path, **options):
    yield from make_runtime(tmp_path, values=tables(**options))
