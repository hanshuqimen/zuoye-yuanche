"""Owned per-battle event thresholds, accumulated as qualifying clear counts.

Successful ordinary clears and the initial display growth/time admission are
explicit local policies, shared with the existing skill cumulative service.
This does not assert official failure/practice/other-mode qualification.
"""

import json

from terralocal.server.domain import battle_templates, module_cumulative
from terralocal.server.domain import module_squad_missions as squad
from terralocal.server.domain.battle_events import CODEC, BattleEvents, literal, restore_events
from terralocal.server.domain.battle_usage import MAX_TOTAL, restore_usage
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.module_missions import _FIELDS, _value
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "module-event-battle-threshold-owned-initial-clear-admission-v1"
KEY = "module_event_battle_admission"
FACTS, FACTS_HASH = "module_event_battle_stats", "module_event_battle_hash"
TEMPLATE = "EquipmentEventBattleMore"
FALL_EVENT = "SIMPLE,*,fall_down"


def _kind(event, owner):
    if event == FALL_EVENT:
        return "fall"
    if event == "SIMPLE," + owner + ",retrigger_skill":
        return "retrigger"
    if event.startswith("DEATHDETAIL," + owner + ","):
        return "death"
    return None


def supported(mission):
    return mission.template == TEMPLATE and _kind(mission.values["event"], mission.owner_id) is not None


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
            or not 1 <= rule["target"] <= 2**31 - 1 or type(rule["parameters"]) is not list
            or len(rule["parameters"]) != len(_FIELDS[TEMPLATE])):
        raise ValueError("Invalid threshold event battle rule")
    for key in ("id", "module", "owner", "character_id"):
        _value("owner", rule[key])
    if rule["template_id"] is not None:
        _value("owner", rule["template_id"])
        if rule["template_id"] == rule["character_id"]:
            raise ValueError("Root scope must be explicit")
    values = {key: _value(key, value) for key, value in zip(_FIELDS[TEMPLATE], rule["parameters"], strict=True)}
    event = literal(values["event"])
    if (values["owner"] != rule["owner"] or values["target"] != rule["target"]
            or rule["owner"] != (rule["template_id"] or rule["character_id"])):
        raise ValueError("Threshold event battle owner or target differs")
    kind = _kind(event, rule["owner"])
    if kind is None or kind == "retrigger" and rule["template_id"] is not None:
        raise ValueError("Unverified event threshold producer or source scope")
    basis = rule["basis"]
    if (type(basis) is not dict or set(basis) != {"id", "phase", "level", "initial_get_time", "module_get_time"}
            or type(basis["id"]) is not str or not 1 <= len(basis["id"]) <= 160 or basis["id"].strip() != basis["id"]
            or type(basis["phase"]) is not int or basis["phase"] not in range(3)
            or type(basis["level"]) is not int or not 0 <= basis["level"] <= 100
            or any(type(basis[k]) is not int or not -(2**63) <= basis[k] < 2**63
                   for k in ("initial_get_time", "module_get_time"))):
        raise ValueError("Invalid threshold event battle admission basis")
    return {**values, "requires_deploy": kind != "fall"}


def _eligible(entry, profiles, formation, started_at):
    _values(entry["rule"])
    if (type(entry["operator_id"]) is not int or entry["operator_id"] < 1
            or entry["mission_id"] != entry["rule"]["id"] or entry["rule_hash"] != fingerprint(entry["rule"])):
        return False
    pairs = [(p, member) for p, member in zip(profiles, formation, strict=True)
             if p["operator_id"] == entry["operator_id"]]
    if len(pairs) != 1:
        return False
    profile, member = pairs[0]
    scope = profile["template_id"] if profile["template_id"] not in (None, profile["character_id"]) else None
    return (profile["character_id"] == entry["rule"]["character_id"] and scope == entry["rule"]["template_id"]
            and module_cumulative._qualifies(member, entry["rule"]["basis"], started_at))


