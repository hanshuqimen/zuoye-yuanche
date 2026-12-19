"""Guide allocation and positively implemented sources; other sources stay pending."""
from collections import Counter, defaultdict

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import upgrade_char_rule
from terralocal.server.persistence import models as m

EVENTS = {"OperatorSkillLeveled", "SquadRenamed", "RecruitCompleted", "SocialShopPurchased", "SocialCreditReceived"}


def configured(data):
    return getattr(data, "guide_mission_catalog", None) if data else None


def active(ctx, completed=None):
    source = configured(ctx.data)
    if source is None:
        return set()
    if completed is None:
        from terralocal.server.domain.mission_groups import history

        completed = history(ctx)
    stages, result = {r.stage_id: r for r in ctx.rows(m.StageProgress)}, set()
    for ident, group in source.groups.items():
        previous = group.get("preMissionGroup")
        if previous is not None and previous not in completed:
            continue
        if previous is not None and completed[previous].claimed_at > ctx.now:
            continue
        gate = source.gates[ident]
        if gate is not None and (gate[0] not in stages or stages[gate[0]].stars < gate[1]):
            continue
        result.add(ident)
    return result


def _state(ctx, parsed, definition, operators, formations):
    template, params = parsed["template"], parsed["params"]
    if template == "UpgradePlayer":
        return ctx.profile.level
    if template == "UpgradeSkill" and params[0] == "1":
        return max((op.skill_level for op in operators.values()), default=0)
    if template == "EvolveChar":
        return sum(op.evolve_phase >= int(params[2]) for op in operators.values())
    if template == "BoostPotential":
        return sum(op.potential + 1 >= int(params[2]) for op in operators.values())
    if template == "UpgradeChar":
        rule = upgrade_char_rule(definition)
        if rule["mode"] == 1:
            return sum(op.evolve_phase > rule["phase"] or op.evolve_phase == rule["phase"] and op.level >= rule["level"]
                       for op in operators.values())
    if template == "SquadFormation":
        # The positive scope is regular owned slots; selected alternate-form
        # profession qualification remains unverified and is not inferred.
        for slots in formations.values():
            roles, seen = Counter(), set()
            for slot in slots:
                if slot.template_state is not None or slot.operator_id not in operators or slot.operator_id in seen:
                    continue
                seen.add(slot.operator_id)
                roles[ctx.data.character(operators[slot.operator_id].char_id).get("profession")] += 1
            if all(roles[p] >= parsed["count_per_profession"] for p in parsed["professions"]):
                return 1
        return 0
    return None


def reconcile(ctx):
    source = configured(ctx.data)
    if source is None:
        return False
    eligible = active(ctx)
    table = ctx.data.table("mission_table")
    saved = {r.mission_id: r for r in ctx.rows(m.MissionProgress) if r.period == "permanent"}
    operators = {r.id: r for r in ctx.rows(m.Operator)}
    formations = defaultdict(list)
    for slot in ctx.rows(m.SquadSlot):
        formations[slot.squad_id].append(slot)
    changed = False
    for ident, parsed in source.rules.items():
        definition = table["missions"][ident]
        if definition["missionGroup"] not in eligible:
            continue
        row = saved.get(ident)
        if row is None:
            row = m.MissionProgress(account_id=ctx.account_id, mission_id=ident, period="permanent", progress=0, claimed=False)
            ctx.session.add(row)
            saved[ident] = row
            changed = True
        if type(row.progress) is not int or not 0 <= row.progress <= 2_000_000_000:
            raise DomainError("INVALID_MISSION_PROGRESS", "见习任务保存中的进度无效", 503)
        if row.claimed:
            continue
        required = definition.get("preMissionIds") or []
        if any(p not in saved or not saved[p].claimed for p in required):
            continue
        value = _state(ctx, parsed, definition, operators, formations)
        if value is not None and value > row.progress:
            row.progress = value
            changed = True
    ctx.session.flush()
    return changed


def record(ctx, event):
    source = configured(ctx.data)
    if source is None or event.event_type not in EVENTS | {"BattleFinished", "StoryStageFinished"}:
        return
    reconcile(ctx)
    if event.event_type not in EVENTS:
        return  # Existing battle subscribers update eligible GUIDE rows once.
    from terralocal.server.domain.missions import _group, _prerequisites

    table = ctx.data.table("mission_table")
    saved = {r.mission_id: r for r in ctx.rows(m.MissionProgress) if r.period == "permanent" and not r.claimed}
    for ident, parsed in source.rules.items():
        if ident not in saved:
            continue
        definition = table["missions"][ident]
        try:
            _prerequisites(ctx, table, definition, _group(table, definition))
        except DomainError as error:
            if error.code == "MISSION_LOCKED":
                continue
            raise
        template, params, amount = parsed["template"], parsed["params"], 0
        if event.event_type == "OperatorSkillLeveled" and template == "UpgradeSkill" and params[0] == "0":
            amount = 1
        elif event.event_type == "SquadRenamed" and template == "ChangeSquadName":
            amount = 1
        elif event.event_type == "RecruitCompleted" and template == "NormalGacha":
            amount = 1
        elif event.event_type == "SocialShopPurchased" and template == "BuyShopItem" and params[0] == "1":
            amount = 1
        elif event.event_type == "SocialCreditReceived" and template == "ReceiveSocialPoint":
            amount = event.payload.get("amount")
            if type(amount) is not int or not 1 <= amount <= 2_000_000_000:
                raise DomainError("GUIDE_CREDIT_SOURCE", "见习信用任务缺少有效收取数量", 503)
        if amount:
            saved[ident].progress = min(2_000_000_000, saved[ident].progress + amount)
