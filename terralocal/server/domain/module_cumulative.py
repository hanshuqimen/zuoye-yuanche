"""Pinned skill totals and qualifying-battle totals for owned squad members.

The E2/display-time admission and successful-clear scope are explicit local
policies. They do not claim official failure, practice or other-mode eligibility.
Old specified-stage admissions keep their independent version and rule hashes.
"""

import json
import re

from terralocal.server.domain.battle_usage import MAX_TOTAL, restore_usage
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.module_missions import _FIELDS, _value
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "module-skill-cumulative-initial-admission-v1"
FORM_POLICY = "module-skill-cumulative-owned-form-admission-v2"
KEY = "module_cumulative_admission"
TEMPLATES = frozenset({"EquipmentSkillCast", "EquipmentSkillCastBattle"})
SHA = re.compile(r"[0-9a-f]{64}")


def _basis(data, mission):
    from terralocal.server.domain import character_templates
    from terralocal.server.domain.module_missions import _basis as ordinary_basis

    module = data.modules.modules[mission.module_id]
    if module.template_id is None:
        return ordinary_basis(data, mission)
    if (not character_templates.available(data) or module.special or module.category != "ADVANCED"
            or data.character_patches.owners.get(module.template_id) != module.char_id):
        return None
    initial = [data.modules.modules[key] for key in data.modules.by_character.get(mission.owner_id, ())
               if data.modules.modules[key].category == "INITIAL"]
    if len(initial) != 1 or initial[0].special or initial[0].template_id != module.template_id:
        return None
    base = initial[0]
    return {"id": base.id, "phase": base.show_phase, "level": base.show_level,
            "initial_get_time": base.get_time, "module_get_time": module.get_time}


def _rule(data, mission):
    module = data.modules.modules[mission.module_id]
    scoped = module.template_id is not None
    return {"policy":FORM_POLICY if scoped else POLICY, "id":mission.id, "module":mission.module_id, "template":mission.template,
            "parameters":list(mission.parameters), "owner":mission.owner_id, "target":mission.target,
            "basis":_basis(data, mission), **({"character_id": module.char_id, "template_id": module.template_id} if scoped else {})}


def rule_hash(data, mission):
    return fingerprint(_rule(data, mission))


def _values(rule):
    scoped = type(rule) is dict and rule.get("policy") == FORM_POLICY
    fields = {"policy","id","module","template","parameters","owner","target","basis"}
    if (type(rule) is not dict or set(rule) != (fields | ({"character_id", "template_id"} if scoped else set()))
            or rule["policy"] not in {POLICY, FORM_POLICY} or rule["template"] not in TEMPLATES):
        raise ValueError("Unknown cumulative rule")
    for key in ("id","module","owner"):
        _value("owner", rule[key])
    if scoped:
        for key in ("character_id", "template_id"):
            _value("owner", rule[key])
        if rule["template_id"] != rule["owner"] or rule["character_id"] == rule["template_id"]:
            raise ValueError("Invalid cumulative form ownership")
    params, roles = rule["parameters"], _FIELDS[rule["template"]]
    if type(params) is not list or len(params) != len(roles):
        raise ValueError("Invalid cumulative parameters")
    values = {role:_value(role, value) for role,value in zip(roles,params,strict=True)}
    if (type(rule["target"]) is not int or rule["target"] != values["target"]
            or values["owner"] != rule["owner"] or values.get("actor", rule["owner"]) != rule["owner"]):
        raise ValueError("Cumulative owner or target differs")
    basis = rule["basis"]
    if (type(basis) is not dict or set(basis) != {"id","phase","level","initial_get_time","module_get_time"}
            or type(basis["id"]) is not str or not 1 <= len(basis["id"]) <= 160
            or basis["id"].strip() != basis["id"]
            or type(basis["phase"]) is not int or basis["phase"] not in range(3)
            or type(basis["level"]) is not int or not 0 <= basis["level"] <= 100
            or any(type(basis[k]) is not int or not -(2**63) <= basis[k] < 2**63
                   for k in ("initial_get_time","module_get_time"))):
        raise ValueError("Invalid cumulative admission basis")
    return values


def _qualifies(member, basis, started_at):
    phase, level = member["evolvePhase"], member["level"]
    return (type(phase) is int and phase in range(3) and type(level) is int and 1 <= level <= 100
            and (phase > basis["phase"] or phase == basis["phase"] and level >= basis["level"])
            and type(started_at) is int and started_at >= max(0,basis["initial_get_time"],basis["module_get_time"]))