def _build(data, source):
    value = {"policy": POLICY, "data_hash": data.manifest["hash"],
             "formation_hash": fingerprint(source.squad_snapshot), "members": [], "entries": []}
    candidates = [r for r in data.module_missions.missions.values() if supported(r)]
    if candidates and not source.practice and source.native_context.get("formation_mode") in {"PLAYER_SQUAD", "AUTO_BATTLE"}:
        battle_templates.validate(data, source)
        profiles = squad._profiles(data, source.squad_snapshot)
        squad._check_profiles(profiles, source.squad_snapshot)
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
                if profile["character_id"] != rule["character_id"]:
                    continue
                entry = {"mission_id": mission.id, "rule_hash": fingerprint(rule), "rule": rule,
                         "operator_id": profile["operator_id"]}
                if _eligible(entry, profiles, source.squad_snapshot, source.started_at):
                    value["entries"].append(entry)
        value["entries"].sort(key=lambda entry: entry["mission_id"])
    return value


def freeze(ctx, source):
    try:
        value = _build(ctx.data, source)
        for profile in value["members"]:
            if ctx.operator(profile["operator_id"]).char_id != profile["character_id"]:
                raise ValueError("Foreign formation")
            if profile["template_id"] not in (None, profile["character_id"]):
                owned = ctx.session.get(m.OperatorTemplate, (profile["operator_id"], profile["template_id"]))
                if owned is None or owned.gamedata_hash != value["data_hash"]:
                    raise ValueError("Unowned form")
        return {"value": value, "hash": fingerprint(value)}
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_EVENT_BATTLE_STATE", "事件达标战斗任务的规则或编队无法验证，未创建战斗", 503) from None


def _envelope(data, source):
    if data is None or "uniequip_table" not in data.manifest["tables"]:
        raise ValueError("Threshold event battles require their data")
    saved, data_hash = source.native_context[KEY], source.native_context["gamedata_hash"]
    if (type(saved) is not dict or set(saved) != {"value", "hash"} or type(saved["value"]) is not dict
            or type(data_hash) is not str or squad.SHA.fullmatch(data_hash) is None):
        raise ValueError("Invalid threshold event battle envelope")
    value = saved["value"]
    if (set(value) != {"policy", "data_hash", "formation_hash", "members", "entries"}
            or value["policy"] != POLICY or value["data_hash"] != data_hash or saved["hash"] != fingerprint(value)
            or value["formation_hash"] != fingerprint(source.squad_snapshot)
            or type(value["entries"]) is not list or type(value["members"]) is not list):
        raise ValueError("Invalid threshold event battle binding")
    if value["members"]:
        squad._check_profiles(value["members"], source.squad_snapshot)
        if source.practice or source.native_context["formation_mode"] not in {"PLAYER_SQUAD", "AUTO_BATTLE"}:
            raise ValueError("Threshold event battle requires an owned ordinary formation")
        if data_hash == data.manifest["hash"] and value["members"] != squad._profiles(data, source.squad_snapshot):
            raise ValueError("Formation differs from admitted data")
    seen = set()
    for entry in value["entries"]:
        if (type(entry) is not dict or set(entry) != {"mission_id", "rule_hash", "rule", "operator_id"}
                or entry["mission_id"] in seen or not value["members"]
                or not _eligible(entry, value["members"], source.squad_snapshot, source.started_at)):
            raise ValueError("Invalid threshold event battle entry")
        seen.add(entry["mission_id"])
        if data_hash == data.manifest["hash"]:
            mission = data.module_missions.missions.get(entry["mission_id"])
            if mission is None or not supported(mission) or entry["rule"] != _rule(data, mission):
                raise ValueError("Threshold event battle differs from data")
    if data_hash == data.manifest["hash"] and value != _build(data, source):
        raise ValueError("Incomplete threshold event battle admission")
    return value


def _keys(value):
    return tuple(sorted({_values(entry["rule"])["event"] for entry in value["entries"]}))


