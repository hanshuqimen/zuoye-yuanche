"""Versioned module mission admission and atomic specified-stage skill credit.

The initial module's declared display phase/level is our pinned local admission
basis. It is separate from the advanced module's material/unlock requirements;
native verification of that policy remains tracked in the project ledger.
"""

import json
import re
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain.battle_usage import BattleUsage, restore_usage
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "module-skill-stage-initial-admission-v1"
TEMPLATE = "EquipmentSkillCastStage"


def available(data):
    return data is not None and "uniequip_table" in data.manifest["tables"]


def _basis(data, mission):
    module = data.modules.modules[mission.module_id]
    initial = [data.modules.modules[key] for key in data.modules.by_character[mission.owner_id]
               if data.modules.modules[key].category == "INITIAL"]
    if module.template_id is not None or len(initial) != 1:
        return None
    base = initial[0]
    return {"id":base.id, "phase":base.show_phase, "level":base.show_level,
            "initial_get_time":base.get_time, "module_get_time":module.get_time}


def rule_hash(data, mission):
    from terralocal.server.domain import (
        module_cumulative,
        module_damage,
        module_event_battles,
        module_event_missions,
        module_event_totals,
        module_squad_missions,
    )

    if mission.template in module_cumulative.TEMPLATES:
        return module_cumulative.rule_hash(data, mission)
    if mission.template == module_squad_missions.TEMPLATE:
        return module_squad_missions.rule_hash(data, mission)
    if module_event_missions.supported(mission):
        return module_event_missions.rule_hash(data, mission)
    if module_damage.supported(mission) or module_damage.token_supported(data, mission):
        return module_damage.rule_hash(data, mission)
    if module_event_battles.supported(mission):
        return module_event_battles.rule_hash(data, mission)
    if module_event_totals.supported(mission):
        return module_event_totals.rule_hash(data, mission)
    return fingerprint({"policy":POLICY, "id":mission.id, "module":mission.module_id,
                        "template":mission.template, "parameters":mission.parameters,
                        "owner":mission.owner_id, "target":mission.target, "basis":_basis(data, mission)})


def _entries(ctx, battle):
    if (battle.practice or battle.native_context.get("formation_mode") not in {"PLAYER_SQUAD", "AUTO_BATTLE"}
            or not available(ctx.data)):
        return []
    candidates = [mission for mission in ctx.data.module_missions.missions.values()
                  if mission.template == TEMPLATE and mission.values["stage"] == battle.stage_id]
    owners = {mission.owner_id for mission in candidates}
    selected = {}
    for member in battle.squad_snapshot:
        if type(member) is not dict:
            raise DomainError("INVALID_MODULE_MISSION_STATE", "战斗编队记录无效", 503)
        if member.get("tmplId") not in (None, member.get("charId")):
            continue  # Template missions have their own unresolved admission contract.
        # Unrelated members can legitimately have no active skills. The battle
        # admission already validates their ownership; a task must not impose
        # its skill requirements on every other member of that formation.
        if member.get("charId") not in owners:
            continue
        if type(member.get("charInstId")) is not int or member["charInstId"] < 1:
            raise DomainError("INVALID_MODULE_MISSION_STATE", "任务干员实例标识无效", 503)
        op = ctx.operator(member["charInstId"])
        if op.char_id != member["charId"]:
            raise DomainError("INVALID_MODULE_MISSION_STATE", "战斗干员身份与保存不符", 503)
        skills = ctx.data.character(member["charId"])["skills"]
        index = member["skillIndex"]
        if type(index) is not int or not 0 <= index < len(skills):
            raise DomainError("INVALID_MODULE_MISSION_STATE", "战斗技能选择无效", 503)
        selected[member["charId"]] = (member, skills[index]["skillId"])
    entries = []
    for mission in candidates:
        basis = _basis(ctx.data, mission)
        pair = selected.get(mission.owner_id)
        if basis is None or pair is None:
            continue
        member, skill = pair
        phase, level = member["evolvePhase"], member["level"]
        if (type(phase) is not int or type(level) is not int
                or phase < basis["phase"] or phase == basis["phase"] and level < basis["level"]
                or battle.started_at < max(basis["initial_get_time"], basis["module_get_time"])
                or skill not in mission.values["skill"]):
            continue
        entries.append({"mission_id":mission.id, "rule_hash":rule_hash(ctx.data, mission),
                        "operator_id":member["charInstId"], "actor_id":mission.owner_id, "skill_id":skill})
    return sorted(entries, key=lambda row:row["mission_id"])