def _entries(ctx, battle, *, policy=POLICY):
    if battle.practice or battle.native_context.get("formation_mode") not in {"PLAYER_SQUAD","AUTO_BATTLE"}:
        return []
    candidates = [r for r in ctx.data.module_missions.missions.values() if r.template in TEMPLATES]
    owners = {r.owner_id for r in candidates}
    selected = {}
    for member in battle.squad_snapshot:
        if type(member) is not dict:
            raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "战斗阵容记录无效", 503)
        template = member.get("tmplId")
        actor = member.get("charId") if template is None else template
        scoped = template not in (None, member.get("charId"))
        if actor not in owners or scoped and policy != FORM_POLICY:
            continue
        ident, index = member["charInstId"], member["skillIndex"]
        if type(ident) is not int or ident < 1 or ctx.operator(ident).char_id != member["charId"]:
            raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "累计任务干员身份无效", 503)
        if scoped:
            from terralocal.server.domain import battle_templates

            try:
                battle_templates.validate(ctx.data, battle)
                owned = ctx.session.get(m.OperatorTemplate, (ident, template))
                if owned is None or owned.gamedata_hash != ctx.data.manifest["hash"]:
                    raise ValueError("Selected form is not owned")
            except (ValueError, KeyError, TypeError):
                raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "累计任务所需形态或开战绑定无效", 503) from None
        skills = ctx.data.character_template(member["charId"], template)["skills"] if scoped else ctx.data.character(member["charId"])["skills"]
        if not skills:
            continue
        if type(index) is not int or index not in range(len(skills)):
            raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "累计任务技能选择无效", 503)
        selected[actor] = (member, skills[index]["skillId"])
    result = []
    for mission in candidates:
        basis, pair = _basis(ctx.data,mission), selected.get(mission.owner_id)
        if basis is None or pair is None:
            continue
        member, skill = pair
        if (not _qualifies(member,basis,battle.started_at) or skill not in mission.values["skill"]
                or mission.values.get("actor",mission.owner_id) != mission.owner_id):
            continue
        rule = _rule(ctx.data,mission)
        _values(rule)
        result.append({"mission_id":mission.id, "rule_hash":fingerprint(rule), "rule":rule,
                       "operator_id":member["charInstId"], "actor_id":mission.owner_id,
                       "skill_id":skill, "skill_index":member["skillIndex"]})
    return sorted(result,key=lambda r:r["mission_id"])


def freeze(ctx, battle):
    entries = _entries(ctx, battle, policy=FORM_POLICY)
    value = {"policy":FORM_POLICY if any(row["rule"]["policy"] == FORM_POLICY for row in entries) else POLICY,
             "data_hash":ctx.data.manifest["hash"], "formation_hash":fingerprint(battle.squad_snapshot), "entries":entries}
    return {"value":value, "hash":fingerprint(value)}


def _envelope(saved, formation, data_hash):
    if (type(saved) is not dict or set(saved) != {"value","hash"} or type(saved["value"]) is not dict):
        raise ValueError("Invalid cumulative envelope")
    value = saved["value"]
    if (set(value) != {"policy","data_hash","formation_hash","entries"} or saved["hash"] != fingerprint(value)
            or value["policy"] not in {POLICY, FORM_POLICY} or type(data_hash) is not str or SHA.fullmatch(data_hash) is None
            or value["data_hash"] != data_hash or value["formation_hash"] != fingerprint(formation)
            or type(value["entries"]) is not list):
        raise ValueError("Invalid cumulative envelope binding")
    if value["policy"] == FORM_POLICY and (type(formation) is not list or any(type(row) is not dict for row in formation)):
        raise ValueError("Invalid cumulative form formation")
    seen = set()
    for entry in value["entries"]:
        if (type(entry) is not dict
                or set(entry) != {"mission_id","rule_hash","rule","operator_id","actor_id","skill_id","skill_index"}
                or type(entry["operator_id"]) is not int or entry["operator_id"] < 1
                or type(entry["skill_index"]) is not int or entry["skill_index"] not in range(3)):
            raise ValueError("Invalid cumulative entry")
        values = _values(entry["rule"])
        if (entry["mission_id"] != entry["rule"]["id"] or entry["actor_id"] != values["owner"]
                or entry["skill_id"] not in values["skill"] or entry["rule_hash"] != fingerprint(entry["rule"])
                or entry["mission_id"] in seen):
            raise ValueError("Invalid or duplicate cumulative entry binding")
        seen.add(entry["mission_id"])
        if entry["rule"]["policy"] == FORM_POLICY:
            members = [row for row in formation if type(row.get("charInstId")) is int and row["charInstId"] == entry["operator_id"]]
            if value["policy"] != FORM_POLICY or len(members) != 1:
                raise ValueError("Cumulative form entry needs a unique versioned member")
            member = members[0]
            snapshot = member.get("templateSnapshot")
            if (member.get("charId") != entry["rule"]["character_id"] or member.get("tmplId") != entry["rule"]["template_id"]
                    or type(member.get("skillIndex")) is not int or member["skillIndex"] != entry["skill_index"] or type(snapshot) is not dict
                    or snapshot.get("data_hash") != data_hash or type(snapshot.get("skills")) is not list
                    or entry["skill_index"] >= len(snapshot["skills"])
                    or type(snapshot["skills"][entry["skill_index"]]) is not dict
                    or snapshot["skills"][entry["skill_index"]].get("skillId") != entry["skill_id"]):
                raise ValueError("Cumulative form entry differs from the frozen selected form")
    if value["policy"] == FORM_POLICY and not any(row["rule"]["policy"] == FORM_POLICY for row in value["entries"]):
        raise ValueError("Cumulative form version must contain a form rule")
    return value


