"""Atomic owned-character/form material unlocks/upgrades, separate from selection.

Release time is an explicit local admission policy. Initial and special-mode
module ownership are not inferred from this operation. All declared missions
must have credited progress; missing form task support never grants a pass.
"""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import module_missions
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.domain.operators import check_condition
from terralocal.server.gamedata.modules import ModuleRuleUnavailable
from terralocal.server.persistence import models as m


def _validate(data, row, op):
    definition = data.modules.modules.get(row.module_id)
    if (definition is None or definition.char_id != op.char_id
            or type(row.level) is not int or row.level not in range(4)
            or row.unlocked != (row.level > 0)
            or (definition.category == "INITIAL" and row.level not in (0, 1))):
        raise DomainError("INVALID_MODULE_STATE", "存档中的模组所有权或等级无效，请保留原存档", 503)


def owned_view(ctx, operators):
    """Only persisted gear is projected; no automatic initial/unlocked grants."""
    owned = {op.id:op for op in operators}
    rows = ctx.session.scalars(select(m.OperatorModule).join(m.Operator).where(
        m.Operator.account_id == ctx.account_id).order_by(m.OperatorModule.id)).all()
    result = {}
    if rows and not module_missions.available(ctx.data):
        raise DomainError("MODULE_DATA_UNAVAILABLE", "存档中已有模组，但当前数据未包含模组规则", 503)
    for row in rows:
        op = owned.get(row.operator_id)
        if op is None:
            raise DomainError("INVALID_MODULE_STATE", "模组记录缺少当前账号的干员", 503)
        _validate(ctx.data, row, op)
        template = ctx.data.modules.modules[row.module_id].template_id
        if template is not None:
            if ctx.session.get(m.OperatorTemplate, (op.id, template)) is None:
                raise DomainError("INVALID_MODULE_STATE", "形态模组缺少对应的已拥有形态，请保留存档", 503)
            continue
        result.setdefault(op.id, {})[row.module_id] = {
            "hide":False, "locked":not row.unlocked, "level":row.level}
    from terralocal.server.domain.module_equipment import validate_reference

    for op in operators:
        try:
            validate_reference(ctx.data, op.char_id, op.current_module, result.get(op.id, {}))
        except (ValueError, TypeError) as exc:
            raise DomainError("INVALID_MODULE_STATE", "干员当前模组缺少有效所有权，请保留存档", 503) from exc
    return result


def unlock(ctx, operator_id, module_id, template_id=None):
    from terralocal.server.domain.module_equipment import selection_owner

    op = ctx.operator(operator_id)
    if not module_missions.available(ctx.data):
        raise DomainError("MODULE_DATA_UNAVAILABLE", "当前数据没有模组规则", 503)
    definition = ctx.data.modules.modules.get(module_id)
    if definition is None or definition.char_id != op.char_id:
        raise DomainError("UNKNOWN_MODULE", "所选模组不属于该干员", 404)
    selection_owner(ctx, op, template_id)
    scope = None if template_id in (None, op.char_id) else template_id
    if definition.template_id != scope:
        raise DomainError("MODULE_TEMPLATE_MISMATCH", "所选模组不属于此形态", 409)
    if definition.category != "ADVANCED" or definition.special:
        raise NotImplementedFeature("初始或特殊模式模组的解锁策略")
    row = ctx.session.scalar(select(m.OperatorModule).where(
        m.OperatorModule.operator_id == op.id, m.OperatorModule.module_id == module_id))
    if row is not None:
        _validate(ctx.data, row, op)
        if row.unlocked:
            return {}  # New sequence/login/concurrent retries must not charge again.
    if (ctx.now < definition.get_time
            or not check_condition(op, {"phase":definition.show_phase, "level":definition.show_level})
            or not check_condition(op, {"phase":definition.unlock_phase, "level":definition.unlock_level})):
        raise DomainError("MODULE_LOCKED", "模组尚未开放或干员阶段等级不足", 409)
    try:
        costs, favor = definition.cost_for(1), definition.favor_for(1)
    except ModuleRuleUnavailable:
        raise DomainError("MODULE_RULE_UNAVAILABLE", "当前数据未声明完整的解锁费用和信赖要求", 503) from None
    if favor > 0 and not ctx.data.favor_curve.meets_requirement(op.trust, favor):
        raise DomainError("MODULE_FAVOR_REQUIRED", "干员信赖尚未达到模组要求", 409)
    if definition.has_unlock_missions and not definition.mission_ids:
        raise DomainError("MODULE_RULE_UNAVAILABLE", "模组声明需要任务，但未提供任务条件", 503)
    progress = module_missions.snapshot(ctx, [op])["missions"]
    if any(progress[key]["value"] < progress[key]["target"] for key in definition.mission_ids):
        raise DomainError("MODULE_MISSIONS_PENDING", "请先完成此模组的全部任务", 409)
    ctx.consume([{"id":item.item_id, "count":item.count} for item in costs])
    if row is None:
        row = m.OperatorModule(operator_id=op.id, module_id=module_id)
        ctx.session.add(row)
    row.level, row.unlocked = 1, True
    # Unlocking does not silently change any current selection or saved squad.
    ctx.emit("OperatorModuleUnlocked", operator_id=op.id, module_id=module_id,
             **({"template_id": template_id} if template_id is not None else {}))
    return {}