def freeze(ctx, battle):
    """Called only for an owned, newly admitted native battle, before response."""
    value = {"policy":POLICY, "data_hash":ctx.data.manifest["hash"],
             "formation_hash":fingerprint(battle.squad_snapshot), "entries":_entries(ctx, battle)}
    return {"value":value, "hash":fingerprint(value)}


def credit(ctx, battle, usage: BattleUsage | None, stars):
    context = battle.native_context
    saved = context.get("module_mission_admission")
    if saved is None:
        return  # Older starts are not retrospectively admitted.
    try:
        value = saved["value"]
        if (type(saved) is not dict or set(saved) != {"value", "hash"}
                or type(value) is not dict or set(value) != {"policy","data_hash","formation_hash","entries"}
                or saved["hash"] != fingerprint(value) or value["policy"] != POLICY
                or value["data_hash"] != ctx.data.manifest["hash"]
                or value["formation_hash"] != fingerprint(battle.squad_snapshot)
                or value["entries"] != _entries(ctx, battle)):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise DomainError("INVALID_MODULE_MISSION_STATE", "存档中的模组任务准入记录无效", 503) from None
    if (stars not in {2, 3} or battle.practice or usage is None or usage.characters is None or usage.skills is None):
        return
    spawned = {actor for actor, kind, count in usage.characters if kind == "SPAWN" and count > 0}
    counts = {(actor, skill):count for actor, skill, count in usage.skills}
    for entry in value["entries"]:
        mission = ctx.data.module_missions.missions[entry["mission_id"]]
        count = counts.get((entry["actor_id"], entry["skill_id"]), 0)
        if (stars < mission.values["stars"] or entry["actor_id"] not in spawned
                or count < mission.values["threshold"]):
            continue
        key = (ctx.account_id, mission.id, entry["rule_hash"])
        row = ctx.session.get(m.ModuleMissionProgress, key)
        if row is not None:
            _validate_row(row, mission)
            if row.operator_id != entry["operator_id"]:
                raise DomainError("INVALID_MODULE_MISSION_STATE", "模组任务干员与战斗准入不符", 503)
            if row.progress == row.target:
                continue
        else:
            row = m.ModuleMissionProgress(account_id=ctx.account_id, mission_id=mission.id,
                rule_hash=entry["rule_hash"], module_id=mission.module_id, operator_id=entry["operator_id"],
                progress=0, target=mission.target, battle_id=battle.id, updated_at=ctx.now,
                data_hash=ctx.data.manifest["hash"])
            ctx.session.add(row)
        row.progress = mission.target
        row.battle_id, row.updated_at = battle.id, ctx.now
        row.data_hash = ctx.data.manifest["hash"]
        ctx.session.flush()
        ctx.session.add(m.ModuleMissionEvent(battle_id=battle.id, mission_id=mission.id,
            rule_hash=entry["rule_hash"], account_id=ctx.account_id, operator_id=entry["operator_id"],
            observed_count=count, credited_at=ctx.now))
        ctx.emit("ModuleMissionCompleted", mission_id=mission.id, battle_id=battle.id)


def _validate_row(row, mission):
    if (row.module_id != mission.module_id or type(row.progress) is not int
            or type(row.target) is not int or row.target != mission.target
            or not 0 <= row.progress <= row.target):
        raise DomainError("INVALID_MODULE_MISSION_STATE", "存档中的模组任务进度无效", 503)


