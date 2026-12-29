"""Guide allocation and positively implemented sources; other sources stay pending."""
from collections import Counter, defaultdict

from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

EVENTS = {"OperatorSkillLeveled", "SquadRenamed", "RecruitCompleted", "SocialShopPurchased", "SocialCreditReceived",
          "SkillMasteryCompleted", "BuildingMeetingExchangeStarted", "BuildingVisited", "BuildingClueSent"}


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


def _state(ctx, parsed, definition, operators, formations, auxiliary):
    from terralocal.server.domain.mission_roster import value
    from terralocal.server.gamedata.roster_missions import applies

    if applies(definition):
        return value(ctx, definition, operators=operators, auxiliary=auxiliary)
    template = parsed["template"]
    if template == "HasRoom":
        from terralocal.server.domain.room_missions import value as room_value

        return room_value(ctx, definition, auxiliary=auxiliary)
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
    changed, auxiliary = False, {}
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
        observed = _state(ctx, parsed, definition, operators, formations, auxiliary)
        if observed is not None and observed > row.progress:
            row.progress = observed
            changed = True
    ctx.session.flush()
    return changed


def record(ctx, event):
    source = configured(ctx.data)
    if source is None or event.event_type not in EVENTS | {"BattleFinished", "StoryStageFinished"}:
        return
    if event.event_type == "BuildingMeetingExchangeStarted":
        from terralocal.server.domain.building_meeting_exchange import require_start_event

        require_start_event(ctx, event)
    if event.event_type == 'BuildingClueSent':
        from terralocal.server.domain.building_clue_gifts import require_send_event

        require_send_event(ctx, event)
    if event.event_type == "BuildingVisited":
        from terralocal.server.domain.building_visits import require_event

        if event.account_id != ctx.account_id or event.occurred_at != ctx.now:
            raise DomainError('BUILDING_VISIT_MISSION_SOURCE_INVALID', '访问任务的账号或时刻不匹配', 503)
        require_event(ctx.data, event, ctx.session.get)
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
        elif event.event_type == "SkillMasteryCompleted" and template == "UpgradeSpecialization" and params[0] == "0":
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
        elif event.event_type == "BuildingMeetingExchangeStarted" and template == "StartInfoShare":
            amount = 1
        elif event.event_type == 'BuildingClueSent' and template == 'SendClue':
            amount = 1
        elif event.event_type == "BuildingVisited" and template == "VisitBuilding":
            amount = 1
        if amount:
            saved[ident].progress = min(2_000_000_000, saved[ident].progress + amount)