def counter_keys(ctx, source):
    if KEY not in source.native_context:
        return ()
    saved = source.native_context[KEY]
    value = saved.get("value") if type(saved) is dict else None
    if type(value) is dict and value.get("entries") == []:
        return ()  # Full validation remains in credit, retry and startup preflight.
    try:
        return _keys(_envelope(ctx.data, source))
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_EVENT_BATTLE_STATE", "事件达标战斗任务的准入无效，未提交结算", 503) from None


def _saved_counters(context, keys):
    if FACTS not in context and FACTS_HASH not in context:
        return None
    result = restore_events(context.get(FACTS))
    if result.keys != keys or result.codec != CODEC or context.get(FACTS_HASH) != fingerprint(result.canonical()):
        raise ValueError("Threshold event battle receipt differs from admission")
    return result


def prepare_counters(ctx, source, counters):
    keys = counter_keys(ctx, source)
    try:
        if counters is None:
            return BattleEvents(keys, None) if keys else None
        if type(counters) is not BattleEvents or counters.keys != keys or counters.codec != CODEC:
            raise ValueError("Unbound threshold event battle counters")
        return restore_events(counters.canonical())
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_BATTLE_EVENT_STATS", "事件达标战斗计数与准入不符，未提交结算") from None


def check_retry(ctx, source, counters):
    try:
        keys = _keys(_envelope(ctx.data, source)) if KEY in source.native_context else ()
        saved = _saved_counters(source.native_context, keys)
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_BATTLE_SETTLEMENT", "存档中的事件达标战斗计数无效", 503) from None
    if saved is not None and (counters is None or saved.canonical() != counters.canonical()):
        raise DomainError("SETTLEMENT_CONFLICT", "重复结算的事件达标战斗计数不一致", 409)


def _observation(entry, usage, counters, stars):
    if type(stars) is not int or stars not in {2, 3} or counters is None or counters.values is None:
        return 0
    values = _values(entry["rule"])
    if values["requires_deploy"] and (usage is None or usage.characters is None
            or not any(actor == entry["rule"]["character_id"] and kind == "SPAWN" and count > 0
                       for actor, kind, count in usage.characters)):
        return 0
    count = dict(counters.values).get(values["event"], 0)
    return count if count >= values["threshold"] else 0


def credit(ctx, source, usage, counters, stars):
    if KEY not in source.native_context:
        return
    try:
        value = _envelope(ctx.data, source)
        if value != freeze(ctx, source)["value"]:
            raise ValueError("Threshold event battle admission changed")
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_EVENT_BATTLE_STATE", "事件达标战斗任务的准入无效，未提交结算", 503) from None
    for entry in value["entries"]:
        count = _observation(entry, usage, counters, stars)
        if not count:
            continue
        mission = ctx.data.module_missions.missions[entry["mission_id"]]
        row = ctx.session.get(m.ModuleMissionProgress, (ctx.account_id, mission.id, entry["rule_hash"]))
        old = ctx.session.get(m.ModuleMissionEvent, (source.id, mission.id, entry["rule_hash"]))
        if old is not None:
            if (row is None or old.account_id != ctx.account_id or old.operator_id != entry["operator_id"]
                    or old.observed_count != count):
                raise DomainError("INVALID_MODULE_EVENT_BATTLE_STATE", "事件达标战斗已有来源不一致", 503)
            continue
        if row is not None:
            from terralocal.server.domain.module_missions import _validate_row

            _validate_row(row, mission)
            if row.operator_id != entry["operator_id"]:
                raise DomainError("INVALID_MODULE_EVENT_BATTLE_STATE", "事件达标战斗任务所属干员无效", 503)
            if row.progress == row.target:
                continue
        else:
            row = m.ModuleMissionProgress(account_id=ctx.account_id, mission_id=mission.id,
                rule_hash=entry["rule_hash"], module_id=mission.module_id, operator_id=entry["operator_id"],
                progress=0, target=mission.target, battle_id=source.id, updated_at=ctx.now, data_hash=value["data_hash"])
            ctx.session.add(row)
        before = row.progress
        row.progress = min(row.target, row.progress + 1)
        row.battle_id, row.updated_at, row.data_hash = source.id, ctx.now, value["data_hash"]
        ctx.session.flush()
        ctx.session.add(m.ModuleMissionEvent(battle_id=source.id, mission_id=mission.id, rule_hash=entry["rule_hash"],
            account_id=ctx.account_id, operator_id=entry["operator_id"], observed_count=count, credited_at=ctx.now))
        ctx.emit("ModuleMissionProgressed", row.progress - before, mission_id=mission.id, battle_id=source.id)
        if row.progress == row.target:
            ctx.emit("ModuleMissionCompleted", mission_id=mission.id, battle_id=source.id)


