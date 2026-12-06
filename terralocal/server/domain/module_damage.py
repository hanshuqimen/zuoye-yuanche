"""Owned ordinary damage tasks with exact fractional contribution receipts.

Clear/E2/time admission and floor(sum) display are explicit local policies.
Existing integer event rows mark contributions with 1. Exact quantities and
parent links live in independently hashed receipts, never in that count.
Declared owner/token logs use their own signed fact codec and rule policy.
Assist, predefined and other-mode attribution remain separate work.
"""

import json
import re
from decimal import Decimal
from fractions import Fraction

from terralocal.server.domain import battle_templates, module_cumulative
from terralocal.server.domain import module_squad_missions as squad
from terralocal.server.domain.battle_damage import BattleDamage, restore_damage
from terralocal.server.domain.battle_output_damage import BattleOutputDamage, restore_output_damage
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.module_missions import _FIELDS, _value
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "module-damage-owned-initial-clear-exact-fraction-v1"
KEY = "module_damage_admission"
FACTS, FACTS_HASH = "module_damage_stats", "module_damage_hash"
LEDGER, LEDGER_HASH = "module_damage_ledger", "module_damage_ledger_hash"
TEMPLATES = frozenset({"EquipmentDamageTotal", "EquipmentDamageStage", "EquipmentBattleCharDamage",
                       "EquipmentDamageTypeTotal", "EquipmentDamageTypeStage"})
TOKEN_TEMPLATE = "EquipmentDamageTotalWithToken"
TOKEN_POLICY = "module-damage-declared-output-log-sources-v1"
OUTPUT_FACTS, OUTPUT_HASH = "module_output_damage_stats", "module_output_damage_hash"
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]*[1-9])?")
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def supported(mission):
    return mission.template in TEMPLATES


def token_supported(data, mission):
    return (mission.template == TOKEN_TEMPLATE and "extra_battlelog_table" in data.manifest["tables"]
            and data.modules.modules[mission.module_id].template_id is None)


def _rule(data, mission):
    module = data.modules.modules[mission.module_id]
    token = mission.template == TOKEN_TEMPLATE
    extra = ({"log_table_hash": data.manifest["tables"]["extra_battlelog_table"],
              "log_keys": list(data.output_damage_logs.keys_for(mission.values["actors"]))} if token else {})
    return {"policy": TOKEN_POLICY if token else POLICY, "id": mission.id, "module": mission.module_id, "template": mission.template,
            "parameters": list(mission.parameters), "owner": mission.owner_id, "target": mission.target,
            "character_id": module.char_id, "template_id": module.template_id,
            "basis": module_cumulative._basis(data, mission), **extra}


def rule_hash(data, mission):
    return fingerprint(_rule(data, mission))


def _values(rule):
    token = type(rule) is dict and rule.get("template") == TOKEN_TEMPLATE
    fields = {"policy", "id", "module", "template", "parameters", "owner", "target", "character_id", "template_id", "basis"}
    if (type(rule) is not dict or set(rule) != fields | ({"log_table_hash", "log_keys"} if token else set())
            or rule["policy"] != (TOKEN_POLICY if token else POLICY) or rule["template"] not in TEMPLATES | {TOKEN_TEMPLATE}
            or type(rule["target"]) is not int or not 1 <= rule["target"] <= 2**31 - 1
            or type(rule["parameters"]) is not list or len(rule["parameters"]) != len(_FIELDS[rule["template"]])):
        raise ValueError("Invalid damage rule")
    for key in ("id", "module", "owner", "character_id"):
        _value("owner", rule[key])
    if rule["template_id"] is not None:
        _value("owner", rule["template_id"])
        if rule["template_id"] == rule["character_id"]:
            raise ValueError("Root damage scope must be explicit")
    values = {k: _value(k, v) for k, v in zip(_FIELDS[rule["template"]], rule["parameters"], strict=True)}
    if (values["owner"] != rule["owner"] or values.get("target", 1) != rule["target"]
            or rule["owner"] != (rule["template_id"] or rule["character_id"])
            or values.get("damage_kind", 0) not in range(6)):
        raise ValueError("Damage rule owner, target or kind differs")
    if token:
        actors = values["actors"]
        if (rule["template_id"] is not None or len(actors) != 2 or actors[0] != rule["owner"]
                or not actors[1].startswith("token_") or type(rule["log_table_hash"]) is not str
                or squad.SHA.fullmatch(rule["log_table_hash"]) is None
                or rule["log_keys"] != ["OUTPUT_DAMAGE_TOTAL," + actor for actor in actors]):
            raise ValueError("Unbound token damage sources")
    basis = rule["basis"]
    if (type(basis) is not dict or set(basis) != {"id", "phase", "level", "initial_get_time", "module_get_time"}
            or type(basis["id"]) is not str or not 1 <= len(basis["id"]) <= 160 or basis["id"].strip() != basis["id"]
            or type(basis["phase"]) is not int or basis["phase"] not in range(3)
            or type(basis["level"]) is not int or not 0 <= basis["level"] <= 100
            or any(type(basis[k]) is not int or not -(2**63) <= basis[k] < 2**63
                   for k in ("initial_get_time", "module_get_time"))):
        raise ValueError("Invalid damage admission basis")
    return values


