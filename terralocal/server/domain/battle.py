from __future__ import annotations

import math
import re
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from terralocal.server.domain import battle_environments, battle_rules
from terralocal.server.domain.battle_usage import BattleUsage, restore_usage
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operator_limits import maximum_trust
from terralocal.server.domain.sessions import battle_binding
from terralocal.server.domain.stage_access import StageAccess, battle_definition
from terralocal.server.gamedata.conditions import required_stars
from terralocal.server.gamedata.difficulty_groups import resolve as environment_group
from terralocal.server.gamedata.drops import require_stage_binding, select_rewards
from terralocal.server.gamedata.ordinary_stages import (
    ordinary_mode,
    protection_active,
    protection_ranges,
    shared_sub_mode,
)
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.stage_start import requirements
from terralocal.server.gamedata.training import shared_predefined_mode, training_rule
from terralocal.server.gamedata.zero_cost_stages import rule as zero_cost_rule
from terralocal.server.persistence import models as m

NATIVE_CODEC_VERSION = "cn-android-2.7.71-battle-v1"
RECOVERY_POLICY = "native-battle-session-recovery-v1"


def _stage_reward_rule(ctx, stage_id, definition, drop_rules, *, predefined=False):
    if predefined:
        return training_rule(ctx.data, stage_id, definition=definition)
    return drop_rules[stage_id] if stage_id in drop_rules else zero_cost_rule(ctx.data, definition)


@dataclass(frozen=True)
class BattleMember:
    operator_id: int
    skill_index: int
    module_id: str | None = None
    module_level: int | None = None
    slot: int | None = None
    template_id: str | None = None


def member_snapshot(ctx, member):
    from terralocal.server.domain import battle_templates, squad_templates
    from terralocal.server.domain.module_equipment import resolve

    op = ctx.operator(member.operator_id)
    template, skill, module_id = getattr(member, "template_id", None), member.skill_index, member.module_id
    if getattr(member, "template_state", None) is not None:
        selected = squad_templates.read(ctx, member)
        template, skill, module_id = selected.current, selected.entries[selected.current].skill_index, selected.entries[selected.current].module_id
    equipment = resolve(ctx, op, module_id, level=getattr(member, "module_level", None), template_id=template)
    value = {"charInstId": op.id, "skillIndex": skill,
            "charId": op.char_id, "level": op.level, "evolvePhase": op.evolve_phase,
            **equipment.snapshot()}
    if template is not None:
        value.update(battle_templates.snapshot(ctx, op, template, skill))
        battle_templates.verify_member(ctx.data, value)
    return value


def unlocked(ctx: Context, stage_id: str, *, progress: dict | None = None, access: StageAccess | None = None) -> bool:
    access = StageAccess(ctx) if access is None else access
    selected = access.select(stage_id)
    if selected is None:
        return False
    definition = selected.data

    def saved(key):
        return (ctx.session.get(m.StageProgress, (ctx.account_id, key))
                if progress is None else progress.get(key))

    current = saved(stage_id)
    if current and current.unlocked:
        return True
    zone_id = definition.get("zoneId")
    if zone_id and "zone_table" in ctx.data.manifest["tables"]:
        chapters = ctx.data.table("zone_table").get("mainlineAdditionInfo", {})
        chapter = chapters.get(zone_id)
        if chapter:
            if chapter.get("zoneOpenTime", -1) > access.at:
                return False
            previous = chapter.get("preposedZoneId")
            if previous:
                if previous not in chapters or not chapters[previous].get("endStageId"):
                    raise DomainError("GAMEDATA_INVALID", "主线章节前置定义不完整", 503)
                last_stage = chapters[previous]["endStageId"]
                row = saved(last_stage)
                if row is None or row.stars < 1:
                    return False
    return all((row := saved(cond["stageId"]))
               and row.stars >= required_stars(cond.get("completeState", "PASS"))
               for cond in definition.get("unlockCondition") or [])


