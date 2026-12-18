"""Pinned specified-stage tasks excluding other members of declared professions.

The display-phase/time admission is the existing explicit local policy. Saved
formations, rather than today's role-page selection, define each profession.
"""

import json
import re
from types import SimpleNamespace

from terralocal.server.domain import battle_templates, module_cumulative
from terralocal.server.domain.battle_usage import MAX_TOTAL, restore_usage
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.module_missions import _FIELDS, _value
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "module-stage-profession-exclusion-initial-admission-v1"
ASSIST_POLICY = "module-stage-profession-exclusion-with-support-v2"
KEY = "module_squad_mission_admission"
TEMPLATE = "EquipmentSquadProEx"
PROFESSIONS = frozenset({"SNIPER", "CASTER", "WARRIOR", "SUPPORT", "PIONEER", "SPECIAL", "MEDIC", "TANK"})
SHA = re.compile(r"[0-9a-f]{64}")


def _rule(data, mission):
    module = data.modules.modules[mission.module_id]
    return {"policy": POLICY, "id": mission.id, "module": mission.module_id, "template": mission.template,
            "parameters": list(mission.parameters), "owner": mission.owner_id, "target": mission.target,
            "character_id": module.char_id, "template_id": module.template_id,
            "basis": module_cumulative._basis(data, mission)}


def rule_hash(data, mission):
    return fingerprint(_rule(data, mission))


def _values(rule):
    if (type(rule) is not dict or set(rule) != {"policy", "id", "module", "template", "parameters",
            "owner", "target", "character_id", "template_id", "basis"}
            or rule["policy"] != POLICY or rule["template"] != TEMPLATE or type(rule["target"]) is not int
            or rule["target"] != 1 or type(rule["parameters"]) is not list
            or len(rule["parameters"]) != len(_FIELDS[TEMPLATE])):
        raise ValueError("Invalid profession exclusion rule")
    for name in ("id", "module", "owner", "character_id"):
        _value("owner", rule[name])
    if rule["template_id"] is not None:
        _value("owner", rule["template_id"])
        if rule["template_id"] == rule["character_id"]:
            raise ValueError("Root module scope must be explicit")
    values = {key: _value(key, value) for key, value in zip(_FIELDS[TEMPLATE], rule["parameters"], strict=True)}
    if (values["owner"] != rule["owner"] or rule["owner"] != (rule["template_id"] or rule["character_id"])
            or not set(values["professions"]) <= PROFESSIONS):
        raise ValueError("Invalid profession exclusion owner or selector")
    basis = rule["basis"]
    if (type(basis) is not dict or set(basis) != {"id", "phase", "level", "initial_get_time", "module_get_time"}
            or type(basis["id"]) is not str or not 1 <= len(basis["id"]) <= 160 or basis["id"].strip() != basis["id"]
            or type(basis["phase"]) is not int or basis["phase"] not in range(3)
            or type(basis["level"]) is not int or not 0 <= basis["level"] <= 100
            or any(type(basis[k]) is not int or not -(2**63) <= basis[k] < 2**63
                   for k in ("initial_get_time", "module_get_time"))):
        raise ValueError("Invalid profession exclusion admission basis")
    return values


def _profiles(data, formation):
    return [{"operator_id": row["charInstId"], "character_id": row["charId"], "template_id": row.get("tmplId"),
             "profession": data.character_profession(row["charId"], row.get("tmplId"))}
            for row in formation]


def _check_profiles(profiles, formation):
    if (type(profiles) is not list or type(formation) is not list or len(profiles) != len(formation)
            or not 1 <= len(profiles) <= 12):
        raise ValueError("Invalid profession formation")
    seen = set()
    for profile, member in zip(profiles, formation, strict=True):
        if (type(profile) is not dict or set(profile) != {"operator_id", "character_id", "template_id", "profession"}
                or type(member) is not dict or type(profile["operator_id"]) is not int
                or type(member.get("charInstId")) is not int or profile["operator_id"] < 1
                or profile["operator_id"] in seen or profile["operator_id"] != member["charInstId"]
                or profile["character_id"] != member.get("charId") or profile["template_id"] != member.get("tmplId")
                or profile["profession"] not in PROFESSIONS):
            raise ValueError("Profession formation differs from battle")
        _value("owner", profile["character_id"])
        if profile["template_id"] is not None:
            _value("owner", profile["template_id"])
        seen.add(profile["operator_id"])


