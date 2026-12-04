"""Shared character growth and independently owned template state.

Stage/time reconciliation is an explicit local policy driven by the pinned
table, not a claim to have observed official server entitlement code.
"""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.persistence import models as m

POLICY = "char-patch-stage-and-time-v1"


def available(data):
    return data is not None and "char_patch_table" in data.manifest.get("tables", {})


def _invalid():
    return DomainError("INVALID_CHARACTER_TEMPLATE_STATE", "角色形态保存或来源无法验证，请保留原存档", 503)


def _validate(data, op, row, owns_skin):
    from terralocal.server.domain.skins import definition as skin_definition

    if (type(row.template_id) is not str or row.template_id == op.char_id
            or data.character_patches.owners.get(row.template_id) != op.char_id
            or row.operator_id != op.id or row.gamedata_hash != data.manifest["hash"]
            or type(row.unlocked_at) is not int or not 0 <= row.unlocked_at < 2**63):
        raise _invalid()
    definition = data.character_template(op.char_id, row.template_id)
    count = len(definition["skills"])
    if type(row.default_skill) is not int or (row.default_skill not in range(count) if count else row.default_skill not in {-1, 0}):
        raise _invalid()
    try:
        skin = skin_definition(data, row.skin_id, char_id=op.char_id)
    except DomainError as error:
        raise _invalid() from error
    if skin["builtinPatchId"] != row.template_id and not (
            skin["tmplId"] == row.template_id and owns_skin(row.skin_id)):
        raise _invalid()


def _rows(ctx, op):
    return ctx.session.scalars(select(m.OperatorTemplate).where(
        m.OperatorTemplate.operator_id == op.id).order_by(m.OperatorTemplate.template_id)).all()


def reconcile(ctx):
    if not available(ctx.data):
        return False
    catalog = ctx.data.character_patches
    operators = {op.id: op for op in ctx.session.scalars(select(m.Operator).where(m.Operator.account_id == ctx.account_id))}
    owned = {}
    for row in ctx.session.scalars(select(m.OperatorTemplate).join(m.Operator).where(m.Operator.account_id == ctx.account_id)):
        op = operators[row.operator_id]
        _validate(ctx.data, op, row, lambda ident: ctx.session.get(m.OwnedSkin, (ctx.account_id, ident)) is not None)
        owned.setdefault(op.id, {})[row.template_id] = row
    changed = False
    for op in operators.values():
        if op.current_template is not None and op.current_template not in owned.get(op.id, {}):
            raise _invalid()
        group = catalog.groups.get(op.char_id)
        if group is None:
            continue
        for template in group.templates:
            if template == op.char_id or template in owned.get(op.id, {}):
                continue
            conditions = catalog.conditions[template]
            evidence = []
            for condition in conditions:
                stage = ctx.session.get(m.StageProgress, (ctx.account_id, condition.stage_id))
                if ctx.now < condition.unlock_at or stage is None or stage.stars < condition.required_stars:
                    break
                evidence.append({"stage_id": condition.stage_id, "required_stars": condition.required_stars,
                                 "stars": stage.stars, "unlock_at": condition.unlock_at})
            else:
                table = ctx.data.table("skin_table")
                skin = table.get("buildinPatchMap", {}).get(op.char_id, {}).get(template)
                if type(skin) is not str or not skin:
                    raise DomainError("CHARACTER_TEMPLATE_SKIN_MISSING", "角色形态默认外观映射缺失", 503)
                row = m.OperatorTemplate(operator_id=op.id, template_id=template, skin_id=skin,
                    default_skill=0, current_module=None, unlocked_at=ctx.now, gamedata_hash=ctx.data.manifest["hash"])
                _validate(ctx.data, op, row, lambda _ident: False)
                ctx.session.add(row)
                skills = {s.skill_id for s in ctx.session.scalars(select(m.OperatorSkill).where(m.OperatorSkill.operator_id == op.id))}
                for skill in catalog.character(op.char_id, template)["skills"]:
                    if skill["skillId"] not in skills:
                        ctx.session.add(m.OperatorSkill(operator_id=op.id, skill_id=skill["skillId"]))
                        skills.add(skill["skillId"])
                ctx.session.flush()
                owned.setdefault(op.id, {})[template] = row
                ctx.emit("CharacterTemplateUnlocked", operator_id=op.id, template_id=template,
                         policy=POLICY, gamedata_hash=ctx.data.manifest["hash"], conditions=evidence)
                changed = True
    return changed


def change(ctx, operator_id, template_id):
    op = ctx.operator(operator_id)
    if not available(ctx.data):
        raise DomainError("CHARACTER_TEMPLATE_DATA_MISSING", "当前数据没有角色形态规则", 503)
    group = ctx.data.character_patches.groups.get(op.char_id)
    if group is None or template_id not in group.templates:
        raise DomainError("UNKNOWN_CHARACTER_TEMPLATE", "所选形态不属于该干员", 404)
    reconcile(ctx)
    if template_id != op.char_id and ctx.session.get(m.OperatorTemplate, (op.id, template_id)) is None:
        raise DomainError("CHARACTER_TEMPLATE_LOCKED", "尚未满足此形态的明确解锁条件", 409)
    selected = None if template_id == op.char_id else template_id
    if op.current_template != selected:
        op.current_template = selected
        ctx.emit("CharacterTemplateSelected", operator_id=op.id, template_id=template_id,
                 gamedata_hash=ctx.data.manifest["hash"])
    return {}


