"""Owned ordinary equipment selections and immutable battle gear.

The default, each saved squad and a replay's recorded level are independent.
No missing client dictionary entry or level fallback grants ownership here.
Explicit ordinary INITIAL ownership is supported at level one only.
"""

import json
from dataclasses import dataclass

from sqlalchemy import select

from terralocal.server.domain import module_missions
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

LEGACY_POLICY = "owned-advanced-equipment-snapshot-v1"
POLICY = "owned-ordinary-equipment-snapshot-v2"
TEMPLATE_POLICY = "owned-template-equipment-snapshot-v3"
KEY = "equipment_snapshot"


@dataclass(frozen=True)
class Equipment:
    id: str | None = None
    level: int = 0

    def snapshot(self):
        # Keep old no-equipment formation hashes and record shapes unchanged.
        return {"uniequipId": self.id, "uniequipLevel": self.level} if self.id else {}


def resolve(ctx, op, module_id, *, level=None, template_id=None):
    scope = None if template_id in (None, op.char_id) else template_id
    if scope is not None:
        from terralocal.server.domain.battle_templates import form

        form(ctx, op, scope)
    if module_id in (None, ""):
        if level not in (None, 0):
            raise DomainError("INVALID_MODULE_LEVEL", "没有模组时不能指定模组等级", 409)
        return Equipment()
    if not module_missions.available(ctx.data):
        raise DomainError("MODULE_DATA_UNAVAILABLE", "当前数据没有模组规则", 503)
    definition = ctx.data.modules.modules.get(module_id)
    if definition is None or definition.char_id != op.char_id:
        raise DomainError("UNKNOWN_MODULE", "所选模组不属于该干员", 404)
    if definition.template_id != scope:
        raise DomainError("MODULE_TEMPLATE_MISMATCH", "所选模组不属于此形态", 409)
    if definition.category not in {"INITIAL", "ADVANCED"} or definition.special:
        raise NotImplementedFeature("特殊模式模组的装备条件")
    row = ctx.session.scalar(select(m.OperatorModule).where(
        m.OperatorModule.operator_id == op.id, m.OperatorModule.module_id == module_id))
    if row is None:
        raise DomainError("MODULE_NOT_OWNED", "请先解锁所选模组", 409)
    from terralocal.server.domain.modules import _validate

    _validate(ctx.data, row, op)
    if not row.unlocked:
        raise DomainError("MODULE_NOT_OWNED", "请先解锁所选模组", 409)
    if level is not None and (type(level) is not int or not 1 <= level <= row.level):
        raise DomainError("INVALID_MODULE_LEVEL", "模组记录等级超过已拥有等级或无效", 409)
    return Equipment(module_id, row.level if level is None else level)


def selection_owner(ctx, op, template_id=None):
    """An explicit form selects its own persisted default, never the UI pointer."""
    if template_id is not None:
        from terralocal.server.domain.battle_templates import form

        form(ctx, op, template_id)  # Membership, ownership and current-data binding.
    return op if template_id in (None, op.char_id) else ctx.session.get(m.OperatorTemplate, (op.id, template_id))


def set_default(ctx, operator_id, module_id, template_id=None):
    op = ctx.operator(operator_id)
    owner = selection_owner(ctx, op, template_id)
    chosen = resolve(ctx, op, module_id, template_id=template_id)
    if owner.current_module != chosen.id:
        owner.current_module = chosen.id
        ctx.emit("OperatorModuleSelected", operator_id=op.id, module_id=chosen.id,
                 **({"template_id": template_id} if template_id is not None else {}))
    return {}


def client_default_id(ctx, op, *, template_id=None):
    scope = None if template_id in (None, op.char_id) else template_id
    current = op.current_module
    if scope is not None:
        from terralocal.server.domain.battle_templates import form

        form(ctx, op, scope)
        current = ctx.session.get(m.OperatorTemplate, (op.id, scope)).current_module
    if current:
        return resolve(ctx, op, current, template_id=template_id).id
    # Frozen M107083 takes dictionary index zero, and only if that row is
    # unlocked. Its fallback does not search for another unlocked entry.
    first = next((row for row in ctx.session.scalars(select(m.OperatorModule).where(
        m.OperatorModule.operator_id == op.id).order_by(m.OperatorModule.id))
        if ctx.data.modules.modules[row.module_id].template_id == scope), None)
    if first is None or not first.unlocked:
        return None
    return resolve(ctx, op, first.module_id, template_id=template_id).id


def validate_reference(data, char_id, module_id, equipment, *, template_id=None):
    """A current/squad selection must name an owned unlocked dictionary row."""
    if module_id in (None, ""):
        return
    definition = data.modules.modules.get(module_id) if module_missions.available(data) else None
    row = equipment.get(module_id)
    if (definition is None or definition.char_id != char_id or definition.template_id != template_id or row is None
            or row["locked"] is not False or type(row["level"]) is not int or row["level"] not in range(1, 4)):
        raise ValueError("选择的模组缺少匹配的已解锁所有权")