def _eligible(entry, profiles, formation, stage, started_at, *, borrowed=None):
    values = _values(entry["rule"])
    if (type(entry["operator_id"]) is not int or entry["operator_id"] < 1
            or entry["mission_id"] != entry["rule"]["id"] or entry["rule_hash"] != fingerprint(entry["rule"])
            or stage != values["stage"]):
        return False
    pairs = [(p, member) for p, member in zip(profiles, formation, strict=True)
             if p["operator_id"] == entry["operator_id"]]
    if len(pairs) != 1:
        return False
    profile, member = pairs[0]
    scope = profile["template_id"] if profile["template_id"] not in (None, profile["character_id"]) else None
    return (profile["character_id"] == entry["rule"]["character_id"] and scope == entry["rule"]["template_id"]
            and module_cumulative._qualifies(member, entry["rule"]["basis"], started_at)
            and (borrowed is None or borrowed["profession"] not in values["professions"])
            and not any(p["operator_id"] != entry["operator_id"] and p["profession"] in values["professions"]
                        for p in profiles))


def _build(data, battle):
    from terralocal.server.domain.ordinary_assists import profile as borrowed_profile

    borrowed = borrowed_profile(data, battle)
    value = {"policy": POLICY, "data_hash": data.manifest["hash"],
             "formation_hash": fingerprint(battle.squad_snapshot), "members": [], "entries": []}
    if borrowed is not None:
        value.update(policy=ASSIST_POLICY, assist=borrowed)
    candidates = [r for r in data.module_missions.missions.values()
                  if r.template == TEMPLATE and r.values["stage"] == battle.stage_id]
    if candidates and not battle.practice and battle.native_context.get("formation_mode") in {"PLAYER_SQUAD", "AUTO_BATTLE"}:
        battle_templates.validate(data, battle)
        profiles = _profiles(data, battle.squad_snapshot)
        _check_profiles(profiles, battle.squad_snapshot)
        value["members"] = profiles
        for mission in candidates:
            module = data.modules.modules[mission.module_id]
            if module.special or module.category != "ADVANCED":
                continue
            rule = _rule(data, mission)
            if rule["basis"] is None:
                continue
            _values(rule)
            for profile in profiles:
                entry = {"mission_id": mission.id, "rule_hash": fingerprint(rule), "rule": rule,
                         "operator_id": profile["operator_id"]}
                if _eligible(entry, profiles, battle.squad_snapshot, battle.stage_id, battle.started_at, borrowed=borrowed):
                    value["entries"].append(entry)
        value["entries"].sort(key=lambda row: row["mission_id"])
    return value


def freeze(ctx, battle):
    try:
        value = _build(ctx.data, battle)
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_SQUAD_STATE", "当前职业任务规则或编队无法验证，未创建战斗", 503) from None
    for profile in value["members"]:
        if ctx.operator(profile["operator_id"]).char_id != profile["character_id"]:
            raise DomainError("INVALID_MODULE_SQUAD_STATE", "职业任务编队不属于当前账号", 503)
        if profile["template_id"] not in (None, profile["character_id"]):
            owned = ctx.session.get(m.OperatorTemplate, (profile["operator_id"], profile["template_id"]))
            if owned is None or owned.gamedata_hash != ctx.data.manifest["hash"]:
                raise DomainError("INVALID_MODULE_SQUAD_STATE", "职业任务形态所有权无效", 503)
    return {"value": value, "hash": fingerprint(value)}


