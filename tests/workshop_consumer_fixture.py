"""Authored v6 production base, three owned operators and one fixed workshop skill."""

import copy

from hire_save_fixture import tables as office_tables
from natural_building_fixture import command, qualify, start
from workshop_fixture import tables as recipe_tables
from workshop_processing_fixture import add_buff

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_hire as office
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_workshop_adoption as workshop


def tables(*, meeting=False):
    if meeting:
        from meeting_fixture import tables as meeting_tables

        values = meeting_tables()
    else:
        values = office_tables()
    recipes = recipe_tables()
    for key in ("workshopData", "workshopFormulas"):
        values["building_data"][key] = copy.deepcopy(recipes["building_data"][key])
    for key in ("crafted", "skill_result", "chip_result", "high", "secondary"):
        values["item_table"]["items"][key] = copy.deepcopy(recipes["item_table"]["items"][key])
    add_buff(values, "workshop-fixed", "副产品的产出概率提升80%")
    add_buff(values, "workshop-later", "副产品的产出概率提升100%")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"] = [
        {
            "buffData": [
                {"buffId": "workshop-fixed", "cond": {"phase": 0, "level": 1}},
                {"buffId": "workshop-later", "cond": {"phase": 0, "level": 3}},
            ]
        }
    ]
    values["gamedata_const"]["initCharIdList"] = ["char_synthetic", "char_other", "char_staff_third"]
    return values


def make_runtime(tmp_path, *, adopted=True, staffed=True, values=None, meeting=False, balances=None, workshop_level=1):
    runtime = start(tmp_path, tables(meeting=meeting) if values is None else values)
    qualify(runtime, stage="main_00-02", stars=3)

    def prepare(ctx):
        ctx.change_item("material", 10000)
        ctx.change_item("7001", 10)
        ctx.change_item("7002", 10)
        construction.prepare(
            ctx,
            list(runtime.construction_catalog.slot_ids),
            {
                "central": {"room_id": "CONTROL", "level": 3},
                "output_a": {"room_id": "POWER", "level": 3},
                "function_a": {"room_id": "WORKSHOP", "level": workshop_level},
                "function_b": {"room_id": "HIRE", "level": 1},
                "output_b": {"room_id": "MANUFACTURE", "level": 1},
                "output_c": {"room_id": "TRADING", "level": 1},
                **({"function_c": {"room_id": "MEETING", "level": 1}} if meeting else {}),
            },
            labor_value=runtime.construction_catalog.capacity(runtime.construction_catalog.slot_ids),
            reason="Explicit workshop consumer QA rooms; not natural initialization",
        )
        staffing.assign(ctx, "function_b", [1])
        staffing.assign(ctx, "function_c" if meeting else "output_b", [2])
        morale.prepare(
            ctx,
            {"1": 1000, "2": 2000, "3": 3000} if balances is None else balances,
            {
                "central": "WORKING",
                "output_a": "WORKING",
                "function_a": "INSTANT",
                "function_b": "WORKING",
                "output_b": "STOPPED",
                "output_c": "STOPPED",
                **({"function_c": "WORKING"} if meeting else {}),
            },
            reason="Explicit AP; workshop adoption must preserve all balances",
        )
        manufacture.adopt(ctx, reason="Existing manufacturing source")
        trading.adopt(
            ctx, {"output_c": {"strategy": "O_GOLD", "enabled": True}}, reason="Existing trading source"
        )
        manufacture.plan(ctx, "output_b", "made-gold", 10)
        office.adopt(ctx, reason="Existing power and office sources")
        if meeting:
            from meeting_collection_fixture import extras

            from terralocal.server.domain import building_meeting_collection as collection

            collection.adopt(ctx, reason="Existing explicit meeting consumer", extras=extras())
        if adopted:
            workshop.adopt(ctx, reason="Explicit workshop instant consumer")
        if staffed:
            staffing.assign(ctx, "function_a", [3])
            morale.refresh(ctx)

    command(runtime, prepare)
    return runtime