def start(ctx: Context, stage_id: str, squad_id: str | None, practice: bool = False,
          *, predefined: bool = False, replay_members: tuple[BattleMember, ...] | None = None,
          saved_members: tuple[BattleMember, ...] | None = None, retro: bool = False,
          environment: dict | None = None) -> dict:
    from terralocal.server.domain.rogue_battle import ensure_no_active

    ensure_no_active(ctx)
    if retro and not battle_rules.available(ctx.data):
        raise DomainError("RETRO_BATTLE_UNSUPPORTED", "当前版本尚未验证归档战斗规则", 501)
    definition = battle_definition(ctx, stage_id, allow_retro=retro)
    if definition.get("stageType") == "CAMPAIGN":
        raise DomainError("CAMPAIGN_BATTLE_UNSUPPORTED", "剿灭战斗需使用独立结算流程，当前未扣除理智", 501)
    if definition["isStoryOnly"]:
        raise DomainError("STORY_STAGE", "剧情关不能创建战斗")
    if not unlocked(ctx, stage_id):
        raise DomainError("STAGE_LOCKED", "尚未满足关卡解锁条件")
    if ctx.session.scalar(select(m.BattleSession.id).where(
        m.BattleSession.account_id == ctx.account_id, m.BattleSession.state == "STARTED")):
        raise DomainError("ACTIVE_BATTLE", "已有未结算战斗，请结算或放弃", 409)
    if practice and not definition["canPractice"]:
        raise DomainError("PRACTICE_UNAVAILABLE", "此关卡不允许演习")
    if predefined:
        training_rule(ctx.data, stage_id, definition=definition)
        if squad_id is not None or replay_members is not None or saved_members is not None:
            raise DomainError("PREDEFINED_SQUAD_CONFLICT", "固定阵容关卡不能使用玩家编队", 409)
        slots = []
    else:
        if definition.get("isPredefined") or definition.get("isHardPredefined"):
            raise DomainError("PREDEFINED_FORMATION_REQUIRED", "固定阵容关卡不能使用普通战斗流程", 501)
        if saved_members is not None:
            if replay_members is not None or squad_id is None:
                raise DomainError("SQUAD_CONFLICT", "保存编队不能混用代理阵容", 409)
            slots = saved_members
        elif replay_members is not None:
            if practice or squad_id is not None:
                raise DomainError("REPLAY_SQUAD_CONFLICT", "代理阵容不能混用演习或保存编队", 409)
            slots = replay_members
        else:
            slots = sorted([s for s in ctx.rows(m.SquadSlot) if s.squad_id == squad_id], key=lambda s: s.slot)
    if not predefined and not slots:
        raise DomainError("EMPTY_SQUAD", "请选择有干员的编队")
    required = requirements(ctx.data, stage_id)
    progress = ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))
    if required and not (required["first_pass_only"] and progress is not None and progress.stars > 0):
        # Required-owned-operator admission remains separate from borrowing.
        # A support copy never substitutes for the saved owned formation.
        operators = [ctx.operator(slot.operator_id) for slot in slots]
        if any(not any(op.char_id == cid and op.evolve_phase >= phase for op in operators)
               for cid, phase in required["operators"].items()):
            raise DomainError("STAGE_REQUIRED_OPERATOR", "编队未满足关卡要求的干员及精英阶段")
    snapshot = [member_snapshot(ctx, slot) for slot in slots]
    sanity = ctx.sanity()
    cost = 0 if practice else definition["apCost"]
    if environment is not None:
        if practice or retro:
            raise DomainError("BATTLE_MODE_CONFLICT", "环境兼容记录不能用于演习或归档", 409)
        cost += battle_environments.validate(ctx.data, definition, environment)
    if cost < 0:
        raise DomainError("UNSUPPORTED_STAGE_COST", "此关卡使用的特殊资源尚未实现", 501)
    if sanity.current < cost:
        raise DomainError("INSUFFICIENT_SANITY", "理智不足")
    if sanity.current >= sanity.maximum:
        sanity.last_recovery_at = ctx.now
    sanity.current -= cost
    battle = m.BattleSession(id=str(uuid.uuid4()), account_id=ctx.account_id, stage_id=stage_id,
                             state="STARTED", sanity_cost=cost, practice=practice, started_at=ctx.now,
                             seed=secrets.randbelow(2**31), squad_snapshot=snapshot)
    from terralocal.server.domain.module_equipment import bind_battle

    bind_battle(battle)
    ctx.session.add(battle)
    progress = ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))
    if progress is None:
        progress = m.StageProgress(account_id=ctx.account_id, stage_id=stage_id, unlocked=True, start_count=0)
        ctx.session.add(progress)
    battle_rules.bind(ctx, battle, environment=environment)
    modern = battle.native_context is not None and battle_rules.KEY in battle.native_context
    if not (modern and practice):
        progress.start_count += 1
    return {"battleId": battle.id,
            "apFailReturn": battle.sanity_cost if modern else definition["apFailReturn"],
            "inApProtectPeriod": False, "isApProtect": 0, "notifyPowerScoreNotEnoughIfFailed": False}


