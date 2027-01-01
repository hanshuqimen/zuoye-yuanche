"""Derive permanent roster predicates from owned state, never from a client count."""
from sqlalchemy import select

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.roster_missions import rule
from terralocal.server.persistence import models as m


def _integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise DomainError("MISSION_ROSTER_STATE", "干员任务所需的保存状态无效，请保留原存档", 503)
    return value


def value(ctx, definition, *, operators=None, auxiliary=None):
    parsed = rule(definition)
    owned = {op.id: op for op in ctx.rows(m.Operator)} if operators is None else operators
    auxiliary = {} if auxiliary is None else auxiliary
    template = parsed["template"]
    if template == "UpgradePlayer":
        return _integer(ctx.profile.level, 1, ctx.data.constants["maxPlayerLevel"])
    if template == "SetAssistCharList":
        if "support" not in auxiliary:
            from terralocal.server.domain.friend_assists import snapshot

            snapshot = snapshot(ctx)
            auxiliary["support"] = None if snapshot is None else sum(row is not None for row in snapshot["assistCharList"])
        return auxiliary["support"]
    if template == "UpgradeSpecialization":
        if "mastery" not in auxiliary:
            from terralocal.server.domain.operators import check_condition

            allowed = {op.id: {} for op in owned.values()}
            for op in owned.values():
                for skill in ctx.data.character(op.char_id)["skills"]:
                    allowed[op.id].setdefault(skill["skillId"], []).append(skill)
            for row in ctx.session.scalars(select(m.OperatorTemplate).where(m.OperatorTemplate.operator_id.in_(list(owned)))):
                op = owned[row.operator_id]
                for skill in ctx.data.character_template(op.char_id, row.template_id)["skills"]:
                    allowed[op.id].setdefault(skill["skillId"], []).append(skill)
            ranks = []
            for row in ctx.session.scalars(select(m.OperatorSkill).where(m.OperatorSkill.operator_id.in_(list(owned)))):
                rank = _integer(row.mastery, 0, 3)
                if row.skill_id not in allowed[row.operator_id]:
                    raise DomainError("MISSION_ROSTER_STATE", "专精任务引用非当前干员的技能", 503)
                choices = allowed[row.operator_id][row.skill_id]
                if rank and not any(rank <= len(skill.get("levelUpCostCond") or [])
                        and check_condition(owned[row.operator_id], skill["levelUpCostCond"][rank - 1]["unlockCond"])
                        for skill in choices):
                    raise DomainError("MISSION_ROSTER_STATE", "专精记录不满足当前技能的等级或解锁条件", 503)
                ranks.append(rank)
            auxiliary["mastery"] = max(ranks, default=0)
        return auxiliary["mastery"]
    if template == "UpgradeSkill":
        return max((_integer(op.skill_level, 1, min(7, len(ctx.data.character(op.char_id)["allSkillLvlup"]) + 1))
                    for op in owned.values()), default=0)
    qualified = 0
    for op in owned.values():
        character = ctx.data.character(op.char_id)
        if template in {"HasChar", "UpgradeChar", "EvolveChar"}:
            phase = _integer(op.evolve_phase, 0, len(character["phases"]) - 1)
            level = _integer(op.level, 1, character["phases"][phase]["maxLevel"])
            if template == "EvolveChar":
                matched = phase >= parsed["threshold"]
            else:
                matched = phase > parsed["phase"] or phase == parsed["phase"] and level >= parsed["level"]
                if template == "HasChar":
                    if parsed["rarity"] is not None:
                        matched = matched and ctx.data.rarity(character) + 1 == parsed["rarity"]
                    if parsed["profession"] is not None:
                        # Positive scope is base-form ownership. Alternate-form
                        # profession attribution needs an independent contract.
                        matched = matched and op.current_template is None and character.get("profession") == parsed["profession"]
        elif template == "BoostPotential":
            matched = _integer(op.potential, 0, character["maxPotentialLevel"]) + 1 >= parsed["threshold"]
        elif template == "CharIntimacy":
            curve = ctx.data.favor_curve
            points = _integer(op.trust, 0, curve.maximum)
            matched = curve.percent_at(points) >= parsed["percent"]
        else:
            raise DomainError("MISSION_TEMPLATE_UNSUPPORTED", "此干员任务缺少已实现的状态来源", 501)
        qualified += int(matched)
    return qualified


def reconcile(ctx):
    source = getattr(ctx.data, "roster_mission_catalog", None)
    if source is None or not source.rules:
        return False
    from terralocal.server.domain.missions import _group, _prerequisites

    table = ctx.data.table("mission_table")
    owned = {op.id: op for op in ctx.rows(m.Operator)}
    saved = {r.mission_id: r for r in ctx.rows(m.MissionProgress) if r.period == "permanent"}
    auxiliary, changed = {}, False
    for ident in source.rules:
        definition = table["missions"][ident]
        try:
            _prerequisites(ctx, table, definition, _group(table, definition), permanent=saved)
        except DomainError as error:
            if error.code == "MISSION_LOCKED":
                continue
            raise
        row = saved.get(ident)
        if row is None:
            row = m.MissionProgress(account_id=ctx.account_id, mission_id=ident, period="permanent", progress=0, claimed=False)
            ctx.session.add(row)
            saved[ident] = row
            changed = True
        _integer(row.progress, 0, 2_000_000_000)
        if row.claimed:
            continue
        observed = value(ctx, definition, operators=owned, auxiliary=auxiliary)
        if observed is not None and observed > row.progress:
            row.progress = observed
            changed = True
    ctx.session.flush()
    return changed