def _equipment(ctx, op, row):
    from terralocal.server.domain import module_equipment, modules

    result = {}
    for module in ctx.session.scalars(select(m.OperatorModule).where(m.OperatorModule.operator_id == op.id)):
        modules._validate(ctx.data, module, op)
        if ctx.data.modules.modules[module.module_id].template_id == row.template_id:
            result[module.module_id] = {"hide": False, "locked": not module.unlocked, "level": module.level}
    try:
        module_equipment.validate_reference(ctx.data, op.char_id, row.current_module, result, template_id=row.template_id)
    except ValueError as error:
        raise _invalid() from error
    return result


def project(ctx, op, base, skills):
    if not available(ctx.data):
        if op.current_template is not None:
            raise _invalid()
        return base
    group = ctx.data.character_patches.groups.get(op.char_id)
    if group is None:
        if op.current_template is not None:
            raise _invalid()
        return base
    if group.default != op.char_id:
        raise NotImplementedFeature("非主形态默认项的初始化策略")
    from terralocal.server.domain.operators import check_condition

    patches = {op.char_id: {"skinId": base["skin"], "defaultSkillIndex": base["defaultSkillIndex"],
                           "skills": base["skills"], "currentEquip": base["currentEquip"], "equip": base["equip"]}}
    progress = {s.skill_id: s for s in skills.get(op.id, [])}
    for row in _rows(ctx, op):
        _validate(ctx.data, op, row, lambda ident: ctx.session.get(m.OwnedSkin, (ctx.account_id, ident)) is not None)
        projected_skills = []
        for skill in ctx.data.character_template(op.char_id, row.template_id)["skills"]:
            owned = progress.get(skill["skillId"])
            projected_skills.append({"skillId": skill["skillId"], "unlock": int(check_condition(op, skill["unlockCond"])),
                "state": 1 if owned and owned.training_complete_at else 0,
                "specializeLevel": owned.mastery if owned else 0,
                "completeUpgradeTime": owned.training_complete_at if owned and owned.training_complete_at else -1})
        patches[row.template_id] = {"skinId": row.skin_id, "defaultSkillIndex": row.default_skill,
            "skills": projected_skills, "currentEquip": row.current_module, "equip": _equipment(ctx, op, row)}
    current = op.current_template or op.char_id
    if current not in patches:
        raise _invalid()
    return {**base, "currentTmpl": current, "tmpl": patches}


def preflight(data, path):
    """Read existing state before migration/WAL or restoration activation."""
    from terralocal.server.domain import module_equipment
    from terralocal.server.persistence.migrations import CHARACTER_TEMPLATE_REVISION, revision_at_least

    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "operators" not in names:
                return  # The core schema checker owns older incomplete schemas.
            columns = {r[1] for r in db.execute("PRAGMA table_info(operators)")}
            versions = [r[0] for r in db.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in names else []
            required = any(revision_at_least(v, CHARACTER_TEMPLATE_REVISION) for v in versions)
            if required and ("current_template" not in columns or "operator_templates" not in names):
                raise _invalid()
            rows = []
            if "operator_templates" in names:
                saved = {r[1] for r in db.execute("PRAGMA table_info(operator_templates)")}
                if set(m.OperatorTemplate.__table__.columns.keys()) - saved:
                    raise _invalid()
                rows = [SimpleNamespace(**dict(r)) for r in db.execute("SELECT * FROM operator_templates")]
            operators = {r["id"]: SimpleNamespace(**dict(r)) for r in db.execute("SELECT * FROM operators")}
            references = [(op.id, getattr(op, "current_template", None)) for op in operators.values()]
            template_modules = []
            if data and "uniequip_table" in data.manifest["tables"] and "operator_modules" in names:
                template_modules = [dict(r) for r in db.execute("SELECT * FROM operator_modules")
                    if r["module_id"] in data.modules.modules and data.modules.modules[r["module_id"]].template_id is not None]
            if not rows and not template_modules and not any(current is not None for _, current in references):
                return
            if not available(data):
                raise _invalid()
            owned = {}
            for row in rows:
                op = operators.get(row.operator_id)
                if op is None or db.execute("SELECT 1 FROM accounts WHERE id=?", (op.account_id,)).fetchone() is None:
                    raise _invalid()
                _validate(data, op, row, lambda ident: db.execute("SELECT 1 FROM owned_skins WHERE account_id=? AND skin_id=?",
                    (op.account_id, ident)).fetchone() is not None)
                if (op.id, row.template_id) in owned:
                    raise _invalid()
                owned[op.id, row.template_id] = row
            for ident, current in references:
                if current is not None and (ident, current) not in owned:
                    raise _invalid()
            equipment = {}
            for module in template_modules:
                definition = data.modules.modules[module["module_id"]]
                key = module["operator_id"], definition.template_id
                if key not in owned:
                    raise _invalid()
                equipment.setdefault(key, {})[module["module_id"]] = {"locked": not bool(module["unlocked"]), "level": module["level"]}
            for key, row in owned.items():
                module_equipment.validate_reference(data, operators[row.operator_id].char_id,
                    row.current_module, equipment.get(key, {}), template_id=row.template_id)
    except (DomainError, sqlite3.DatabaseError, KeyError, TypeError, ValueError) as error:
        raise ValueError("角色形态存档无法验证；已保留原存档") from error
