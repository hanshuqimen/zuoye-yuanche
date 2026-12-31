"""Owned NORMAL pool selections with immutable, version-bound patch history.

The optional initial catalog distinguishes OWN from fixed PRESET/BACK_UP.
Metadata-only sources keep their explicit-selection view. DIY, friend assist
and alternative module eligibility still need independent consumers. This
does not grant permanent operators/equipment or create a game scene.
"""

import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "autochess-owned-normal-pool-patch-v1"
EVENT = "AutoChessPoolChanged"


def source(data, *, required=True):
    result = getattr(data, "autochess_pool_catalog", None)
    if required and result is None:
        raise DomainError("AUTOCHESS_POOL_SOURCE", "棋子池部署需要匹配的完整来源", 503)
    return result


def bad():
    return DomainError("AUTOCHESS_POOL_SAVE", "卫戍棋子池保存、所有权或审计来源不匹配，请保留存档", 503)


def _at(value):
    if type(value) is not int or not 0 <= value <= MAX_TIMESTAMP:
        raise ValueError("棋子池时刻非法")
    return value


def _uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise ValueError("棋子池历史标识非法")


def _choice(plan, skill, module):
    if type(skill) is not int or skill not in plan["skill_indices"]:
        raise DomainError("AUTOCHESS_POOL_SKILL", "所选技能不属于本棋子的固定状态", 409)
    if module not in (None, "") and (type(module) is not str or module != plan["default_module"]):
        # Keep the proven source default and explicit unequip available. The
        # client has a separate module selector; do not invent its full rules.
        raise DomainError("AUTOCHESS_POOL_MODULE_UNSUPPORTED", "其他模组的卫戍资格尚需独立匹配", 501)
    return {"skill_index": skill, "module_id": module or None}


def _payload(row):
    return {"policy": row.policy, "change_id": row.id, "uid": row.uid, "sequence": row.sequence,
        "activity_id": row.activity_id, "data_hash": row.data_hash, "source_hash": row.source_hash,
        "changed_at": row.changed_at, "patch": row.patch}


def validate(data, account, changes, events, operators):
    """Read-only admission of every patch and its full independent audit row."""
    try:
        if not changes and not events:
            return {}
        catalog = source(data)
        if account is None:
            raise ValueError("棋子池账号缺失")
        ordered = sorted(changes, key=lambda row: row.sequence)
        if [row.sequence for row in ordered] != list(range(1, len(ordered) + 1)):
            raise ValueError("棋子池历史序列不连续")
        seen, current = set(), {}
        for row in ordered:
            _uuid(row.id)
            _uuid(row.event_id)
            _at(row.changed_at)
            if (type(row.sequence) is not int or row.account_id != account.id or row.uid != account.uid
                    or row.policy != POLICY or row.data_hash != catalog.data_hash or row.source_hash != catalog.hash
                    or type(row.patch) is not dict or not row.patch or row.event_id in seen):
                raise ValueError("棋子池来源、序列或账号不匹配")
            for chess_id, entry in row.patch.items():
                if type(entry) is not dict or set(entry) != {"source", "operator_id", "skill_index", "module_id"}:
                    raise ValueError("棋子池部署保存字段不同")
                plan = catalog.load_owned_plan(entry["source"])
                if (plan["activity_id"] != row.activity_id or plan["chess_id"] != chess_id
                        or not plan["start"] <= row.changed_at < plan["end"]):
                    raise ValueError("棋子池部署赛季、棋子或窗口不同")
                if type(entry["operator_id"]) is not int:
                    raise ValueError("棋子池永久干员实例非法")
                op = operators.get(entry["operator_id"])
                if op is None or op.account_id != account.id or op.char_id != plan["char_id"]:
                    raise ValueError("棋子池永久干员不属于当前账号")
                chosen = _choice(plan, entry["skill_index"], entry["module_id"])
                if entry["module_id"] != chosen["module_id"]:
                    raise ValueError("保存不能混用空字符串与明确无模组")
                current.setdefault(row.activity_id, {})[chess_id] = entry
            event = events.get(row.event_id)
            if (event is None or event.account_id != account.id or event.event_type != EVENT
                    or type(event.occurred_at) is not int or event.occurred_at != row.changed_at
                    or not same_json_value(event.payload, _payload(row))):
                raise ValueError("棋子池审计事件不匹配")
            seen.add(row.event_id)
        if seen != set(events):
            raise ValueError("棋子池存在孤立或跨账号审计事件")
        return current
    except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise bad() from error