def _envelope(data, source):
    if data is None or "uniequip_table" not in data.manifest["tables"]:
        raise ValueError("Profession admissions require their data")
    saved = source.native_context[KEY]
    data_hash = source.native_context["gamedata_hash"]
    if (type(saved) is not dict or set(saved) != {"value", "hash"} or type(saved["value"]) is not dict
            or type(data_hash) is not str or SHA.fullmatch(data_hash) is None):
        raise ValueError("Invalid profession admission envelope")
    value = saved["value"]
    fields = {"policy", "data_hash", "formation_hash", "members", "entries"}
    if value.get("policy") == ASSIST_POLICY:
        fields.add("assist")
    if (set(value) != fields
            or value["policy"] not in {POLICY, ASSIST_POLICY} or value["data_hash"] != data_hash or saved["hash"] != fingerprint(value)
            or value["formation_hash"] != fingerprint(source.squad_snapshot)
            or type(value["entries"]) is not list or type(value["members"]) is not list):
        raise ValueError("Invalid profession admission binding")
    from terralocal.server.domain.ordinary_assists import profile as borrowed_profile

    borrowed = borrowed_profile(data, source)
    if ((borrowed is not None) != (value["policy"] == ASSIST_POLICY)
            or borrowed is not None and value["assist"] != borrowed):
        raise ValueError("Profession admission differs from its frozen support")
    if value["members"]:
        _check_profiles(value["members"], source.squad_snapshot)
        if source.practice or source.native_context["formation_mode"] not in {"PLAYER_SQUAD", "AUTO_BATTLE"}:
            raise ValueError("Profession admission requires an owned ordinary formation")
        if data_hash == data.manifest["hash"] and value["members"] != _profiles(data, source.squad_snapshot):
            raise ValueError("Frozen professions differ from their data version")
    seen = set()
    for entry in value["entries"]:
        if (type(entry) is not dict or set(entry) != {"mission_id", "rule_hash", "rule", "operator_id"}
                or entry["mission_id"] in seen or not value["members"]
                or not _eligible(entry, value["members"], source.squad_snapshot, source.stage_id, source.started_at, borrowed=borrowed)):
            raise ValueError("Invalid profession task entry")
        seen.add(entry["mission_id"])
        if data_hash == data.manifest["hash"]:
            mission = data.module_missions.missions.get(entry["mission_id"])
            if mission is None or mission.template != TEMPLATE or entry["rule"] != _rule(data, mission):
                raise ValueError("Profession rule differs from the admitted data version")
    if data_hash == data.manifest["hash"] and value != _build(data, source):
        raise ValueError("Profession admission is incomplete or differs from its source")
    return value


def _observation(entry, usage, stars):
    if (type(stars) is not int or stars not in {2, 3} or stars < _values(entry["rule"])["stars"]
            or usage is None or usage.characters is None):
        return 0
    return dict(((actor, kind), count) for actor, kind, count in usage.characters).get(
        (entry["rule"]["character_id"], "SPAWN"), 0)


def credit(ctx, battle, usage, stars):
    if KEY not in battle.native_context:
        return  # Starts before this policy are never retrospectively admitted.
    try:
        value = _envelope(ctx.data, battle)
        if value != freeze(ctx, battle)["value"]:
            raise ValueError("Profession admission changed")
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_SQUAD_STATE", "存档中的职业任务准入无效，未提交结算", 503) from None
    for entry in value["entries"]:
        count = _observation(entry, usage, stars)
        if count <= 0:
            continue
        mission = ctx.data.module_missions.missions[entry["mission_id"]]
        row = ctx.session.get(m.ModuleMissionProgress, (ctx.account_id, mission.id, entry["rule_hash"]))
        if row is not None:
            from terralocal.server.domain.module_missions import _validate_row

            _validate_row(row, mission)
            if row.operator_id != entry["operator_id"]:
                raise DomainError("INVALID_MODULE_SQUAD_STATE", "职业任务进度所属干员无效", 503)
            if row.progress == row.target:
                continue
            row.progress, row.battle_id, row.updated_at, row.data_hash = 1, battle.id, ctx.now, ctx.data.manifest["hash"]
        else:
            ctx.session.add(m.ModuleMissionProgress(account_id=ctx.account_id, mission_id=mission.id,
                rule_hash=entry["rule_hash"], module_id=mission.module_id, operator_id=entry["operator_id"],
                progress=1, target=1, battle_id=battle.id, updated_at=ctx.now, data_hash=ctx.data.manifest["hash"]))
        ctx.session.flush()
        ctx.session.add(m.ModuleMissionEvent(battle_id=battle.id, mission_id=mission.id, rule_hash=entry["rule_hash"],
            account_id=ctx.account_id, operator_id=entry["operator_id"], observed_count=count, credited_at=ctx.now))
        ctx.emit("ModuleMissionCompleted", mission_id=mission.id, battle_id=battle.id)