def native_start(ctx: Context, stage_id: str, squad_id: str | None, slots: list[dict | None] | None,
                 *, drop_rules: dict, replay: bool = False, practice: bool = False, retro: bool = False,
                 pry: int = 0, assist_friend: dict | None = None) -> dict:
    modern = battle_rules.available(ctx.data)
    if practice and not modern:
        raise DomainError("BATTLE_MODE_UNSUPPORTED", "当前兼容版本尚未验证无限演习", 501)
    if practice and replay:
        raise DomainError("REPLAY_SQUAD_CONFLICT", "演习不能使用代理作战", 409)
    if retro and not modern:
        raise DomainError("BATTLE_MODE_UNSUPPORTED", "当前版本尚未验证归档战斗", 501)
    selected = StageAccess(ctx).select(stage_id, required=True)
    if modern and retro != (selected.source == "retro_table"):
        raise DomainError("BATTLE_MODE_CONFLICT", "归档标记与当前关卡定义不一致", 409)
    definition = battle_definition(ctx, stage_id, allow_retro=retro)
    predefined = bool(definition.get("isPredefined"))
    if assist_friend is not None and (replay or predefined):
        raise DomainError("BATTLE_ASSIST_MODE_CONFLICT", "普通借用助战不能与代理或固定阵容组合", 409)
    table = ctx.data.table("stage_table")
    archive_mode = (retro and definition.get("stageType") in {"MAIN", "SUB", "ACTIVITY"}
                    and definition.get("difficulty") == "NORMAL" and definition.get("diffGroup") == "NONE"
                    and not predefined)
    shared_fixed = not retro and shared_predefined_mode(ctx.data, definition)
    base_mode = not retro and (ordinary_mode(definition, table.get("diffGroupTable"), ctx.data.stages)
                              or shared_sub_mode(ctx.data, definition) or zero_cost_rule(ctx.data, definition) is not None
                              or environment_group(ctx.data, definition) is not None)
    if (not (archive_mode or shared_fixed or base_mode)
            or definition.get("isHardPredefined")
            or definition.get("isStagePatch")):
        raise DomainError("NATIVE_STAGE_UNSUPPORTED", "此关卡类型尚未完成游戏端适配", 501)
    ranges = protection_ranges(definition, table.get("apProtectZoneInfo", {}))
    if not modern and (definition.get("apProtectTimes", 0) != 0 or ranges is None
                       or protection_active(ranges, ctx.now)):
        raise DomainError("AP_PROTECTION_UNSUPPORTED", "此关卡的理智保护规则尚未实现", 501)
    rule = ({"kind": "practice-no-awards-v1", "stage_hash": fingerprint(definition)} if practice
            else _stage_reward_rule(ctx, stage_id, definition, drop_rules, predefined=predefined))
    if rule is None:
        raise DomainError("DROP_RULE_MISSING", "此关卡尚未准备掉落规则，未扣除理智", 503)
    if not practice and not predefined:
        require_stage_binding(rule, ctx.data, definition, selected.source)
        if environment_group(ctx.data, definition) is not None and definition["diffGroup"] == "EASY":
            battle_environments.reward_rule(ctx.data, definition, drop_rules)
    environment = battle_environments.prepare(ctx, definition, pry, drop_rules, practice=practice, retro=retro)
    if predefined:
        if replay or squad_id is not None or slots is not None:
            raise DomainError("PREDEFINED_SQUAD_CONFLICT", "固定阵容关卡不能提交玩家编队", 409)
    elif squad_id is None or slots is None:
        raise DomainError("MISSING_SQUAD", "普通关卡必须提交已保存的玩家编队")
    proxy = None
    if replay:
        from terralocal.server.domain.replays import proxy_formation

        proxy = proxy_formation(ctx, stage_id, squad_id, slots)
    _recover_previous_session(ctx, drop_rules)
    if predefined:
        result = start(ctx, stage_id, None, practice=practice, predefined=True, retro=retro)
    elif proxy is not None:
        result = start(ctx, stage_id, None, replay_members=proxy.members, retro=retro, environment=environment)
    else:
        result = _start_saved_squad(ctx, stage_id, squad_id, slots, practice=practice, retro=retro,
                                   environment=environment)
    login_time = ctx.profile.flags.get("loginTime", ctx.profile.last_online_at)
    if type(login_time) is not int or not 0 <= login_time <= 253_402_271_999:
        raise DomainError("INVALID_LOGIN_TIME", "存档中的登录时间无效", 503)
    get_session(ctx, result["battleId"]).native_context = {
        **(get_session(ctx, result["battleId"]).native_context or {}),
        "codec_version": battle_rules.ENV_CODEC if environment is not None else (
            battle_rules.CODEC if modern else NATIVE_CODEC_VERSION),
        "gamedata_hash": ctx.data.manifest["hash"],
        "login_time": login_time, "drop_rule_hash": fingerprint(rule),
        "formation_mode": "AUTO_BATTLE" if proxy else "CLIENT_PREDEFINED" if predefined else "PLAYER_SQUAD",
        "session_binding": battle_binding(ctx.local_session),
        "level_id": definition.get("levelId"),
        "replay_generation": ctx.session.get(m.StageProgress, (ctx.account_id, stage_id)).start_count}
    if proxy is not None:
        get_session(ctx, result["battleId"]).native_context = {
            **get_session(ctx, result["battleId"]).native_context,
            "replay_source_sha256": proxy.sha256, "replay_source_battle_id": proxy.battle_id}
    if assist_friend is not None:
        from terralocal.server.domain.ordinary_assists import bind as bind_assist

        bind_assist(ctx, get_session(ctx, result["battleId"]), assist_friend, len(slots))
        from terralocal.server.domain.social_credit import bind as bind_credit

        bind_credit(ctx, get_session(ctx, result["battleId"]))
    from terralocal.server.domain import (
        module_cumulative,
        module_damage,
        module_equipment,
        module_event_battles,
        module_event_missions,
        module_event_totals,
        module_missions,
        module_squad_missions,
    )

    module_equipment.bind_battle(get_session(ctx, result["battleId"]))

    if module_missions.available(ctx.data):
        source = get_session(ctx, result["battleId"])
        source.native_context = {**source.native_context,
                                 "module_mission_admission":module_missions.freeze(ctx, source),
                                 module_cumulative.KEY:module_cumulative.freeze(ctx, source),
                                 module_squad_missions.KEY:module_squad_missions.freeze(ctx, source),
                                 module_event_missions.KEY:module_event_missions.freeze(ctx, source),
                                 module_event_totals.KEY:module_event_totals.freeze(ctx, source),
                                 module_event_battles.KEY:module_event_battles.freeze(ctx, source),
                                 module_damage.KEY:module_damage.freeze(ctx, source)}
    from terralocal.server.domain.mainline_record_missions import bind as bind_record_mission

    bind_record_mission(ctx, get_session(ctx, result["battleId"]))
    # DefaultStartBattleResponse declares bool; AP protection above is excluded.
    return {**result, "isApProtect": False}