def _observation(entry, usage):
    values = _values(entry["rule"])
    deployed = entry["rule"]["character_id"] if entry["rule"]["policy"] == FORM_POLICY else entry["actor_id"]
    if (usage is None or usage.characters is None or usage.skills is None
            or entry["actor_id"] != values["owner"] or entry["skill_id"] not in values["skill"]
            or not any(actor == deployed and kind == "SPAWN" and count > 0
                       for actor,kind,count in usage.characters)):
        return 0, 0
    count = dict(((a,s),c) for a,s,c in usage.skills).get((entry["actor_id"],entry["skill_id"]),0)
    gain = count if entry["rule"]["template"] == "EquipmentSkillCast" else int(count >= values["threshold"])
    return count, gain


def credit(ctx, battle, usage, stars):
    saved = battle.native_context.get(KEY)
    if saved is None:
        return  # Never add cumulative admission to starts made before this policy.
    try:
        value = _envelope(saved,battle.squad_snapshot,ctx.data.manifest["hash"])
        if value["entries"] != _entries(ctx,battle,policy=value["policy"]):
            raise ValueError("Cumulative admission changed")
    except (KeyError,TypeError,ValueError):
        raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "存档中的累计任务准入记录无效", 503) from None
    if stars not in {2,3} or battle.practice:
        return
    for entry in value["entries"]:
        count, gain = _observation(entry,usage)
        if gain <= 0:
            continue
        mission = ctx.data.module_missions.missions[entry["mission_id"]]
        row = ctx.session.get(m.ModuleMissionProgress,(ctx.account_id,mission.id,entry["rule_hash"]))
        old = ctx.session.get(m.ModuleMissionEvent,(battle.id,mission.id,entry["rule_hash"]))
        if old is not None:
            if (row is None or old.account_id != ctx.account_id or old.operator_id != entry["operator_id"]
                    or old.observed_count != count):
                raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "累计任务已有来源与本次结算不一致", 503)
            continue
        if row is not None:
            from terralocal.server.domain.module_missions import _validate_row

            _validate_row(row,mission)
            if row.operator_id != entry["operator_id"]:
                raise DomainError("INVALID_MODULE_CUMULATIVE_STATE", "累计任务进度所属干员不一致", 503)
            if row.progress == row.target:
                continue
        else:
            row = m.ModuleMissionProgress(account_id=ctx.account_id, mission_id=mission.id,
                rule_hash=entry["rule_hash"], module_id=mission.module_id, operator_id=entry["operator_id"],
                progress=0, target=mission.target, battle_id=battle.id, updated_at=ctx.now,
                data_hash=ctx.data.manifest["hash"])
            ctx.session.add(row)
        before = row.progress
        row.progress = min(row.target,row.progress + gain)
        row.battle_id, row.updated_at, row.data_hash = battle.id, ctx.now, ctx.data.manifest["hash"]
        ctx.session.flush()
        ctx.session.add(m.ModuleMissionEvent(battle_id=battle.id, mission_id=mission.id,
            rule_hash=entry["rule_hash"], account_id=ctx.account_id, operator_id=entry["operator_id"],
            observed_count=count, credited_at=ctx.now))
        ctx.emit("ModuleMissionProgressed", row.progress - before, mission_id=mission.id, battle_id=battle.id)
        if row.progress == row.target:
            ctx.emit("ModuleMissionCompleted", mission_id=mission.id, battle_id=battle.id)