def has_entry(context, row):
    saved = context.get(KEY) if type(context) is dict else None
    value = saved.get("value") if type(saved) is dict else None
    return type(value) is dict and type(value.get("entries")) is list and any(
        type(e) is dict and e.get("mission_id") == row["mission_id"] and e.get("rule_hash") == row["rule_hash"]
        for e in value["entries"])


def validate_admissions(data, db):
    for raw in db.execute("SELECT * FROM battle_sessions WHERE instr(native_context,?)>0 OR instr(native_context,?)>0 "
                          "OR instr(native_context,?)>0", (KEY, FACTS, FACTS_HASH)):
        source = squad._source(raw)
        if KEY not in source.native_context:
            raise ValueError("Threshold event battle receipt without admission")
        value = _envelope(data, source)
        squad._owned(db, value, raw["account_id"])
        counters = _saved_counters(source.native_context, _keys(value))
        if counters is not None and raw["state"] not in {"FINISHED", "ABORTED"}:
            raise ValueError("Active battle contains settled threshold event battles")


def validate_saved_row(data, db, row, events, actor, current_mission):
    if not events:
        raise ValueError("Threshold event battle progress requires sources")
    total, latest_gain = 0, None
    for event in events:
        raw = db.execute("SELECT * FROM battle_sessions WHERE id=?", (event["battle_id"],)).fetchone()
        if (raw is None or raw["account_id"] != row["account_id"] or raw["state"] != "FINISHED" or raw["practice"]
                or event["operator_id"] != row["operator_id"] or type(event["credited_at"]) is not int
                or event["credited_at"] < 0 or raw["finished_at"] != event["credited_at"]
                or type(event["observed_count"]) is not int or not 1 <= event["observed_count"] <= MAX_TOTAL):
            raise ValueError("Invalid threshold event battle source")
        source = squad._source(raw)
        value = _envelope(data, source)
        squad._owned(db, value, row["account_id"])
        entries = [e for e in value["entries"] if e["mission_id"] == row["mission_id"] and e["rule_hash"] == row["rule_hash"]]
        if len(entries) != 1:
            raise ValueError("Threshold event battle source is not unique")
        entry = entries[0]
        if (entry["operator_id"] != row["operator_id"] or entry["rule"]["module"] != row["module_id"]
                or entry["rule"]["character_id"] != actor["char_id"] or entry["rule"]["target"] != row["target"]
                or current_mission is not None and entry["rule"] != _rule(data, current_mission)):
            raise ValueError("Threshold event battle source identity differs")
        counters = _saved_counters(source.native_context, _keys(value))
        usage = None
        if "usage_stats" in source.native_context or "usage_hash" in source.native_context:
            usage = restore_usage(source.native_context.get("usage_stats"))
            if source.native_context.get("usage_hash") != fingerprint(usage.canonical()):
                raise ValueError("Threshold event deployment receipt differs")
        count = _observation(entry, usage, counters, json.loads(raw["settlement"])["stars"])
        if not count or count != event["observed_count"]:
            raise ValueError("Threshold event battle observation differs")
        total += 1
        if raw["id"] == row["battle_id"]:
            if row["updated_at"] != event["credited_at"] or row["data_hash"] != value["data_hash"]:
                raise ValueError("Threshold event battle last source differs")
            latest_gain = 1
    if (latest_gain is None or row["progress"] != min(row["target"], total)
            or total - latest_gain >= row["target"]):
        raise ValueError("Threshold event battle progress differs from source totals")