def has_entry(context, row):
    if type(context) is not dict or type(context.get(KEY)) is not dict:
        return False
    value = context[KEY].get("value")
    return type(value) is dict and type(value.get("entries")) is list and any(
        type(e) is dict and e.get("mission_id") == row["mission_id"] and e.get("rule_hash") == row["rule_hash"]
        for e in value["entries"])


def _source(row):
    return SimpleNamespace(id=row["id"], account_id=row["account_id"], stage_id=row["stage_id"],
        started_at=row["started_at"], practice=bool(row["practice"]),
        native_context=json.loads(row["native_context"]), squad_snapshot=json.loads(row["squad_snapshot"]))


def _owned(db, value, account_id):
    for profile in value["members"]:
        actor = db.execute("SELECT account_id,char_id FROM operators WHERE id=?", (profile["operator_id"],)).fetchone()
        if actor is None or actor["account_id"] != account_id or actor["char_id"] != profile["character_id"]:
            raise ValueError("Profession formation ownership differs")
        if profile["template_id"] not in (None, profile["character_id"]) and db.execute(
            "SELECT 1 FROM operator_templates WHERE operator_id=? AND template_id=? AND gamedata_hash=?",
            (profile["operator_id"], profile["template_id"], value["data_hash"])).fetchone() is None:
            raise ValueError("Profession formation is missing an owned form")


def validate_admissions(data, db):
    """Validate active and empty admissions too, before writable initialization."""
    for row in db.execute("SELECT * FROM battle_sessions WHERE instr(native_context,?)>0", (KEY,)):
        source = _source(row)
        if KEY in source.native_context:
            _owned(db, _envelope(data, source), row["account_id"])


def validate_saved_row(data, db, row, events, actor, current_mission):
    if len(events) != 1 or row["progress"] != 1 or row["target"] != 1:
        raise ValueError("Profession completion needs one source")
    event = events[0]
    raw = db.execute("SELECT * FROM battle_sessions WHERE id=?", (row["battle_id"],)).fetchone()
    if (raw is None or raw["account_id"] != row["account_id"] or raw["state"] != "FINISHED" or raw["practice"]
            or event["battle_id"] != row["battle_id"] or event["operator_id"] != row["operator_id"]
            or type(event["credited_at"]) is not int or event["credited_at"] != row["updated_at"]
            or raw["finished_at"] != event["credited_at"] or type(event["observed_count"]) is not int
            or not 1 <= event["observed_count"] <= MAX_TOTAL):
        raise ValueError("Invalid profession completion source")
    source = _source(raw)
    value = _envelope(data, source)
    _owned(db, value, row["account_id"])
    matches = [e for e in value["entries"] if e["mission_id"] == row["mission_id"] and e["rule_hash"] == row["rule_hash"]]
    if len(matches) != 1:
        raise ValueError("Profession completion admission is not unique")
    entry, context = matches[0], source.native_context
    if (entry["operator_id"] != row["operator_id"] or entry["rule"]["module"] != row["module_id"]
            or entry["rule"]["character_id"] != actor["char_id"] or value["data_hash"] != row["data_hash"]
            or current_mission is not None and entry["rule"] != _rule(data, current_mission)):
        raise ValueError("Profession completion identity differs")
    usage = restore_usage(context["usage_stats"])
    if (context["usage_hash"] != fingerprint(usage.canonical())
            or _observation(entry, usage, json.loads(raw["settlement"])["stars"]) != event["observed_count"]):
        raise ValueError("Profession completion deployment differs")