def history(ctx):
    changes = ctx.rows(m.AutoChessPoolChange)
    events = {row.id: row for row in ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT))}
    operators = {row.id: row for row in ctx.rows(m.Operator)}
    return changes, validate(ctx.data, ctx.session.get(m.Account, ctx.account_id), changes, events, operators), operators


def set_deploy(ctx, activity_id, requested):
    catalog = source(ctx.data)
    if type(requested) is not dict or not requested:
        raise DomainError("AUTOCHESS_POOL_EMPTY", "棋子池部署需要明确的局部修改", 400)
    changes, current, operators = history(ctx)
    by_char = {row.char_id: row for row in operators.values()}
    patch = {}
    for chess_id, deploy in requested.items():
        plan = catalog.owned_plan(activity_id, chess_id, ctx.now)
        if type(deploy) is not dict or set(deploy) != {"skillIndex", "currentEquip"}:
            raise DomainError("AUTOCHESS_POOL_DEPLOY", "棋子池部署字段不同", 400)
        op = by_char.get(plan["char_id"])
        if op is None:
            raise DomainError("AUTOCHESS_POOL_NOT_OWNED", "尚未拥有该普通棋子的对应干员", 409)
        chosen = _choice(plan, deploy["skillIndex"], deploy["currentEquip"])
        entry = {"source": plan, "operator_id": op.id, **chosen}
        if not same_json_value(current.get(activity_id, {}).get(chess_id), entry):
            patch[chess_id] = entry
    if not patch:
        return {}
    account = ctx.session.get(m.Account, ctx.account_id)
    row = m.AutoChessPoolChange(id=str(uuid.uuid4()), account_id=ctx.account_id, uid=account.uid,
        sequence=len(changes) + 1, activity_id=activity_id, policy=POLICY, data_hash=catalog.data_hash,
        source_hash=catalog.hash, changed_at=ctx.now, patch=patch, event_id=str(uuid.uuid4()))
    ctx.session.add(m.DomainEvent(id=row.event_id, account_id=ctx.account_id, event_type=EVENT,
        payload=_payload(row), occurred_at=ctx.now))
    ctx.session.flush()
    ctx.session.add(row)
    ctx.session.flush()
    return {}


def _owned_slot(ctx, catalog, chess_id, op, template, chosen, attributes, owned_skins):
    from terralocal.server.domain import battle_templates
    from terralocal.server.protocol.autochess_state import OwnedPoolSlot

    key = op.id, template
    if key not in attributes:
        definition = ctx.data.characters[template or op.char_id]
        if (type(op.evolve_phase) is not int or op.evolve_phase not in range(len(definition["phases"]))
                or type(op.level) is not int or not 1 <= op.level <= definition["phases"][op.evolve_phase]["maxLevel"]):
            raise ValueError("永久干员养成超出匹配版本")
        # Mode skills are fixed-source choices. Resolving permanent skill
        # ownership for each initial chess would add irrelevant SQL queries.
        skin_id = op.skin if template is None else battle_templates.form(ctx, op, template).skin_id
        skin = battle_templates._skin(ctx.data, op.char_id, template or op.char_id, skin_id, op.evolve_phase)
        if not (skin["builtinPhases"] or skin["builtinPatchId"] or skin_id in owned_skins):
            raise ValueError("棋子外观没有所有权")
        attributes[key] = {"charId": op.char_id, "tmplId": template, "skin": skin_id,
            "cultivateEffect": catalog.cultivation_effect(op.evolve_phase, op.level), "potentialRank": op.potential}
    return OwnedPoolSlot(chessId=chess_id, **attributes[key], diyBackupChessId=None,
        currentEquip=chosen["module_id"], type=0, skillIndex=chosen["skill_index"], assistInfo=None).model_dump()