def has_entry(context, row):
    if type(context) is not dict:
        return False
    saved = context.get(KEY)
    if type(saved) is not dict or type(saved.get("value")) is not dict:
        return False
    entries = saved["value"].get("entries")
    return type(entries) is list and any(type(entry) is dict and entry.get("mission_id") == row["mission_id"]
        and entry.get("rule_hash") == row["rule_hash"] for entry in entries)


def validate_saved_row(data, db, row, events, actor, current_mission):
    """Reconstruct bounded totals from every pinned source, including retired rules."""
    if not events:
        raise ValueError("累计任务缺少进度来源")
    total, latest, latest_gain = 0, None, 0
    for event in events:
        source = db.execute("SELECT * FROM battle_sessions WHERE id=?",(event["battle_id"],)).fetchone()
        if (source is None or source["account_id"] != row["account_id"] or source["state"] != "FINISHED"
                or source["practice"] or event["operator_id"] != row["operator_id"]
                or type(event["credited_at"]) is not int or event["credited_at"] < 0
                or source["finished_at"] != event["credited_at"]
                or type(event["observed_count"]) is not int or not 1 <= event["observed_count"] <= MAX_TOTAL):
            raise ValueError("累计任务战斗来源无效")
        context, formation = json.loads(source["native_context"]), json.loads(source["squad_snapshot"])
        value = _envelope(context[KEY],formation,context["gamedata_hash"])
        matches = [r for r in value["entries"] if r.get("mission_id") == row["mission_id"]
                   and r.get("rule_hash") == row["rule_hash"]]
        if len(matches) != 1:
            raise ValueError("累计任务准入不唯一")
        entry = matches[0]
        parent_id = entry["rule"].get("character_id", entry["actor_id"])
        if (set(entry) != {"mission_id","rule_hash","rule","operator_id","actor_id","skill_id","skill_index"}
                or entry["operator_id"] != row["operator_id"] or parent_id != actor["char_id"]
                or entry["rule_hash"] != fingerprint(entry["rule"])):
            raise ValueError("累计任务准入身份或规则指纹无效")
        rule = entry["rule"]
        _values(rule)
        if (rule["id"] != row["mission_id"] or rule["module"] != row["module_id"]
                or rule["owner"] != entry["actor_id"] or rule["target"] != row["target"]
                or current_mission is not None and rule != _rule(data,current_mission)):
            raise ValueError("累计任务保存规则不一致")
        members = [r for r in formation if r["charInstId"] == row["operator_id"]]
        stars = json.loads(source["settlement"])["stars"]
        if (context["formation_mode"] not in {"PLAYER_SQUAD","AUTO_BATTLE"} or len(members) != 1
                or members[0]["charId"] != actor["char_id"] or type(entry["skill_index"]) is not int
                or entry["skill_index"] not in range(3) or members[0]["skillIndex"] != entry["skill_index"]
                or not _qualifies(members[0],rule["basis"],source["started_at"])
                or type(stars) is not int or stars not in {2,3}):
            raise ValueError("累计任务开始条件或结算身份不符")
        if rule["policy"] == FORM_POLICY and db.execute(
                "SELECT 1 FROM operator_templates WHERE operator_id=? AND template_id=? AND gamedata_hash=?",
                (row["operator_id"], rule["template_id"], context["gamedata_hash"])).fetchone() is None:
            raise ValueError("累计任务历史缺少对应的已拥有形态")
        usage = restore_usage(context["usage_stats"])
        count, gain = _observation(entry,usage)
        if context["usage_hash"] != fingerprint(usage.canonical()) or count != event["observed_count"] or gain <= 0:
            raise ValueError("累计任务计数来源不符")
        total += gain
        if source["id"] == row["battle_id"]:
            if row["updated_at"] != event["credited_at"] or row["data_hash"] != context["gamedata_hash"]:
                raise ValueError("累计任务最近来源不符")
            latest, latest_gain = source["id"], gain
    if (latest is None or row["progress"] != min(row["target"],total)
            or total - latest_gain >= row["target"]):
        raise ValueError("累计任务总进度与唯一来源汇总不符")