def snapshot(ctx, operators):
    if not available(ctx.data):
        return {"missions":{}}
    owned = {op.char_id for op in operators}
    owned_instances = {op.id:op.char_id for op in operators}
    missions = {key:mission for key, mission in ctx.data.module_missions.missions.items()
                if ctx.data.modules.modules[mission.module_id].char_id in owned}
    result = {key:{"value":0, "target":mission.target} for key, mission in missions.items()}
    for row in ctx.read_rows(m.ModuleMissionProgress):
        mission = missions.get(row.mission_id)
        if mission is None or row.rule_hash != rule_hash(ctx.data, mission):
            continue  # Preserve retired definitions without applying them to new rules.
        _validate_row(row, mission)
        if owned_instances.get(row.operator_id) != ctx.data.modules.modules[mission.module_id].char_id:
            raise DomainError("INVALID_MODULE_MISSION_STATE", "模组任务进度不属于当前账号干员", 503)
        result[row.mission_id]["value"] = row.progress
    return {"missions":result}


def preflight(data, path):
    """Read original/candidate saves before any writable startup or recovery."""
    from terralocal.server.persistence.migrations import MODULE_MISSION_REVISION, revision_at_least

    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"module_mission_progress", "module_mission_events"}
            present = tables & required
            revisions = ([r[0] for r in db.execute("SELECT version_num FROM alembic_version")]
                         if "alembic_version" in tables else [])
            if present != required:
                if present or any(revision_at_least(version, MODULE_MISSION_REVISION) for version in revisions):
                    raise ValueError("模组任务存档表不完整；已保留原保存")
                return
            for entity in (m.ModuleMissionProgress, m.ModuleMissionEvent):
                columns = {r[1] for r in db.execute('PRAGMA table_info("' + entity.__tablename__ + '")')}
                if set(entity.__table__.columns.keys()) - columns:
                    raise ValueError("模组任务存档字段不完整；已保留原保存")
            rows = [dict(r) for r in db.execute("SELECT * FROM module_mission_progress")]
            events = [dict(r) for r in db.execute("SELECT * FROM module_mission_events")]
            from terralocal.server.domain import (
                module_damage,
                module_event_battles,
                module_event_missions,
                module_event_totals,
                module_squad_missions,
            )

            module_squad_missions.validate_admissions(data, db)
            module_event_missions.validate_admissions(data, db)
            module_event_totals.validate_admissions(data, db)
            module_event_battles.validate_admissions(data, db)
            module_damage.validate_admissions(data, db)
            if not rows and not events:
                return
            if not available(data) or len(revisions) != 1 or not revision_at_least(revisions[0], MODULE_MISSION_REVISION):
                raise ValueError("模组任务保存缺少匹配数据或版本；已保留原保存")
            groups = {}
            for event in events:
                groups.setdefault((event["account_id"],event["mission_id"],event["rule_hash"]),[]).append(event)
            seen = set()
            for row in rows:
                key = (row["account_id"], row["mission_id"], row["rule_hash"])
                seen.add(key)
                if (any(type(row[k]) is not int for k in ("progress","target","updated_at","operator_id","account_id"))
                        or not 0 <= row["progress"] <= row["target"] <= 2**31 - 1 or row["target"] < 1
                        or row["updated_at"] < 0
                        or any(type(row[k]) is not str or re.fullmatch(r"[0-9a-f]{64}", row[k]) is None
                               for k in ("rule_hash","data_hash"))):
                    raise ValueError("模组任务进度数值或指纹无效")
                actor = db.execute("SELECT account_id,char_id FROM operators WHERE id=?", (row["operator_id"],)).fetchone()
                source = db.execute("SELECT * FROM battle_sessions WHERE id=?", (row["battle_id"],)).fetchone()
                if (actor is None or source is None or actor["account_id"] != row["account_id"]
                        or source["account_id"] != row["account_id"]
                        or db.execute("SELECT 1 FROM accounts WHERE id=?",(row["account_id"],)).fetchone() is None):
                    raise ValueError("模组任务来源不属于保存账号")
                mission = data.module_missions.missions.get(row["mission_id"])
                current = mission is not None and row["rule_hash"] == rule_hash(data, mission)
                if current:
                    _validate_row(SimpleNamespace(**row), mission)
                    if actor["char_id"] != data.modules.modules[mission.module_id].char_id:
                        raise ValueError("模组任务来源干员与定义不符")
                group = groups.get(key, [])
                if module_damage.has_entry(json.loads(source["native_context"]), row):
                    module_damage.validate_saved_row(data, db, row, group, actor, mission if current else None)
                    continue
                if row["progress"] == 0:
                    if group:
                        raise ValueError("模组任务零进度存在完成来源")
                    continue
                from terralocal.server.domain import module_cumulative

                if module_event_battles.has_entry(json.loads(source["native_context"]), row):
                    module_event_battles.validate_saved_row(data, db, row, group, actor, mission if current else None)
                    continue
                if module_event_totals.has_entry(json.loads(source["native_context"]), row):
                    module_event_totals.validate_saved_row(data, db, row, group, actor, mission if current else None)
                    continue
                if module_event_missions.has_entry(json.loads(source["native_context"]), row):
                    module_event_missions.validate_saved_row(data, db, row, group, actor, mission if current else None)
                    continue
                if module_squad_missions.has_entry(json.loads(source["native_context"]), row):
                    module_squad_missions.validate_saved_row(data, db, row, group, actor, mission if current else None)
                    continue
                if module_cumulative.has_entry(json.loads(source["native_context"]),row):
                    module_cumulative.validate_saved_row(data,db,row,group,actor,mission if current else None)
                    continue
                if len(group) != 1 or row["progress"] != row["target"] or row["target"] != 1:
                    raise ValueError("模组任务完成来源数量或目标不符")
                event = group[0]
                if (event["battle_id"] != row["battle_id"] or event["operator_id"] != row["operator_id"]
                        or event["credited_at"] != row["updated_at"] or type(event["observed_count"]) is not int
                        or not 1 <= event["observed_count"] <= 100000
                        or source["state"] != "FINISHED" or source["practice"]):
                    raise ValueError("模组任务完成来源记录无效")
                context = json.loads(source["native_context"])
                admission = context["module_mission_admission"]
                value = admission["value"]
                formation = json.loads(source["squad_snapshot"])
                settlement = json.loads(source["settlement"])
                usage = restore_usage(context["usage_stats"])
                if (context["formation_mode"] not in {"PLAYER_SQUAD","AUTO_BATTLE"}
                        or context["gamedata_hash"] != row["data_hash"] or value["data_hash"] != row["data_hash"]
                        or value["policy"] != POLICY or admission["hash"] != fingerprint(value)
                        or value["formation_hash"] != fingerprint(formation)
                        or context["usage_hash"] != fingerprint(usage.canonical())):
                    raise ValueError("模组任务战斗绑定或计数指纹无效")
                entries = [r for r in value["entries"] if r["mission_id"] == row["mission_id"]
                           and r["rule_hash"] == row["rule_hash"] and r["operator_id"] == row["operator_id"]]
                if len(entries) != 1 or usage.characters is None or usage.skills is None:
                    raise ValueError("模组任务缺少唯一的开始准入或结算计数")
                entry = entries[0]
                members = [r for r in formation if r["charInstId"] == row["operator_id"]]
                if (len(members) != 1 or members[0]["charId"] != actor["char_id"]
                        or entry["actor_id"] != actor["char_id"]
                        or not any(a == entry["actor_id"] and kind == "SPAWN" and count > 0
                                   for a,kind,count in usage.characters)
                        or dict(((a,s),c) for a,s,c in usage.skills).get((entry["actor_id"],entry["skill_id"]))
                            != event["observed_count"]):
                    raise ValueError("模组任务干员上场或技能来源不符")
                if current and (mission.template != TEMPLATE or source["stage_id"] != mission.values["stage"]
                        or settlement["stars"] < mission.values["stars"]
                        or entry["skill_id"] not in mission.values["skill"]
                        or event["observed_count"] < mission.values["threshold"]):
                    raise ValueError("模组任务完成条件与来源不符")
            if set(groups) - seen:
                raise ValueError("模组任务存在孤立完成来源")
    except DomainError as error:
        raise ValueError("模组任务保存不兼容；已保留原保存") from error
    except (sqlite3.DatabaseError, KeyError, TypeError, ValueError) as error:
        raise ValueError("模组任务保存无法验证；已保留原保存") from error