def snapshot(ctx):
    from terralocal.server.protocol.autochess_state import BuiltinPoolSlot

    catalog = source(ctx.data, required=False)
    _changes, current, operators = history(ctx)
    if catalog is None:
        return {}
    attributes = {}
    owned_skins = {row.skin_id for row in ctx.rows(m.OwnedSkin)}
    try:
        initial = getattr(ctx.data, "autochess_initial_pool_catalog", None)
        if initial is None:
            return {activity_id: {chess_id: _owned_slot(ctx, catalog, chess_id,
                operators[entry["operator_id"]], entry["source"]["template_id"], entry, attributes, owned_skins)
                for chess_id, entry in entries.items()} for activity_id, entries in current.items()}
        if initial.pool_hash != catalog.hash or initial.data_hash != catalog.data_hash:
            raise ValueError("初始棋子池与配置保存不属于同版来源")
        by_char = {row.char_id: row for row in operators.values()}
        result = {}
        for activity_id, slots in initial.seasons.items():
            result[activity_id] = {}
            overrides = current.get(activity_id, {})
            if set(overrides) - set(slots):
                raise ValueError("已保存部署不能在初始池中被丢弃")
            for chess_id, slot in slots.items():
                op = by_char.get(slot.char_id) if slot.kind == "NORMAL" else None
                if op is None:
                    result[activity_id][chess_id] = BuiltinPoolSlot.model_validate(dict(slot.builtin)).model_dump()
                else:
                    chosen = overrides.get(chess_id, {"skill_index": slot.default_skill, "module_id": slot.default_module})
                    result[activity_id][chess_id] = _owned_slot(ctx, catalog, chess_id, op, None, chosen, attributes, owned_skins)
        return result
    except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise bad() from error


def preflight(data, path):
    """Before migration/WAL, reject lost source/history rather than repair it."""
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import AUTOCHESS_POOL_REVISION, revision_at_least

    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            versions = [row[0] for row in db.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in tables else []
            if "autochess_pool_changes" not in tables:
                if any(revision_at_least(version, AUTOCHESS_POOL_REVISION) for version in versions):
                    raise ValueError("棋子池当前版本缺少必需表")
                if "domain_events" in tables and db.execute("SELECT 1 FROM domain_events WHERE event_type=? LIMIT 1", (EVENT,)).fetchone():
                    raise ValueError("棋子池历史表缺失但存在审计事件")
                return
            columns = {row[1] for row in db.execute("PRAGMA table_info(autochess_pool_changes)")}
            if columns != {column.name for column in m.AutoChessPoolChange.__table__.columns}:
                raise ValueError("棋子池历史字段不完整")

            def load(table, json_fields=(), suffix="", params=()):
                result = []
                for item in db.execute("SELECT * FROM " + table + suffix, params):
                    values = dict(item)
                    for field in json_fields:
                        values[field] = json.loads(values[field])
                    result.append(SimpleNamespace(**values))
                return result

            changes = load("autochess_pool_changes", ("patch",))
            events = load("domain_events", ("payload",), " WHERE event_type=?", (EVENT,))
            if not changes and not events:
                return
            accounts = {row.id: row for row in load("accounts")}
            operators = {row.id: row for row in load("operators")}
            for account_id in {row.account_id for row in changes + events}:
                validate(data, accounts.get(account_id), [row for row in changes if row.account_id == account_id],
                    {row.id: row for row in events if row.account_id == account_id}, operators)
    except (DomainError, ValueError, TypeError, KeyError, sqlite3.DatabaseError) as error:
        raise ValueError("卫戍棋子池保存缺少匹配的完整来源") from error