def _eligible(entry, profiles, formation, started_at):
    _values(entry["rule"])
    if (type(entry["operator_id"]) is not int or not 1 <= entry["operator_id"] <= 2**31 - 1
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
    candidates = [r for r in data.module_missions.missions.values() if (supported(r) or token_supported(data, r))
                  and r.values.get("stage", source.stage_id) == source.stage_id]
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
                # _eligible always rejects a different owner. The formation
                # and every rule were still fully validated above.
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
                raise ValueError("Foreign damage formation")
            if profile["template_id"] not in (None, profile["character_id"]):
                owned = ctx.session.get(m.OperatorTemplate, (profile["operator_id"], profile["template_id"]))
                if owned is None or owned.gamedata_hash != value["data_hash"]:
                    raise ValueError("Unowned damage form")
        return {"value": value, "hash": fingerprint(value)}
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_DAMAGE_STATE", "伤害任务的规则或编队无法验证，未创建战斗", 503) from None


def _envelope(data, source):
    if data is None or "uniequip_table" not in data.manifest["tables"]:
        raise ValueError("Damage tasks require their data")
    saved, data_hash = source.native_context[KEY], source.native_context["gamedata_hash"]
    if (type(saved) is not dict or set(saved) != {"value", "hash"} or type(saved["value"]) is not dict
            or type(data_hash) is not str or squad.SHA.fullmatch(data_hash) is None):
        raise ValueError("Invalid damage envelope")
    value = saved["value"]
    if (set(value) != {"policy", "data_hash", "formation_hash", "members", "entries"}
            or value["policy"] != POLICY or value["data_hash"] != data_hash or saved["hash"] != fingerprint(value)
            or value["formation_hash"] != fingerprint(source.squad_snapshot)
            or type(value["entries"]) is not list or type(value["members"]) is not list):
        raise ValueError("Invalid damage binding")
    if value["members"]:
        squad._check_profiles(value["members"], source.squad_snapshot)
        if source.practice or source.native_context["formation_mode"] not in {"PLAYER_SQUAD", "AUTO_BATTLE"}:
            raise ValueError("Damage requires an owned ordinary formation")
        if data_hash == data.manifest["hash"] and value["members"] != squad._profiles(data, source.squad_snapshot):
            raise ValueError("Damage formation differs from admitted data")
    seen = set()
    for entry in value["entries"]:
        if (type(entry) is not dict or set(entry) != {"mission_id", "rule_hash", "rule", "operator_id"}
                or entry["mission_id"] in seen or not value["members"]
                or not _eligible(entry, value["members"], source.squad_snapshot, source.started_at)
                or _values(entry["rule"]).get("stage", source.stage_id) != source.stage_id):
            raise ValueError("Invalid damage entry")
        seen.add(entry["mission_id"])
        if data_hash == data.manifest["hash"]:
            mission = data.module_missions.missions.get(entry["mission_id"])
            if (mission is None or not (supported(mission) or token_supported(data, mission))
                    or entry["rule"] != _rule(data, mission)):
                raise ValueError("Damage rule differs from data")
    if data_hash == data.manifest["hash"] and value != _build(data, source):
        raise ValueError("Incomplete damage admission")
    return value


def _operators(value):
    return tuple(sorted({entry["operator_id"] for entry in value["entries"] if entry["rule"]["template"] != TOKEN_TEMPLATE}))


def _output_keys(value):
    return tuple(sorted({key for entry in value["entries"] if entry["rule"]["template"] == TOKEN_TEMPLATE
                         for key in entry["rule"]["log_keys"]}))


def counter_selections(ctx, source):
    """Validate once for the two independent pools; keep no cross-call cache."""
    if KEY not in source.native_context:
        return (), ()
    try:
        value = _envelope(ctx.data, source)
        return _operators(value), _output_keys(value)
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_DAMAGE_STATE", "伤害任务准入无效，未提交结算", 503) from None


def counter_output_keys(ctx, source):
    if KEY not in source.native_context:
        return ()
    try:
        return _output_keys(_envelope(ctx.data, source))
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_DAMAGE_STATE", "召唤物伤害日志准入无效，未提交结算", 503) from None


def _saved_output(context, keys):
    if OUTPUT_FACTS not in context and OUTPUT_HASH not in context:
        return None
    result = restore_output_damage(context.get(OUTPUT_FACTS))
    if result.keys != keys or context.get(OUTPUT_HASH) != fingerprint(result.canonical()):
        raise ValueError("Output damage receipt differs from admission")
    return result


def _prepare_output(output, keys):
    try:
        if output is None:
            return BattleOutputDamage(keys, None) if keys else None
        if type(output) is not BattleOutputDamage or output.keys != keys:
            raise ValueError("Unbound output damage logs")
        return restore_output_damage(output.canonical())
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_OUTPUT_DAMAGE_STATS", "伤害日志与准入不符，未提交结算") from None


def prepare_output(ctx, source, output):
    return _prepare_output(output, counter_output_keys(ctx, source))


def counter_operators(ctx, source):
    if KEY not in source.native_context:
        return ()
    try:
        return _operators(_envelope(ctx.data, source))
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_DAMAGE_STATE", "伤害任务准入无效，未提交结算", 503) from None


def _saved_damage(context, operators):
    if FACTS not in context and FACTS_HASH not in context:
        return None
    result = restore_damage(context.get(FACTS))
    if result.operators != operators or context.get(FACTS_HASH) != fingerprint(result.canonical()):
        raise ValueError("Damage receipt differs from admission")
    return result


def _prepare_damage(damage, operators):
    try:
        if damage is None:
            return BattleDamage(operators, None) if operators else None
        if type(damage) is not BattleDamage or damage.operators != operators:
            raise ValueError("Unbound damage facts")
        return restore_damage(damage.canonical())
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_BATTLE_DAMAGE_STATS", "伤害事实与准入不符，未提交结算") from None


def prepare_damage(ctx, source, damage):
    return _prepare_damage(damage, counter_operators(ctx, source))


def prepare_facts(ctx, source, damage, output):
    operators, keys = counter_selections(ctx, source)
    return _prepare_damage(damage, operators), _prepare_output(output, keys)


def check_retry(ctx, source, damage, output=None):
    try:
        value = _envelope(ctx.data, source) if KEY in source.native_context else None
        operators = _operators(value) if value is not None else ()
        saved = _saved_damage(source.native_context, operators)
        output_keys = _output_keys(value) if value is not None else ()
        saved_output = _saved_output(source.native_context, output_keys)
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_BATTLE_SETTLEMENT", "存档中的伤害事实无效", 503) from None
    if saved is not None and (damage is None or saved.canonical() != damage.canonical()):
        raise DomainError("SETTLEMENT_CONFLICT", "重复结算的伤害事实不一致", 409)
    if saved_output is not None and (output is None or saved_output.canonical() != output.canonical()):
        raise DomainError("SETTLEMENT_CONFLICT", "重复结算的额外伤害日志不一致", 409)


def _observation(entry, damage, stars, output=None):
    if type(stars) is not int or stars not in {2, 3}:
        return Fraction(0)
    values = _values(entry["rule"])
    if entry["rule"]["template"] == TOKEN_TEMPLATE:
        if output is None or output.values is None:
            return Fraction(0)
        quantities = dict(output.values)
        return Fraction(max(0, -sum(quantities.get(key, 0) for key in entry["rule"]["log_keys"])))
    if damage is None or damage.values is None:
        return Fraction(0)
    if stars < values.get("stars", 2):
        return Fraction(0)
    rows = [row for row in damage.values if row.operator_id == entry["operator_id"]]
    if not rows:
        return Fraction(0)
    row = rows[0]
    by_type = entry["rule"]["template"].startswith("EquipmentDamageType")
    vector = row.damage_types if by_type else row.totals
    if vector is None:
        return Fraction(0)
    amount = Fraction(Decimal(vector[values.get("damage_kind", 0)]))
    quantity = max(Fraction(0), amount if by_type else -amount)
    return Fraction(int(quantity >= values["threshold"])) if "threshold" in values else quantity


def _text(value):
    """Exact decimal rendering without Decimal's process-wide rounding context."""
    denominator, twos, fives = value.denominator, 0, 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1 or value < 0:
        raise ValueError("Nondecimal contribution")
    scale = max(twos, fives)
    digits = str(value.numerator * (10**scale // value.denominator)).zfill(scale + 1)
    return (digits[:-scale] + "." + digits[-scale:]).rstrip("0").rstrip(".") if scale else digits


def _quantity(value):
    if type(value) is not str or len(value) > 128 or _DECIMAL.fullmatch(value) is None:
        raise ValueError("Noncanonical damage contribution")
    result = Fraction(Decimal(value))
    if result > 2 * 10**12 or _text(result) != value:
        raise ValueError("Excessive damage contribution")
    return result


def _ledger(context):
    if LEDGER not in context and LEDGER_HASH not in context:
        return None
    value = context.get(LEDGER)
    if (type(value) is not dict or set(value) != {"policy", "entries"} or value["policy"] != POLICY
            or type(value["entries"]) is not list or len(value["entries"]) > 4096
            or context.get(LEDGER_HASH) != fingerprint(value)):
        raise ValueError("Invalid damage contribution ledger")
    seen = []
    for item in value["entries"]:
        if (type(item) is not dict or set(item) != {"mission_id", "rule_hash", "operator_id", "quantity",
                "before_total", "after_total", "parent_battle_id"}
                or type(item["mission_id"]) is not str or type(item["rule_hash"]) is not str
                or squad.SHA.fullmatch(item["rule_hash"]) is None
                or type(item["operator_id"]) is not int or not 1 <= item["operator_id"] <= 2**31 - 1
                or item["parent_battle_id"] is not None and (type(item["parent_battle_id"]) is not str
                    or _UUID.fullmatch(item["parent_battle_id"]) is None)):
            raise ValueError("Invalid damage contribution")
        before, quantity, after = (_quantity(item[k]) for k in ("before_total", "quantity", "after_total"))
        if not quantity or before + quantity != after or (before == 0) != (item["parent_battle_id"] is None):
            raise ValueError("Damage contribution arithmetic differs")
        seen.append(item["mission_id"])
    if seen != sorted(set(seen)):
        raise ValueError("Duplicate or unsorted damage contributions")
    return value["entries"]


def _check_item(entry, damage, stars, item, output=None):
    quantity = _observation(entry, damage, stars, output)
    if (item["mission_id"] != entry["mission_id"] or item["rule_hash"] != entry["rule_hash"]
            or item["operator_id"] != entry["operator_id"] or _quantity(item["quantity"]) != quantity
            or not quantity or _quantity(item["before_total"]) >= entry["rule"]["target"]):
        raise ValueError("Damage contribution differs from observation")


def _previous(ctx, row, entry):
    source = ctx.session.get(m.BattleSession, row.battle_id)
    if (source is None or source.account_id != ctx.account_id or source.state != "FINISHED" or source.practice
            or source.finished_at != row.updated_at):
        raise ValueError("Previous damage source differs")
    value = _envelope(ctx.data, source)
    entries = [e for e in value["entries"] if e["mission_id"] == entry["mission_id"] and e["rule_hash"] == entry["rule_hash"]]
    items = [item for item in _ledger(source.native_context) or [] if item["mission_id"] == row.mission_id]
    if len(entries) != 1 or len(items) != 1 or entries[0] != entry or row.data_hash != value["data_hash"]:
        raise ValueError("Previous damage contribution missing")
    item = items[0]
    _check_item(entry, _saved_damage(source.native_context, _operators(value)), source.settlement["stars"], item,
                _saved_output(source.native_context, _output_keys(value)))
    event = ctx.session.get(m.ModuleMissionEvent, (source.id, row.mission_id, row.rule_hash))
    if (event is None or event.observed_count != 1 or event.account_id != row.account_id
            or event.operator_id != row.operator_id or event.credited_at != row.updated_at
            or row.progress != min(row.target, int(_quantity(item["after_total"])))):
        raise ValueError("Previous damage marker differs")
    return _quantity(item["after_total"])


def credit(ctx, source, damage, stars, output=None):
    if KEY not in source.native_context:
        return
    try:
        value = _envelope(ctx.data, source)
        if value != freeze(ctx, source)["value"] or _ledger(source.native_context) is not None:
            raise ValueError("Damage admission changed or already credited")
        records = []
        for entry in value["entries"]:
            quantity = _observation(entry, damage, stars, output)
            if not quantity:
                continue
            mission = ctx.data.module_missions.missions[entry["mission_id"]]
            row = ctx.session.get(m.ModuleMissionProgress, (ctx.account_id, mission.id, entry["rule_hash"]))
            if row is not None:
                from terralocal.server.domain.module_missions import _validate_row

                _validate_row(row, mission)
                if row.operator_id != entry["operator_id"]:
                    raise ValueError("Damage task owner changed")
                total = _previous(ctx, row, entry)
                if total >= row.target:
                    continue
                parent = row.battle_id
            else:
                total, parent = Fraction(0), None
                row = m.ModuleMissionProgress(account_id=ctx.account_id, mission_id=mission.id,
                    rule_hash=entry["rule_hash"], module_id=mission.module_id, operator_id=entry["operator_id"],
                    progress=0, target=mission.target, battle_id=source.id, updated_at=ctx.now, data_hash=value["data_hash"])
                ctx.session.add(row)
            records.append({"mission_id": mission.id, "rule_hash": entry["rule_hash"], "operator_id": entry["operator_id"],
                "quantity": _text(quantity), "before_total": _text(total), "after_total": _text(total + quantity),
                "parent_battle_id": parent})
            before = row.progress
            row.progress = min(row.target, int(total + quantity))
            row.battle_id, row.updated_at, row.data_hash = source.id, ctx.now, value["data_hash"]
            ctx.session.flush()
            ctx.session.add(m.ModuleMissionEvent(battle_id=source.id, mission_id=mission.id, rule_hash=entry["rule_hash"],
                account_id=ctx.account_id, operator_id=entry["operator_id"], observed_count=1, credited_at=ctx.now))
            if row.progress != before:
                ctx.emit("ModuleMissionProgressed", row.progress - before, mission_id=mission.id, battle_id=source.id)
            if row.progress == row.target:
                ctx.emit("ModuleMissionCompleted", mission_id=mission.id, battle_id=source.id)
        ledger = {"policy": POLICY, "entries": records}
        source.native_context = {**source.native_context, LEDGER: ledger, LEDGER_HASH: fingerprint(ledger)}
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MODULE_DAMAGE_STATE", "伤害任务来源无法验证，未提交结算", 503) from None


def has_entry(context, row):
    saved = context.get(KEY) if type(context) is dict else None
    value = saved.get("value") if type(saved) is dict else None
    return type(value) is dict and type(value.get("entries")) is list and any(
        type(e) is dict and e.get("mission_id") == row["mission_id"] and e.get("rule_hash") == row["rule_hash"]
        for e in value["entries"])


def validate_admissions(data, db):
    names = (KEY, FACTS, FACTS_HASH, OUTPUT_FACTS, OUTPUT_HASH, LEDGER, LEDGER_HASH)
    for raw in db.execute("SELECT * FROM battle_sessions WHERE " + " OR ".join("instr(native_context,?)>0" for _ in names), names):
        source = squad._source(raw)
        if KEY not in source.native_context:
            raise ValueError("Damage receipt without admission")
        value = _envelope(data, source)
        squad._owned(db, value, raw["account_id"])
        damage = _saved_damage(source.native_context, _operators(value))
        output = _saved_output(source.native_context, _output_keys(value))
        ledger = _ledger(source.native_context)
        if ((damage is not None or output is not None) and ledger is None
                or (damage is not None or output is not None or ledger is not None) and raw["state"] not in {"FINISHED", "ABORTED"}):
            raise ValueError("Unsettled damage receipt")
        for item in ledger or []:
            entries = [e for e in value["entries"] if e["mission_id"] == item["mission_id"] and e["rule_hash"] == item["rule_hash"]]
            if len(entries) != 1 or raw["state"] != "FINISHED":
                raise ValueError("Unadmitted damage contribution")
            _check_item(entries[0], damage, json.loads(raw["settlement"])["stars"], item, output)
            event = db.execute("SELECT * FROM module_mission_events WHERE battle_id=? AND mission_id=? AND rule_hash=?",
                               (raw["id"], item["mission_id"], item["rule_hash"])).fetchone()
            if event is None or event["observed_count"] != 1:
                raise ValueError("Orphan damage contribution")


def validate_saved_row(data, db, row, events, actor, current_mission):
    if not events:
        raise ValueError("Damage progress requires sources, including fractional progress")
    remaining = {}
    for event in events:
        raw = db.execute("SELECT * FROM battle_sessions WHERE id=?", (event["battle_id"],)).fetchone()
        if (raw is None or raw["account_id"] != row["account_id"] or raw["state"] != "FINISHED" or raw["practice"]
                or event["operator_id"] != row["operator_id"] or type(event["credited_at"]) is not int
                or event["credited_at"] < 0 or raw["finished_at"] != event["credited_at"]
                or type(event["observed_count"]) is not int or event["observed_count"] != 1):
            raise ValueError("Invalid damage source")
        source = squad._source(raw)
        value = _envelope(data, source)
        squad._owned(db, value, row["account_id"])
        entries = [e for e in value["entries"] if e["mission_id"] == row["mission_id"] and e["rule_hash"] == row["rule_hash"]]
        items = [item for item in _ledger(source.native_context) or [] if item["mission_id"] == row["mission_id"]]
        if len(entries) != 1 or len(items) != 1:
            raise ValueError("Damage source is not unique")
        entry, item = entries[0], items[0]
        if (entry["operator_id"] != row["operator_id"] or entry["rule"]["module"] != row["module_id"]
                or entry["rule"]["character_id"] != actor["char_id"] or entry["rule"]["target"] != row["target"]
                or current_mission is not None and entry["rule"] != _rule(data, current_mission)):
            raise ValueError("Damage source identity differs")
        _check_item(entry, _saved_damage(source.native_context, _operators(value)), json.loads(raw["settlement"])["stars"], item,
                    _saved_output(source.native_context, _output_keys(value)))
        remaining[raw["id"]] = item
        if raw["id"] == row["battle_id"] and (row["updated_at"] != event["credited_at"] or row["data_hash"] != value["data_hash"]):
            raise ValueError("Damage latest source differs")
    latest = remaining.get(row["battle_id"])
    if latest is None or row["progress"] != min(row["target"], int(_quantity(latest["after_total"]))):
        raise ValueError("Damage progress differs from precise total")
    ident, expected = row["battle_id"], latest["after_total"]
    while ident is not None:
        item = remaining.pop(ident, None)
        if item is None or item["after_total"] != expected:
            raise ValueError("Broken or cyclic damage source chain")
        ident, expected = item["parent_battle_id"], item["before_total"]
    if expected != "0" or remaining:
        raise ValueError("Disconnected damage sources")