def from_snapshot(data, row):
    """Read historical levels, without substituting today's default or level."""
    if not isinstance(row, dict):
        raise ValueError("模组战斗快照不是对象")
    fields = {"uniequipId", "uniequipLevel"} & row.keys()
    if not fields:
        return Equipment()
    if fields != {"uniequipId", "uniequipLevel"}:
        raise ValueError("模组战斗快照字段不完整")
    module_id, level = row["uniequipId"], row["uniequipLevel"]
    if (type(module_id) is not str or not module_id or type(level) is not int or level not in range(1, 4)
            or not module_missions.available(data)):
        raise ValueError("模组战斗快照等级或数据无效")
    definition = data.modules.modules.get(module_id)
    template = row.get("tmplId")
    scope = None if template in (None, row.get("charId")) else template
    if (definition is None or definition.char_id != row.get("charId") or definition.template_id != scope
            or definition.category not in {"INITIAL", "ADVANCED"} or definition.special
            or (definition.category == "INITIAL" and level != 1)):
        raise ValueError("模组战斗快照的角色或普通装备范围不匹配")
    return Equipment(module_id, level)


def bind_battle(source):
    from terralocal.server.domain import battle_templates

    battle_templates.bind(source)
    if any("uniequipId" in row for row in source.squad_snapshot):
        source.native_context = {**(source.native_context or {}), KEY: {
            "policy": TEMPLATE_POLICY if any(battle_templates.has_form(row) for row in source.squad_snapshot) else POLICY,
            "hash": fingerprint(source.squad_snapshot)}}


def validate_battle(data, source):
    from terralocal.server.domain import battle_templates

    battle_templates.validate(data, source)
    context, squad = source.native_context, source.squad_snapshot
    marker = context.get(KEY) if isinstance(context, dict) else None
    has_fields = isinstance(squad, list) and any(
        isinstance(row, dict) and {"uniequipId", "uniequipLevel"} & row.keys() for row in squad)
    if marker is None and not has_fields:
        return  # Older starts retain their original proof and field shape.
    if not isinstance(squad, list) or not 1 <= len(squad) <= 12:
        raise ValueError("模组战斗阵容无效")
    choices = [from_snapshot(data, row) for row in squad]
    # Crisis already binds this exact squad and capture in its full start hash.
    crisis = isinstance(context, dict) and context.get("formation_mode") == "CRISIS_V2"
    if not crisis:
        if (not any(choice.id for choice in choices) or type(marker) is not dict
                or marker.get("policy") not in (LEGACY_POLICY, POLICY, TEMPLATE_POLICY)
                or marker != {"policy": marker["policy"], "hash": fingerprint(squad)}):
            raise ValueError("模组战斗快照与开战绑定不匹配")
        if any(battle_templates.has_form(row) for row in squad) != (marker["policy"] == TEMPLATE_POLICY):
            raise ValueError("形态模组快照必须使用独立版本")
        if marker["policy"] == LEGACY_POLICY and any(
                choice.id and data.modules.modules[choice.id].category == "INITIAL" for choice in choices):
            raise ValueError("旧高级模组快照版本不包含初始装备")


def require_battle(data, source):
    try:
        validate_battle(data, source)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DomainError("INVALID_BATTLE_EQUIPMENT", "模组战斗记录无法核对，请保留存档", 503) from exc


def preflight(db, data):
    """Existing readonly connection, before migration/WAL or any save writes."""
    from types import SimpleNamespace

    operators = {row["id"]: row for row in db.execute("SELECT * FROM operators")}
    owned = {}
    for row in db.execute("SELECT * FROM operator_modules"):
        owned.setdefault(row["operator_id"], {})[row["module_id"]] = {
            "locked": not bool(row["unlocked"]), "level": row["level"]}

    def check(operator_id, module_id, account_id, template_id=None):
        if module_id in (None, ""):
            return
        op = operators.get(operator_id)
        if op is None or op["account_id"] != account_id:
            raise ValueError("编队模组干员不属于当前账号")
        validate_reference(data, op["char_id"], module_id, owned.get(operator_id, {}),
                           template_id=None if template_id in (None, op["char_id"]) else template_id)

    for op in operators.values():
        check(op["id"], op["current_module"], op["account_id"])
    for row in db.execute("SELECT account_id,operator_id,module_id FROM squad_slots"):
        check(row["operator_id"], row["module_id"], row["account_id"])
    columns = {row[1] for row in db.execute("PRAGMA table_info(battle_sessions)")}
    if "native_context" not in columns:
        from terralocal.server.persistence.migrations import NATIVE_BATTLE_REVISION, revision_at_least

        versions = [row[0] for row in db.execute("SELECT version_num FROM alembic_version")]
        if (any(revision_at_least(version, NATIVE_BATTLE_REVISION) for version in versions)
                or db.execute("SELECT 1 FROM battle_sessions WHERE squad_snapshot LIKE '%\"uniequip%' LIMIT 1").fetchone()):
            raise ValueError("模组历史缺少必需的开战上下文列")
        return  # The pre-0007 migration adds context, without fabricating one.
    for row in db.execute("SELECT account_id,squad_snapshot,native_context FROM battle_sessions "
            "WHERE native_context LIKE '%\"equipment_snapshot\"%' OR squad_snapshot LIKE '%\"uniequip%'"):
        squad, context = json.loads(row["squad_snapshot"]), json.loads(row["native_context"])
        source = SimpleNamespace(squad_snapshot=squad, native_context=context)
        validate_battle(data, source)
        for member in squad:
            choice = from_snapshot(data, member)
            if choice.id:
                check(member["charInstId"], choice.id, row["account_id"], member.get("tmplId"))
                if owned[member["charInstId"]][choice.id]["level"] < choice.level:
                    raise ValueError("历史模组等级高于已拥有等级")