def _recover_previous_session(ctx: Context, drop_rules: dict) -> None:
    """Starting after a new login abandons an interrupted, older native battle.

    Login alone never discards a pending finish. Recovery and the replacement
    start share the caller's transaction, including any failed-start rollback.
    Frozen clocks and same-second logins cannot be distinguished by loginTime.
    """
    local = ctx.local_session
    if local is None or local.kind != "game" or local.account_id != ctx.account_id:
        raise DomainError("INVALID_SESSION", "请重新登录后开始战斗", 401)
    latest = ctx.session.scalar(select(m.LocalSession.id).where(
        m.LocalSession.account_id == ctx.account_id, m.LocalSession.kind == "game")
        .order_by(m.LocalSession.id.desc()).limit(1))
    if latest != local.id:
        raise DomainError("INVALID_SESSION", "此账号已重新登录，请刷新客户端", 401)
    active = ctx.session.scalars(select(m.BattleSession).where(
        m.BattleSession.account_id == ctx.account_id, m.BattleSession.state == "STARTED")).all()
    if not active:
        return
    if len(active) != 1:
        raise DomainError("INVALID_BATTLE_STATE", "存档存在多个未结算战斗，请检查存档", 503)
    previous = active[0]
    require_non_crisis(ctx, previous)
    if ctx.data.stage(previous.stage_id).get("stageType") == "CAMPAIGN":
        from terralocal.server.domain.campaign_battle import recover

        recover(ctx, previous)
        return
    context = native_context(ctx, previous.id)
    binding = context.get("session_binding")
    basis = "recorded-session-binding"
    if binding is None:
        # Pre-binding native versions retained the start receipt and its local
        # session row. No session cleanup exists in those versions. Recover
        # only an unambiguous, account-owned game session from that receipt.
        origins = set()
        receipts = ctx.session.scalars(select(m.Receipt).where(
            m.Receipt.account_id == ctx.account_id,
            m.Receipt.result["battleId"].as_string() == previous.id)).all()
        for receipt in receipts:
            match = re.fullmatch(r"session:([1-9][0-9]*):[0-9a-f]{64}", receipt.key)
            result = receipt.result
            if (match and receipt.created_at == previous.started_at and result.get("result") == 0
                    and "apFailReturn" in result and "isApProtect" in result):
                origins.add(int(match[1]))
        if len(origins) != 1:
            raise DomainError("BATTLE_RECOVERY_UNAVAILABLE", "旧战斗缺少确定的登录记录，未修改存档", 503)
        origin = ctx.session.get(m.LocalSession, origins.pop())
        if origin is None or origin.account_id != ctx.account_id or origin.kind != "game":
            raise DomainError("BATTLE_RECOVERY_UNAVAILABLE", "旧战斗的登录记录不可验证，未修改存档", 503)
        binding, basis = battle_binding(origin), "legacy-start-receipt"
    if not isinstance(binding, str) or not re.fullmatch(r"[0-9a-f]{64}", binding):
        raise DomainError("BATTLE_RECOVERY_UNAVAILABLE", "战斗的登录记录无效，未修改存档", 503)
    if binding == battle_binding(local):
        raise DomainError("ACTIVE_BATTLE", "已有未结算战斗，请结算或放弃", 409)
    native_finish(ctx, previous.id, previous.stage_id, complete_state=1, interrupted=True,
                  give_up=True, percent=0, kills=0, valid_kills=0, duration=0, drop_rules=drop_rules)
    previous.native_context = {**previous.native_context, "recovery": {
        "policy": RECOVERY_POLICY, "basis": basis, "reason": "new-game-session-start", "at": ctx.now}}
    ctx.emit("BattleRecovered", battle_id=previous.id, stage_id=previous.stage_id,
             policy=RECOVERY_POLICY, returned_sanity=previous.settlement["apFailReturn"])
    ctx.session.flush()


def _start_saved_squad(ctx, stage_id, squad_id, slots, *, practice=False, retro=False, environment=None):
    members = saved_squad(ctx, squad_id, slots)
    return start(ctx, stage_id, squad_id, practice=practice, saved_members=members, retro=retro,
                 environment=environment)


