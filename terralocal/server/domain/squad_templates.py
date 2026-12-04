"""Versioned, account-owned template choices for one saved formation slot.

The client constructs per-template skill/equipment entries. Replacing the
submitted map, retaining unmentioned legacy base fields, and changeSkill only
changing the selected template's default are explicit local server policies.
"""

import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from types import MappingProxyType, SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

POLICY = "owned-squad-template-selection-v1"


@dataclass(frozen=True)
class TemplateSkill:
    skill_index: int
    module_id: str | None

    def wire(self):
        return {"skillIndex": self.skill_index, "currentEquip": self.module_id}


@dataclass(frozen=True)
class Selection:
    current: str
    entries: Mapping[str, TemplateSkill]

    def wire(self):
        return {"currentTmpl": self.current, "tmpl": {key: row.wire() for key, row in self.entries.items()}}

    def state(self, data):
        return {"policy": POLICY, "gamedata_hash": data.manifest["hash"], **self.wire()}


def _invalid():
    return DomainError("INVALID_SQUAD_TEMPLATE_STATE", "编队形态记录无法验证，请保留原存档", 503)


def _parse(data, op, state, owned_templates, equipment):
    from terralocal.server.domain.character_templates import available
    from terralocal.server.domain.module_equipment import validate_reference
    from terralocal.server.domain.operators import check_condition

    if (not available(data) or type(state) is not dict
            or set(state) != {"policy", "gamedata_hash", "currentTmpl", "tmpl"}
            or state["policy"] != POLICY or state["gamedata_hash"] != data.manifest["hash"]):
        raise ValueError("编队形态版本或来源不匹配")
    group = data.character_patches.groups.get(op.char_id)
    current, entries = state["currentTmpl"], state["tmpl"]
    if (group is None or type(current) is not str or current not in group.templates
            or type(entries) is not dict or current not in entries or not entries
            or len(entries) > len(group.templates)):
        raise ValueError("编队形态选择不属于该干员")
    checked = {}
    for template, entry in sorted(entries.items()):
        if (type(template) is not str or template not in group.templates
                or template != op.char_id and template not in owned_templates
                or type(entry) is not dict or set(entry) != {"skillIndex", "currentEquip"}):
            raise ValueError("编队包含未拥有的形态或未知字段")
        skills = data.character_template(op.char_id, template)["skills"]
        skill, module_id = entry["skillIndex"], entry["currentEquip"]
        if (type(skill) is not int or (skill not in range(len(skills)) if skills else skill not in {0, -1})
                or skills and not check_condition(op, skills[skill]["unlockCond"])):
            raise ValueError("编队形态技能尚未解锁")
        if module_id is not None:
            if type(module_id) is not str or not module_id:
                raise ValueError("编队形态模组标识无效")
            validate_reference(data, op.char_id, module_id, equipment,
                               template_id=None if template == op.char_id else template)
            definition = data.modules.modules[module_id]
            if (definition.category not in {"INITIAL", "ADVANCED"} or definition.special
                    or definition.category == "INITIAL" and equipment[module_id]["level"] != 1):
                raise ValueError("编队形态模组不在普通已拥有范围")
        checked[template] = TemplateSkill(skill, module_id)
    return Selection(current, MappingProxyType(checked))


def _owned(ctx, op):
    from terralocal.server.domain.modules import _validate

    templates = {row.template_id for row in ctx.session.scalars(select(m.OperatorTemplate).where(
        m.OperatorTemplate.operator_id == op.id))}
    equipment = {}
    for row in ctx.session.scalars(select(m.OperatorModule).where(m.OperatorModule.operator_id == op.id)):
        _validate(ctx.data, row, op)
        equipment[row.module_id] = {"locked": not row.unlocked, "level": row.level}
    return templates, equipment


def prepare(ctx, op, payload):
    from terralocal.server.domain.character_templates import reconcile

    reconcile(ctx)
    templates, equipment = _owned(ctx, op)
    state = {"policy": POLICY, "gamedata_hash": ctx.data.manifest["hash"],
             "currentTmpl": payload["currentTmpl"], "tmpl": {
                 key: {"skillIndex": value["skillIndex"], "currentEquip": value.get("currentEquip") or None}
                 for key, value in payload["tmpl"].items()}}
    try:
        return _parse(ctx.data, op, state, templates, equipment)
    except (ValueError, KeyError, TypeError) as error:
        raise DomainError("INVALID_TEMPLATE_FORMATION", "编队形态、技能或模组不属于已拥有的有效配置", 409) from error


def selected_default(ctx, op, selection):
    skill = selection.entries[selection.current].skill_index
    if selection.current == op.char_id:
        op.default_skill = skill
    else:
        row = ctx.session.get(m.OperatorTemplate, (op.id, selection.current))
        if row is None:
            raise _invalid()
        row.default_skill = skill


def read(ctx, slot):
    if slot.template_state is None:
        return None
    try:
        op = ctx.operator(slot.operator_id)
        templates, equipment = _owned(ctx, op)
        return _parse(ctx.data, op, slot.template_state, templates, equipment)
    except (DomainError, ValueError, KeyError, TypeError) as error:
        raise _invalid() from error


def view(ctx, slot):
    base = {"charInstId": slot.operator_id, "skillIndex": slot.skill_index, "currentEquip": slot.module_id}
    selection = read(ctx, slot)
    return {**base, **selection.wire()} if selection else base


def preflight(data, path):
    """Validate existing slot state before migration, WAL, or restore activation."""
    from terralocal.server.persistence.migrations import SQUAD_TEMPLATE_REVISION, revision_at_least

    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "squad_slots" not in names:
                return  # Core schema validation owns incomplete historical saves.
            columns = {row[1] for row in db.execute("PRAGMA table_info(squad_slots)")}
            versions = [r[0] for r in db.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in names else []
            if "template_state" not in columns:
                if any(revision_at_least(v, SQUAD_TEMPLATE_REVISION) for v in versions):
                    raise ValueError("当前编队版本缺少形态列")
                return
            slots = [row for row in db.execute("SELECT * FROM squad_slots") if row["template_state"] is not None]
            if not slots:
                return
            operators = {row["id"]: SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM operators")}
            templates = {}
            for row in db.execute("SELECT operator_id,template_id FROM operator_templates"):
                templates.setdefault(row["operator_id"], set()).add(row["template_id"])
            equipment = {}
            for row in db.execute("SELECT operator_id,module_id,unlocked,level FROM operator_modules"):
                equipment.setdefault(row["operator_id"], {})[row["module_id"]] = {
                    "locked": not bool(row["unlocked"]), "level": row["level"]}
            for slot in slots:
                op = operators.get(slot["operator_id"])
                if (op is None or op.account_id != slot["account_id"] or type(slot["slot"]) is not int
                        or slot["slot"] not in range(12)
                        or db.execute("SELECT 1 FROM accounts WHERE id=?", (slot["account_id"],)).fetchone() is None
                        or db.execute("SELECT 1 FROM squads WHERE account_id=? AND squad_id=?",
                            (slot["account_id"], slot["squad_id"])).fetchone() is None):
                    raise ValueError("编队形态的账号、槽位或干员不匹配")
                _parse(data, op, json.loads(slot["template_state"]), templates.get(op.id, set()), equipment.get(op.id, {}))
    except (DomainError, sqlite3.DatabaseError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("编队形态存档无法验证；已保留原存档") from error
