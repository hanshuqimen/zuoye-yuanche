from __future__ import annotations

from sqlalchemy import delete

from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operator_level_cost import cost as level_cost
from terralocal.server.gamedata.repository import GameData
from terralocal.server.persistence import models as m


def check_condition(op, cond) -> bool:
    phase = cond.get("phase", 0)
    phase = int(phase.removeprefix("PHASE_")) if isinstance(phase, str) else phase
    return op.evolve_phase >= phase and (op.evolve_phase > phase or op.level >= cond.get("level", 1))


def upgrade(ctx: Context, operator_id: int, materials: list[dict]) -> dict:
    op = ctx.operator(operator_id)
    definition = ctx.data.character(op.char_id)
    maximum = definition["phases"][op.evolve_phase]["maxLevel"]
    if op.level >= maximum:
        raise DomainError("MAX_LEVEL", "当前精英阶段已达到最高等级")
    exp_items = ctx.data.table("item_table")["expItems"]
    gained = 0
    for entry in materials:
        if entry["id"] not in exp_items or entry["count"] <= 0:
            raise DomainError("INVALID_EXP_ITEM", "只能使用有效的作战记录")
        gained += exp_items[entry["id"]]["gainExp"] * entry["count"]
    if gained <= 0:
        raise DomainError("INVALID_EXP_ITEM", "请选择作战记录")
    exp_map = ctx.data.constants["characterExpMap"][op.evolve_phase]
    cost_map = ctx.data.constants["characterUpgradeCostMap"][op.evolve_phase]
    level, exp, remaining = op.level, op.exp, gained
    while remaining and level < maximum:
        need = exp_map[level - 1]
        used = min(need - exp, remaining)
        exp += used
        remaining -= used
        if exp >= need:
            exp -= need
            level += 1
    if remaining:
        raise DomainError("EXP_OVERFLOW", "所选作战记录会超出最高等级")
    gold = level_cost(exp_map, cost_map, op.level, op.exp, level, exp)
    ctx.consume([*materials, {"id": "4001", "count": gold}])
    op.level, op.exp = level, exp
    ctx.emit("OperatorLeveled", operator_id=op.id)
    return {"level": level, "exp": exp, "cost": gold}


def evolve(ctx: Context, operator_id: int) -> dict:
    op = ctx.operator(operator_id)
    definition = ctx.data.character(op.char_id)
    next_phase = op.evolve_phase + 1
    if next_phase >= len(definition["phases"]):
        raise DomainError("MAX_EVOLVE", "干员已达到最高精英阶段")
    if op.level != definition["phases"][op.evolve_phase]["maxLevel"]:
        raise DomainError("LEVEL_REQUIRED", "需要达到当前阶段最高等级")
    costs = list(definition["phases"][next_phase].get("evolveCost") or [])
    gold = ctx.data.constants["evolveGoldCost"][GameData.rarity(definition)][next_phase - 1]
    ctx.consume([*costs, {"id": "4001", "count": gold}])
    op.evolve_phase, op.level, op.exp = next_phase, 1, 0
    ctx.emit("OperatorEvolved", operator_id=op.id)
    return {"evolvePhase": next_phase}


def skill_level(ctx: Context, operator_id: int) -> dict:
    op = ctx.operator(operator_id)
    upgrades = ctx.data.character(op.char_id)["allSkillLvlup"]
    if op.skill_level > len(upgrades):
        raise DomainError("MAX_SKILL", "技能已达到最高通用等级")
    definition = upgrades[op.skill_level - 1]
    if not check_condition(op, definition["unlockCond"]):
        raise DomainError("SKILL_CONDITION", "技能升级条件未满足")
    ctx.consume(definition["lvlUpCost"])
    op.skill_level += 1
    if getattr(ctx.data, "guide_mission_catalog", None) is not None:
        ctx.emit("OperatorSkillLeveled", operator_id=op.id, level=op.skill_level)
    return {"mainSkillLvl": op.skill_level}