def saved_squad(ctx, squad_id, slots):
    """Validate a native formation without starting a particular battle mode."""
    from terralocal.server.domain.module_equipment import client_default_id, resolve
    from terralocal.server.domain.squad_templates import read as template_selection

    if ctx.session.get(m.Squad, (ctx.account_id, squad_id)) is None:
        raise DomainError("UNKNOWN_SQUAD", "编队不存在", 404)
    expected = [None] * 12
    for row in ctx.rows(m.SquadSlot):
        if row.squad_id == squad_id:
            expected[row.slot] = row
    actual = slots + [None] * (12 - len(slots))
    members = []
    for index, (saved, requested) in enumerate(zip(expected, actual, strict=True)):
        if saved is None and requested is None:
            continue
        if saved is None or requested is None or requested["charInstId"] != saved.operator_id:
            raise DomainError("SQUAD_CONFLICT", "战斗编队与已保存编队不一致，请重新保存", 409)
        op = ctx.operator(saved.operator_id)
        selected = template_selection(ctx, saved)
        if selected is not None:
            incoming = requested.get("tmpl")
            if (requested.get("currentTmpl") != selected.current or type(incoming) is not dict
                    or set(incoming) != set(selected.entries)):
                raise DomainError("SQUAD_CONFLICT", "战斗形态与保存编队不一致，请重新保存", 409)
            for template, choice in selected.entries.items():
                current = incoming[template]
                module_id = current.get("currentEquip") or None
                if (current["skillIndex"] != choice.skill_index or module_id != choice.module_id and not (
                        template == selected.current and choice.module_id is None and module_id
                        and module_id == client_default_id(ctx, op, template_id=template))):
                    raise DomainError("SQUAD_CONFLICT", "战斗形态技能或模组与保存编队不一致", 409)
            chosen = resolve(ctx, op, incoming[selected.current].get("currentEquip"), template_id=selected.current)
            members.append(BattleMember(op.id, selected.entries[selected.current].skill_index, chosen.id, chosen.level,
                                        index, selected.current))
            continue
        if requested.get("currentTmpl") is not None or requested.get("tmpl") is not None or requested["skillIndex"] != saved.skill_index:
            raise DomainError("SQUAD_CONFLICT", "战斗编队与已保存编队不一致，请重新保存", 409)
        module_id = requested.get("currentEquip") or None
        # The native edit model fills a missing selection from the player's
        # default. Preserve the saved row instead of bulk rewriting squads.
        if module_id != (saved.module_id or None) and not (
                not saved.module_id and module_id and module_id == client_default_id(ctx, op)):
            raise DomainError("SQUAD_CONFLICT", "战斗模组与编队或当前默认选择不一致，请重新保存", 409)
        chosen = resolve(ctx, op, module_id)
        members.append(BattleMember(op.id, saved.skill_index, chosen.id, chosen.level, index))
    return tuple(members)


def get_session(ctx, battle_id):
    battle = ctx.session.get(m.BattleSession, battle_id)
    if battle is None or battle.account_id != ctx.account_id:
        raise DomainError("UNKNOWN_BATTLE", "战斗会话不存在", 404)
    return battle


def require_non_crisis(ctx, source):
    # Check before stage_table lookup or a cached ordinary settlement: Crisis
    # stages can live only in mapStageDataMap and may reuse a stage identifier.
    if (ctx.session.get(m.CrisisV2Battle, source.id) is not None
            or isinstance(source.native_context, dict)
            and source.native_context.get("formation_mode") == "CRISIS_V2"):
        raise DomainError("CRISIS_V2_BATTLE_REQUIRES_DEDICATED_FLOW", "危机合约战斗需要独立处理，尚未修改保存", 501)