def upgrade(ctx, operator_id, module_id, target_level, template_id=None):
    """Pay every crossed tier, while keeping the target favor requirement.

    Frozen M117692 supplies needPlayerRequires=false to the upgrade view.
    Already-achieved targets are local monotonic retries, never downgrades.
    """
    from terralocal.server.domain.module_equipment import resolve, selection_owner

    if type(target_level) is not int or target_level not in (1, 2, 3):
        raise DomainError("INVALID_MODULE_LEVEL", "目标模组等级无效")
    op = ctx.operator(operator_id)
    selection_owner(ctx, op, template_id)
    current = resolve(ctx, op, module_id, template_id=template_id)
    if current.id is None:
        raise DomainError("UNKNOWN_MODULE", "请选择已解锁的模组", 404)
    definition = ctx.data.modules.modules[module_id]
    if definition.category != "ADVANCED":
        raise NotImplementedFeature("初始模组的独立升级策略")
    if target_level <= current.level:
        return {}  # A delayed/new-session request cannot buy a tier twice.
    try:
        costs = [item for level in range(current.level + 1, target_level + 1)
                 for item in definition.cost_for(level)]
        favor = definition.favor_for(target_level)
    except ModuleRuleUnavailable:
        raise DomainError("MODULE_RULE_UNAVAILABLE", "当前数据未声明完整的升级费用和信赖要求", 503) from None
    if favor > 0 and not ctx.data.favor_curve.meets_requirement(op.trust, favor):
        raise DomainError("MODULE_FAVOR_REQUIRED", "干员信赖尚未达到目标模组等级要求", 409)
    ctx.consume([{"id":item.item_id, "count":item.count} for item in costs])
    row = ctx.session.scalar(select(m.OperatorModule).where(
        m.OperatorModule.operator_id == op.id, m.OperatorModule.module_id == module_id))
    row.level = target_level
    ctx.emit("OperatorModuleUpgraded", operator_id=op.id, module_id=module_id,
             from_level=current.level, level=target_level, gamedata_hash=ctx.data.manifest["hash"],
             **({"template_id": template_id} if template_id is not None else {}))
    return {}


def preflight(data, path):
    """Validate existing equipment before opening a save for writes/recovery."""
    from terralocal.server.persistence.migrations import MODULE_MISSION_REVISION, revision_at_least

    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "operator_modules" not in names:
                if "alembic_version" in names and any(revision_at_least(r[0], MODULE_MISSION_REVISION)
                        for r in db.execute("SELECT version_num FROM alembic_version")):
                    raise ValueError("当前版本缺少模组所有权表")
                return  # Base schema migration remains responsible for older saves.
            columns = {r[1] for r in db.execute("PRAGMA table_info(operator_modules)")}
            if set(m.OperatorModule.__table__.columns.keys()) - columns:
                raise ValueError("模组存档字段不完整")
            rows = list(db.execute("SELECT * FROM operator_modules"))
            if rows and not module_missions.available(data):
                raise ValueError("已有模组保存缺少匹配数据")
            seen = set()
            for row in rows:
                op = db.execute("SELECT char_id,account_id FROM operators WHERE id=?", (row["operator_id"],)).fetchone()
                if (op is None or type(row["operator_id"]) is not int or row["operator_id"] < 1
                        or type(row["module_id"]) is not str
                        or type(row["unlocked"]) is not int or row["unlocked"] not in (0, 1)
                        or db.execute("SELECT 1 FROM accounts WHERE id=?", (op["account_id"],)).fetchone() is None):
                    raise ValueError("模组所有权记录无效")
                key = (row["operator_id"], row["module_id"])
                if key in seen:
                    raise ValueError("模组所有权记录重复")
                seen.add(key)
                _validate(data, SimpleNamespace(**dict(row)), SimpleNamespace(**dict(op)))
            from terralocal.server.domain.module_equipment import preflight as equipment_preflight

            equipment_preflight(db, data)
    except (DomainError, sqlite3.DatabaseError, KeyError, TypeError, ValueError) as error:
        raise ValueError("模组保存无法验证；已保留原保存") from error