def formation(ctx: Context, squad_id: str, slots: list[dict | None], name: str | None = None,
              *, change_skill: bool = False, native_templates: bool = False) -> dict:
    squad = ctx.session.get(m.Squad, (ctx.account_id, squad_id))
    if squad is None or len(slots) > 12:
        raise DomainError("INVALID_SQUAD", "编队不存在或超过 12 个槽位")
    checked, selected_skills, selected_templates, seen = [], [], [], set()
    previous = {row.slot: row for row in ctx.rows(m.SquadSlot) if row.squad_id == squad_id}
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        op = ctx.operator(slot["charInstId"])
        from terralocal.server.domain.module_equipment import resolve

        if op.id in seen:
            raise DomainError("DUPLICATE_OPERATOR", "同一干员不能重复编入队伍")
        seen.add(op.id)
        if slot.get("currentTmpl") is not None:
            from terralocal.server.domain import squad_templates

            if not native_templates:
                raise DomainError("TEMPLATE_FORMATION_REQUIRES_NATIVE_FLOW", "形态编队需要原版槽位协议", 501)
            selection = squad_templates.prepare(ctx, op, slot)
            base = selection.entries.get(op.char_id)
            old = previous.get(index)
            old = old if old is not None and old.operator_id == op.id else None
            root_skill = base.skill_index if base else old.skill_index if old else op.default_skill
            root_module = base.module_id if base else old.module_id if old else op.current_module
            checked.append(m.SquadSlot(account_id=ctx.account_id, squad_id=squad_id, slot=index,
                operator_id=op.id, skill_index=root_skill, module_id=root_module, template_state=selection.state(ctx.data)))
            if change_skill:
                selected_templates.append((op, selection))
            continue
        equipment = resolve(ctx, op, slot.get("currentEquip"))
        skill_index = slot.get("skillIndex", 0)
        skills = ctx.data.character(op.char_id)["skills"]
        if skills and (skill_index not in range(len(skills)) or
                       not check_condition(op, skills[skill_index]["unlockCond"])):
            raise DomainError("SKILL_LOCKED", "所选技能尚未解锁")
        if not skills and skill_index not in {0, -1}:
            raise DomainError("INVALID_SKILL", "该干员没有主动技能")
        if change_skill:
            selected_skills.append((op, skill_index))
        checked.append(m.SquadSlot(account_id=ctx.account_id, squad_id=squad_id, slot=index,
                                    operator_id=op.id, skill_index=skill_index, module_id=equipment.id))
    ctx.session.execute(delete(m.SquadSlot).where(m.SquadSlot.account_id == ctx.account_id,
                                                 m.SquadSlot.squad_id == squad_id))
    ctx.session.add_all(checked)
    for op, skill_index in selected_skills:
        op.default_skill = skill_index
    for op, selection in selected_templates:
        squad_templates.selected_default(ctx, op, selection)
    if any(row.template_state is not None for row in [*previous.values(), *checked]):
        from terralocal.server.domain import squad_templates
        from terralocal.server.gamedata.repository import fingerprint

        def state(row):
            return [row.slot, row.operator_id, row.skill_index, row.module_id, row.template_state]

        before = [state(row) for _, row in sorted(previous.items())]
        after = [state(row) for row in checked]
        if before != after:
            ctx.emit("SquadTemplateFormationSaved", squad_id=squad_id, policy=squad_templates.POLICY,
                     gamedata_hash=ctx.data.manifest["hash"], formation_hash=fingerprint(after))
    if name is not None:
        if not name.strip() or len(name) > 32:
            raise DomainError("INVALID_SQUAD_NAME", "编队名称长度必须为 1 至 32 字")
        changed = squad.name != name
        squad.name = name
        if changed and getattr(ctx.data, "guide_mission_catalog", None) is not None:
            ctx.emit("SquadRenamed", squad_id=squad_id)
    return {"squadId": squad_id}