def native_context(ctx: Context, battle_id: str) -> dict:
    battle = get_session(ctx, battle_id)
    context = battle.native_context
    if (not isinstance(context, dict)
            or context.get("codec_version") not in {NATIVE_CODEC_VERSION, battle_rules.CODEC, battle_rules.ENV_CODEC}
            or type(context.get("login_time")) is not int
            or not 0 <= context["login_time"] <= 253_402_271_999
            or not isinstance(context.get("gamedata_hash"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", context["gamedata_hash"])
            or not isinstance(context.get("drop_rule_hash"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", context["drop_rule_hash"])):
        raise DomainError("NATIVE_CONTEXT_UNAVAILABLE", "此战斗没有经过验证的游戏端版本记录", 503)
    from terralocal.server.domain.module_equipment import require_battle
    from terralocal.server.domain.ordinary_assists import require as require_assist

    require_assist(ctx.data, battle)
    require_battle(ctx.data, battle)
    battle_rules.require(ctx, battle)
    return context


def native_finish(ctx: Context, battle_id: str, stage_id: str, *, complete_state: int,
                  interrupted: bool, give_up: bool, percent: float, kills: int, valid_kills: int,
                  duration: int, drop_rules: dict, usage: BattleUsage | None = None,
                  event_counters=None, total_events=None, threshold_events=None, damage=None, output_damage=None,
                  mainline_exits=None) -> dict:
    if (type(complete_state) is not int or complete_state not in {1, 2, 3}
            or type(interrupted) is not bool or type(give_up) is not bool
            or type(percent) not in (int, float) or not 0 <= percent <= 100 or not math.isfinite(percent)
            or type(kills) is not int or not 0 <= kills <= 100_000
            or type(valid_kills) is not int or not 0 <= valid_kills <= 100_000
            or type(duration) is not int or not 0 <= duration <= 86400
            or complete_state != 1 and (interrupted or give_up)):
        raise DomainError("INVALID_NATIVE_FINISH", "战斗提交数据无效，尚未提交结算")
    percent = float(percent)
    battle = get_session(ctx, battle_id)
    context = native_context(ctx, battle_id)
    require_non_crisis(ctx, battle)
    if stage_id != battle.stage_id:
        raise DomainError("BATTLE_STAGE_CONFLICT", "结算关卡与战斗记录不一致", 409)
    from terralocal.server.domain import (
        mainline_record_missions,
        module_damage,
        module_event_battles,
        module_event_missions,
        module_event_totals,
    )

    event_counters = module_event_missions.prepare_counters(ctx, battle, event_counters)
    total_events = module_event_totals.prepare_counters(ctx, battle, total_events)
    threshold_events = module_event_battles.prepare_counters(ctx, battle, threshold_events)
    damage, output_damage = module_damage.prepare_facts(ctx, battle, damage, output_damage)
    mainline_exits = mainline_record_missions.prepare(ctx, battle, mainline_exits)
    usage_value = None
    if usage is not None:
        try:
            if type(usage) is not BattleUsage:
                raise ValueError()
            usage_value = restore_usage(usage.canonical()).canonical()
        except (ValueError, TypeError):
            raise DomainError("INVALID_BATTLE_USAGE_STATS", "战斗使用计数无效，尚未提交结算") from None
    # This hash covers outcome facts only, not random IVs or private telemetry.
    outcome_hash = fingerprint({"stage": stage_id, "rank": complete_state, "interrupted": interrupted,
                                "give_up": give_up, "percent": percent, "kills": kills,
                                "valid_kills": valid_kills, "duration": duration})
    if battle.state in {"FINISHED", "ABORTED"}:
        if context.get("settlement_hash") != outcome_hash:
            raise DomainError("SETTLEMENT_CONFLICT", "重复结算的战斗结果不一致", 409)
        module_event_missions.check_retry(ctx, battle, event_counters)
        module_event_totals.check_retry(ctx, battle, total_events)
        module_event_battles.check_retry(ctx, battle, threshold_events)
        module_damage.check_retry(ctx, battle, damage, output_damage)
        mainline_record_missions.check_retry(ctx, battle, mainline_exits)
        if "usage_stats" in context or "usage_hash" in context:
            try:
                stored = restore_usage(context.get("usage_stats")).canonical()
                if context.get("usage_hash") != fingerprint(stored):
                    raise ValueError()
            except (ValueError, TypeError):
                raise DomainError("INVALID_BATTLE_SETTLEMENT", "存档中的战斗使用计数记录无效", 503) from None
            if usage_value != stored:
                raise DomainError("SETTLEMENT_CONFLICT", "重复结算的战斗使用计数不一致", 409)
        # Legacy settlements have no usage record. Do not backfill them or
        # manufacture a known zero from an old, unavailable telemetry pool.
        if not isinstance(battle.settlement, dict):
            raise DomainError("INVALID_BATTLE_SETTLEMENT", "存档中的战斗结算记录无效", 503)
        result = battle.settlement
    else:
        if context["gamedata_hash"] != ctx.data.manifest["hash"]:
            raise DomainError("BATTLE_DATA_CHANGED", "战斗期间 GameData 版本发生变化，尚未提交结算", 503)
        stars = 0 if complete_state == 1 else complete_state
        rule = _stage_reward_rule(ctx, stage_id, battle_rules.definition(ctx, battle), drop_rules,
                                  predefined=context.get("formation_mode") == "CLIENT_PREDEFINED")
        if stars and not battle.practice and context["drop_rule_hash"] != fingerprint(rule):
            raise DomainError("BATTLE_DROP_RULE_CHANGED", "战斗期间掉落规则发生变化，尚未提交结算", 503)
        result = finish(ctx, battle_id, stars, drop_rules=drop_rules, kills=kills, duration=duration)
        battle.native_context = {**context, "settlement_hash": outcome_hash}
        if usage_value is not None:
            battle.native_context = {**battle.native_context, "usage_stats": usage_value,
                                     "usage_hash": fingerprint(usage_value)}
        if event_counters is not None:
            facts = event_counters.canonical()
            battle.native_context = {**battle.native_context, module_event_missions.FACTS: facts,
                                     module_event_missions.FACTS_HASH: fingerprint(facts)}
        if total_events is not None:
            facts = total_events.canonical()
            battle.native_context = {**battle.native_context, module_event_totals.FACTS: facts,
                                     module_event_totals.FACTS_HASH: fingerprint(facts)}
        if threshold_events is not None:
            facts = threshold_events.canonical()
            battle.native_context = {**battle.native_context, module_event_battles.FACTS: facts,
                                     module_event_battles.FACTS_HASH: fingerprint(facts)}
        if damage is not None:
            facts = damage.canonical()
            battle.native_context = {**battle.native_context, module_damage.FACTS: facts,
                                     module_damage.FACTS_HASH: fingerprint(facts)}
        if output_damage is not None:
            facts = output_damage.canonical()
            battle.native_context = {**battle.native_context, module_damage.OUTPUT_FACTS: facts,
                                     module_damage.OUTPUT_HASH: fingerprint(facts)}
        from terralocal.server.domain.module_missions import credit

        credit(ctx, battle, usage, stars)
        from terralocal.server.domain.module_cumulative import credit as cumulative_credit

        cumulative_credit(ctx, battle, usage, stars)
        from terralocal.server.domain.module_squad_missions import credit as squad_credit

        squad_credit(ctx, battle, usage, stars)
        module_event_missions.credit(ctx, battle, usage, event_counters, stars)
        module_event_totals.credit(ctx, battle, total_events, stars)
        module_event_battles.credit(ctx, battle, usage, threshold_events, stars)
        module_damage.credit(ctx, battle, damage, stars, output_damage)
        mainline_record_missions.credit(ctx, battle, mainline_exits, stars)
    # Keep environment rewards in their native PryResult groups. Other extra
    # battle modes remain excluded at start.
    response = {key: value for key, value in result.items() if key != "stars"}
    response.update(itemReturn=[], overrideRewards=[], diamondMaterialRewards=[], extra=None)
    response["pryResult"] = [dict(group) for group in response["pryResult"]]
    for group in (response, *response["pryResult"]):
        for name in ("rewards", "firstRewards", "furnitureRewards", "overrideRewards", "unusualRewards", "additionalRewards"):
            # The existing EXP icon uses the full before/after player EXP
            # difference, including lower environments. Persist every award,
            # but omit redundant EXP_PLAYER items from all visual groups.
            group[name] = [{**reward, "type": reward.get("type", ctx.data.item(reward["id"])["itemType"]),
                            "charGet": reward.get("charGet")} for reward in group[name]
                           if ctx.data.item(reward["id"])["itemType"] != "EXP_PLAYER"]
        group["expScale"], group["goldScale"] = float(group["expScale"]), float(group["goldScale"])
    return response


def _award_stage(ctx, definition, rule, progress, stars, seed):
    versioned = rule.get("kind") in {"versioned-drops-v1", "versioned-drops-v2"}
    rewards = (select_rewards(rule, seed, ctx.data) if versioned
               else [dict(reward) for reward in rule.get("rewards", [])])
    first_pass_rule = versioned or rule.get("kind") in {
        "predefined-training-v1", "predefined-shared-stage-v1", "table-zero-cost-v1"}
    first_rewards = []
    if first_pass_rule and progress.clear_count == 0 and progress.stars == 0:
        first_rewards = [dict(reward) for reward in rule["first_pass_rewards"]]
    scale = ctx.data.constants["completeGainBonus"] if stars == 3 else 1
    for item_id, key in (("4001", "goldGain"), ("5001", "expGain")):
        count = int(definition[key] * scale)
        if count:
            rewards.append({"id": item_id, "count": count, "type": ctx.data.item(item_id)["itemType"]})
    if not progress.first_clear_claimed and stars == 3:
        first_rewards += [dict(reward) for reward in rule.get(
            "first_complete_rewards" if first_pass_rule else "first_rewards", [])]
        if definition["diamondOnceDrop"] > 0:
            first_rewards.append({"id": "4002", "count": definition["diamondOnceDrop"], "type": "DIAMOND"})
        progress.first_clear_claimed = True
    rewards = ctx.rewards(rewards)
    first_rewards = ctx.rewards(first_rewards)
    progress.stars = max(progress.stars, stars)
    progress.clear_count += 1
    return rewards, first_rewards, scale


def finish(ctx: Context, battle_id: str, stars: int, *, drop_rules: dict,
           kills: int = 0, duration: float = 0) -> dict:
    if (type(stars) is not int or stars not in range(4)
            or type(kills) is not int or not 0 <= kills <= 100_000
            or type(duration) not in (int, float) or not 0 <= duration <= 86400
            or not math.isfinite(duration)):
        raise DomainError("INVALID_BATTLE_RESULT", "战斗结算数据非法")
    battle = get_session(ctx, battle_id)
    require_non_crisis(ctx, battle)
    from terralocal.server.domain.module_equipment import require_battle
    from terralocal.server.domain.ordinary_assists import require as require_assist

    require_assist(ctx.data, battle)
    require_battle(ctx.data, battle)
    duration = float(duration) if duration else 0.0
    request_hash = fingerprint({"stars": stars, "kills": kills, "duration": duration})
    if battle.state in {"FINISHED", "ABORTED"}:
        compatible_hashes = {request_hash}
        # Existing saves used the JSON number representation before duration normalization.
        if duration.is_integer():
            compatible_hashes.add(fingerprint({"stars": stars, "kills": kills, "duration": int(duration)}))
        if duration == 0:
            compatible_hashes.add(fingerprint({"stars": stars, "kills": kills, "duration": -0.0}))
        if battle.request_hash not in compatible_hashes:
            raise DomainError("SETTLEMENT_CONFLICT", "重复结算的战斗结果不一致", 409)
        return battle.settlement
    if battle.state != "STARTED":
        raise DomainError("INVALID_BATTLE_STATE", "战斗会话状态不允许结算", 409)
    definition = battle_rules.definition(ctx, battle)
    if definition.get("stageType") == "CAMPAIGN":
        raise DomainError("CAMPAIGN_BATTLE_UNSUPPORTED", "剿灭需使用独立结算流程，尚未提交此结算", 501)
    progress = ctx.session.get(m.StageProgress, (ctx.account_id, battle.stage_id))
    rewards, first_rewards, pry_results = [], [], []
    returned, new_unlocks = 0, []
    if not battle.practice:
        if stars == 0:
            rules = battle_rules.require(ctx, battle)
            returned = rules["failed_ap_return"] if rules is not None else min(battle.sanity_cost, definition["apFailReturn"])
            ctx.sanity().current += returned
        else:
            frozen = battle_rules.require(ctx, battle)
            environment = frozen.get("environment") if frozen is not None else None
            lower_rows = battle_environments.settlement_rows(ctx, environment, drop_rules) if environment else []
            rule = _stage_reward_rule(ctx, battle.stage_id, definition, drop_rules,
                                      predefined=bool(battle.native_context and battle.native_context.get("formation_mode") == "CLIENT_PREDEFINED"))
            if rule is None:
                raise DomainError("DROP_RULE_MISSING", "缺少经过确认的关卡掉落规则，未提交结算", 503)
            if not (battle.native_context and battle.native_context.get("formation_mode") == "CLIENT_PREDEFINED"):
                require_stage_binding(rule, ctx.data, definition, frozen["stage_source"] if frozen else "stage_table")
            rewards, first_rewards, scale = _award_stage(ctx, definition, rule, progress, stars, battle.seed)
            completed = {battle.stage_id}
            trust_gain = definition["completeFavor" if stars == 3 else "passFavor"]
            for lower, lower_rule, lower_progress in lower_rows:
                ident, stage = lower["stage_id"], lower["definition"]
                if lower_progress is None:
                    lower_progress = m.StageProgress(account_id=ctx.account_id, stage_id=ident, unlocked=True,
                                                     stars=0, start_count=0, clear_count=0, first_clear_claimed=False)
                    ctx.session.add(lower_progress)
                seed = int(fingerprint({"policy": battle_environments.POLICY,
                                        "battle_seed": battle.seed, "stage_id": ident})[:16], 16)
                lower_rewards, lower_first, lower_scale = _award_stage(
                    ctx, stage, lower_rule, lower_progress, stars, seed)
                furniture = [reward for reward in lower_rewards if ctx.data.item(reward["id"])["itemType"] == "FURN"]
                lower_rewards = [reward for reward in lower_rewards if ctx.data.item(reward["id"])["itemType"] != "FURN"]
                pry_results.append({"pryStage": ident, "expScale": lower_scale, "goldScale": lower_scale,
                                    "rewards": lower_rewards, "firstRewards": lower_first,
                                    "overrideRewards": [], "unusualRewards": [], "additionalRewards": [],
                                    "furnitureRewards": furniture})
                completed.add(ident)
                trust_gain += stage["completeFavor" if stars == 3 else "passFavor"]
            trust_limit = maximum_trust(ctx.data)
            for op in battle.squad_snapshot:
                operator = ctx.operator(op["charInstId"])
                operator.trust = min(trust_limit, operator.trust + trust_gain)
            ctx.emit("BattleFinished", stage_id=battle.stage_id, kills=kills, stars=stars, practice=False)
            ctx.session.flush()
            for stage_id, stage in ctx.data.stages.items():
                if any(c["stageId"] in completed for c in stage.get("unlockCondition") or []):
                    if unlocked(ctx, stage_id):
                        row = ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))
                        if row is None:
                            ctx.session.add(m.StageProgress(account_id=ctx.account_id, stage_id=stage_id, unlocked=True))
                            new_unlocks.append(stage_id)
                        elif not row.unlocked:
                            row.unlocked = True
                            new_unlocks.append(stage_id)
    if battle.practice and stars:
        ctx.emit("BattleFinished", stage_id=battle.stage_id, kills=kills, stars=stars, practice=True)
    furniture_rewards = [reward for reward in rewards if ctx.data.item(reward["id"])["itemType"] == "FURN"]
    rewards = [reward for reward in rewards if ctx.data.item(reward["id"])["itemType"] != "FURN"]
    result = {"stars": stars, "apFailReturn": returned, "expScale": scale if stars and not battle.practice else 1,
              "goldScale": scale if stars and not battle.practice else 1, "rewards": rewards,
              "firstRewards": first_rewards, "unlockStages": new_unlocks, "unusualRewards": [],
              "additionalRewards": [], "furnitureRewards": furniture_rewards, "alert": [], "suggestFriend": False,
              "pryResult": pry_results}
    battle.state = "FINISHED" if stars else "ABORTED"
    battle.finished_at, battle.request_hash, battle.settlement = ctx.now, request_hash, result
    from terralocal.server.domain.social_credit import settle as settle_credit

    settle_credit(ctx, battle, stars)
    from terralocal.server.domain.periodic_missions import battle_finished as periodic_battle_finished

    periodic_battle_finished(ctx, battle, stars, kills)
    return result


def save_replay(ctx: Context, battle_id: str, replay: dict) -> dict:
    battle = get_session(ctx, battle_id)
    from terralocal.server.domain.ordinary_assists import no_proxy

    no_proxy(ctx.data, battle)
    if (battle.state != "FINISHED" or battle.practice
            or not battle.settlement or battle.settlement.get("stars") != 3):
        raise DomainError("REPLAY_UNAVAILABLE", "只有非演习三星通关可以保存代理记录")
    row = ctx.session.get(m.StageReplay, (ctx.account_id, battle.stage_id))
    if row is None:
        ctx.session.add(m.StageReplay(account_id=ctx.account_id, stage_id=battle.stage_id,
                                      battle_id=battle_id, replay=replay, created_at=ctx.now))
    else:
        row.battle_id, row.replay, row.created_at = battle_id, replay, ctx.now
    return {"stageId": battle.stage_id}
