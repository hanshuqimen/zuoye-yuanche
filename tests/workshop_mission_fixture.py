"""Authored permanent task targets attached to the existing workshop world."""

from natural_building_fixture import command
from workshop_player_fixture import make_room as player_room
from workshop_player_fixture import tables as player_tables

from terralocal.server.domain import workshop_missions as tasks
from terralocal.server.persistence import models as m


def tables(values=None):
    values = player_tables() if values is None else values
    missions = values["mission_table"]
    info = missions["guideMissionGroupInfo"]
    specifications = [
        ("ws_open", "GUIDE", None, None, [
            ("ws_guide_primary", "WorkshopSynthesis", ["0", "1", "crafted"], None),
            ("ws_guide_after", "WorkshopSynthesis", ["0", "2", "crafted"], "ws_guide_primary"),
            ("ws_guide_bonus", "WorkshopExBonus", ["0", "1"], None)]),
        ("ws_guide_gate", "GUIDE", None, "main_00-11#f#", [
            ("ws_guide_gated", "WorkshopSynthesis", ["0", "1", "crafted"], None)]),
        ("ws_guide_future", "GUIDE", "guide_root", None, [
            ("ws_guide_later", "WorkshopSynthesis", ["0", "1", "crafted"], None)]),
        ("ws_sub_open", "SUB", None, None, [
            ("ws_sub_count", "WorkshopSynthesis", ["0", "4", "skill_result"], None),
            ("ws_sub_after", "WorkshopSynthesis", ["0", "4", "skill_result"], "ws_sub_count"),
            ("ws_sub_material", "WorkshopSynthesis", ["0", "6", "material"], None),
            ("ws_sub_secondary", "WorkshopSynthesis", ["0", "1", "secondary"], None),
            ("ws_sub_crafted", "WorkshopSynthesis", ["0", "2", "crafted"], None)]),
        ("ws_sub_gate", "SUB", None, "main_00-11#f#", [
            ("ws_sub_gated", "WorkshopSynthesis", ["0", "1", "crafted"], None)]),
        ("ws_sub_future", "SUB", "guide_root", None, [
            ("ws_sub_later", "WorkshopSynthesis", ["0", "1", "crafted"], None)]),
    ]
    for group, category, previous, gate, entries in specifications:
        missions["missionGroups"][group] = {"id": group, "type": category, "missionIds": [row[0] for row in entries],
            "preMissionGroup": previous, "period": None, "startTs": -1, "endTs": -1,
            "rewards": [{"id": "4001", "type": "GOLD", "count": 3}] if category == "GUIDE" else None}
        if category == "GUIDE":
            info[group] = {"groupId": group, "sortId": max((row["sortId"] for row in info.values()), default=0) + 1}
        for ident, template, params, predecessor in entries:
            missions["missions"][ident] = {"id": ident, "type": category, "template": template,
                "templateType": "0", "param": params, "missionGroup": group, "periodicalPoint": 0,
                "countEndTs": -1, "preMissionIds": [predecessor] if predecessor else None,
                "unlockCondition": "StageCondition" if gate else None, "unlockParam": ["3", gate] if gate else None,
                "rewards": [{"id": "4001", "type": "GOLD", "count": 3}]}
    return values


def make_room(tmp_path, *, staffed=False, values=None):
    yield from player_room(tmp_path, values=tables() if values is None else values, staffed=staffed)


def progress(person, ident):
    with person.runtime.database.transaction(write=False) as session:
        row = session.get(m.MissionProgress, (person.id, ident, "permanent"))
        return row.progress if row is not None else None


def history(person):
    return command(person.runtime, tasks.history, person.id)
