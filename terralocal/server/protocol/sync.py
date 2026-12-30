"""Reference-level CN fields. Client validation is tracked separately from domain tests."""

from sqlalchemy import func, select

from terralocal.server.domain.battle import unlocked
from terralocal.server.domain.campaign import available as campaign_available
from terralocal.server.domain.campaign import snapshot as campaign_snapshot
from terralocal.server.domain.context import Context
from terralocal.server.domain.crisis_v2 import available as crisis_available
from terralocal.server.domain.crisis_v2 import snapshot as crisis_snapshot
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.headhunting import snapshot as headhunting_snapshot
from terralocal.server.domain.mainline_records import available as mainline_records_available
from terralocal.server.domain.mainline_records import avatar_snapshot as mainline_avatar_snapshot
from terralocal.server.domain.mainline_records import snapshot as mainline_record_snapshot
from terralocal.server.domain.module_missions import snapshot as module_mission_snapshot
from terralocal.server.domain.modules import owned_view as module_owned_view
from terralocal.server.domain.operators import check_condition
from terralocal.server.domain.progress import main_stage_progress
from terralocal.server.domain.recruitment import snapshot as recruit_snapshot
from terralocal.server.domain.refresh import last_refreshed_at, push_flags
from terralocal.server.domain.replays import available as replay_available
from terralocal.server.domain.retro import available as retro_available
from terralocal.server.domain.retro import snapshot as retro_snapshot
from terralocal.server.domain.rogue_topics import available as rogue_available
from terralocal.server.domain.rogue_topics import snapshot as rogue_snapshot
from terralocal.server.domain.stage_access import StageAccess
from terralocal.server.gamedata.timed_gacha_vouchers import KINDS as TIMED_VOUCHER_KINDS
from terralocal.server.persistence import models as m
from terralocal.server.protocol.home import initial_display
from terralocal.server.protocol.mission_state import snapshot as mission_snapshot
from terralocal.server.protocol.shop_state import purchase_counters


class SyncDataAssembler:
    def __init__(self, ctx: Context, *, period_at: int | None = None):
        self.ctx = ctx
        self.period_at = ctx.now if period_at is None else period_at

    def operator(self, op, skills: dict[int, list], equipment: dict | None = None, *, player_templates: bool = True) -> dict:
        definition = self.ctx.data.character(op.char_id)
        progress = {s.skill_id: s for s in skills.get(op.id, [])}
        result = []
        for skill in definition["skills"]:
            row = progress.get(skill["skillId"])
            result.append({"skillId": skill["skillId"], "unlock": int(check_condition(op, skill["unlockCond"])),
                           "state": 1 if row and row.training_complete_at else 0,
                           "specializeLevel": row.mastery if row else 0,
                           "completeUpgradeTime": row.training_complete_at if row and row.training_complete_at else -1})
        base = {"instId": op.id, "charId": op.char_id, "favorPoint": op.trust, "potentialRank": op.potential,
                "mainSkillLvl": op.skill_level, "skin": op.skin, "level": op.level, "exp": op.exp,
                "evolvePhase": op.evolve_phase, "defaultSkillIndex": op.default_skill, "gainTime": op.gained_at,
                           "skills": result, "voiceLan": op.voice_language,
                           "currentEquip": op.current_module, "equip": equipment or {},
                "starMark": int(op.locked)}
        from terralocal.server.domain.character_templates import project

        return project(self.ctx, op, base, skills) if player_templates else base

    def assemble(self) -> dict:
        ctx, profile = self.ctx, self.ctx.profile
        account = ctx.session.get(m.Account, ctx.account_id)
        sanity = ctx.session.get(m.SanityState, ctx.account_id)
        operators = ctx.read_rows(m.Operator)
        equipment = module_owned_view(ctx, operators)
        skills = {}
        if operators:
            for row in ctx.session.execute(select(m.OperatorSkill.__table__).join(
                m.Operator, m.OperatorSkill.operator_id == m.Operator.id).where(m.Operator.account_id == ctx.account_id)):
                skills.setdefault(row.operator_id, []).append(row)
        currencies = {r.item_id: r.balance for r in ctx.read_rows(m.Currency)}
        slots = ctx.read_rows(m.SquadSlot)
        squads = {}
        for squad in ctx.read_rows(m.Squad):
            squad_slots = [None] * 12
            for slot in slots:
                if slot.squad_id == squad.squad_id:
                    if type(slot.slot) is not int or not 0 <= slot.slot < 12:
                        raise DomainError("INVALID_SQUAD_STATE", "存档中的编队槽位超出范围，请保留原存档", 503)
                    from terralocal.server.domain.squad_templates import view as slot_view

                    squad_slots[slot.slot] = slot_view(ctx, slot)
            squads[squad.squad_id] = {"squadId": squad.squad_id, "name": squad.name, "slots": squad_slots}
        replays = {r.stage_id for r in ctx.read_rows(m.StageReplay) if replay_available(ctx, r)}
        progress = {r.stage_id: r for r in ctx.read_rows(m.StageProgress)}
        practice_counts = dict(ctx.session.execute(select(m.BattleSession.stage_id, func.count())
            .where(m.BattleSession.account_id == ctx.account_id, m.BattleSession.practice.is_(True))
            .group_by(m.BattleSession.stage_id)).all())
        access = StageAccess(ctx, at=self.period_at)
        campaign = campaign_snapshot(ctx, at=self.period_at) if campaign_available(ctx.data) else None
        stages = {r.stage_id: {"stageId": r.stage_id,
                               "state": 3 if r.stars == 3 else 2 if r.stars else int(r.start_count > 0),
                               "completeTimes": r.clear_count,
                               "startTimes": r.start_count, "practiceTimes": practice_counts.get(r.stage_id, 0),
                               "hasBattleReplay": r.stage_id in replays, "noCostCnt": 0}
                  for r in progress.values()}
        # Unlocked, unplayed mainline, SUB and selected archive stages have a PlayerStage entry.
        # Missing entries make the frozen client treat the first chapter as
        # locked. Derive these views from the same rules used for battle start;
        # reading the save must not invent a start, clear or persisted progress.
        archive_ids = ctx.data.retro.stages if retro_available(ctx.data) else {}
        for stage_id, definition in ctx.data.table("stage_table")["stages"].items():
            known_campaign = campaign is not None and stage_id in campaign["instances"]
            ordinary_view = definition.get("stageType") in ("MAIN", "SUB") or known_campaign
            if stage_id in stages or not (ordinary_view or stage_id in archive_ids):
                continue
            selected = access.select(stage_id)
            if (selected is not None and (ordinary_view or selected.source == "retro_table")
                    and unlocked(ctx, stage_id, progress=progress, access=access)):
                stages[stage_id] = {"stageId": stage_id, "state": 0, "completeTimes": 0,
                                    "startTimes": 0, "practiceTimes": 0, "hasBattleReplay": False, "noCostCnt": 0}
        inventory = {r.item_id: r.count for r in ctx.read_rows(m.InventoryItem)
                     if ctx.data.item(r.item_id)["itemType"] not in TIMED_VOUCHER_KINDS}
        furniture = ctx.read_rows(m.OwnedFurniture)
        skins = ctx.read_rows(m.OwnedSkin)
        status = {"uid": account.uid, "nickName": profile.nickname, "level": profile.level, "exp": profile.exp,
                  "socialPoint": currencies.get("SOCIAL_PT", 0), "gold": currencies.get("4001", 0),
                  "diamondShard": currencies.get("4003", 0), "payDiamond": 0,
                  "freeDiamond": currencies.get("4002", 0), "hggShard": currencies.get("4004", 0),
                  "lggShard": currencies.get("4005", 0), "ap": sanity.current,
                  "maxAp": sanity.maximum, "lastApAddTime": sanity.last_recovery_at,
                  "lastOnlineTs": profile.last_online_at, "registerTs": profile.registered_at,
                  "secretary": profile.secretary, "secretarySkinId": profile.secretary_skin,
                  "avatar": profile.avatar, "resume": profile.resume,
                  "flags": {**profile.flags.get("story", {}),
                            **{row.story_id: 1 for row in ctx.read_rows(m.StoryCompletion)}},
                  "nickNumber": "0001", "lastRefreshTs": last_refreshed_at(ctx),
                  "buyApRemainTimes": 0,
                  "practiceTicket": 0, "apLimitUpFlag": 0, "avatarId": "0",
                  "globalVoiceLan": profile.flags.get("voiceLan", "JP"),
                  "mainStageProgress": main_stage_progress(ctx, progress, access=access),
                  "progress": profile.flags.get("progress", 0),
                  "serverName": "TerraLocal",
                  "monthlySubscriptionStartTime": 0, "monthlySubscriptionEndTime": 0,
                  "tipMonthlyCardExpireTs": 0,
                  "androidDiamond": currencies.get("4002", 0), "iosDiamond": currencies.get("4002", 0),
                  "gachaTicket": inventory.get("7003", 0), "tenGachaTicket": inventory.get("7004", 0),
                  "classicShard": inventory.get("classic_normal_ticket", 0),
                  "classicGachaTicket": inventory.get("classic_gacha", 0),
                  "classicTenGachaTicket": inventory.get("classic_gacha_10", 0),
                  "recruitLicense": inventory.get("7001", 0), "instantFinishTicket": inventory.get("7002", 0),
                  "friendNumLimit": self.friend_limit()}
        from terralocal.server.domain.friend_assists import snapshot as assist_snapshot

        social = assist_snapshot(ctx)
        from terralocal.server.domain.friend_relations import star_flag
        from terralocal.server.gamedata.friends import rules as friend_rules

        if friend_rules(ctx.data) is not None:
            social = {**(social or {}), "starFriendFlag": star_flag(ctx)}
        from terralocal.server.domain.social_credit import snapshot as credit_snapshot

        credit = credit_snapshot(ctx, at=self.period_at)
        if credit is not None:
            social = {**(social or {}), "yesterdayReward": credit}
        from terralocal.server.protocol.building_state import snapshot as building_snapshot

        building = building_snapshot(ctx) or {}
        if furniture and "furniture" not in building:
            building["furniture"] = {row.item_id: {"count": row.count, "inUse": 0} for row in furniture}
        return {"status": status, "equipment":module_mission_snapshot(ctx, operators),
                **({"social": social} if social is not None else {}),
                **({"mainline": mainline_record_snapshot(ctx)}
                   if mainline_records_available(ctx.data) else {}),
                **self.activities(),
                **({"retro": retro_snapshot(ctx, at=self.period_at)} if retro_available(ctx.data) else {}),
                # PlayerDataModel.campaign has JsonProperty("campaignsV2").
                **({"campaignsV2": campaign} if campaign is not None else {}),
                **({"rlv2": rogue_snapshot(ctx)} if rogue_available(ctx.data) else {}),
                **({"crisisV2": crisis_snapshot(ctx)} if crisis_available(ctx.data) else {}),
                **({"recruit": recruit_snapshot(ctx)} if "gacha_table" in ctx.data.manifest["tables"] else {}),
                **({"gacha": headhunting_snapshot(ctx, at=self.period_at)} if "gacha_table" in ctx.data.manifest["tables"] else {}),
                **initial_display(ctx),
                **self.namecard(),
                **({"building": building} if building else {}),
                "troop": {"chars": {str(o.id): self.operator(o, skills, equipment.get(o.id)) for o in operators}, "squads": squads,
                          "curCharInstId": max((o.id for o in operators), default=0),
                          "curSquadCount": len(squads), "charGroup": {}},
                "inventory": inventory, **self.consumables(), "dungeon": {"stages": stages},
                "shop": purchase_counters(ctx, at=self.period_at),
                "skin": {"characterSkins": {r.skin_id: 1 for r in skins},
                         "skinTs": {r.skin_id: r.obtained_at for r in skins}, "skinSp": {}},
                "pushFlags": push_flags(ctx), "storyreview": {"groups": {}, "tags": {}},
                "mission": mission_snapshot(ctx, at=self.period_at)}

    def friend_limit(self):
        from terralocal.server.domain.friend_relations import limit

        return limit(self.ctx)

    def activities(self):
        from terralocal.server.domain import activity_checkin, activity_login, autochess_activity

        ctx = self.ctx
        activity = {}
        if ctx.data.login_activities:
            activity["LOGIN_ONLY"] = activity_login.snapshot(ctx)
        if ctx.data.checkin_activities:
            activity["CHECKIN_ONLY"] = activity_checkin.snapshot(ctx)
        if activity:
            result = {"activity": activity, "avatar": activity_login.avatar_snapshot(ctx)}
        else:
            result = {"avatar": mainline_avatar_snapshot(ctx)} if mainline_records_available(ctx.data) else {}
        autochess = autochess_activity.snapshot(ctx)
        if autochess is not None:
            result.setdefault('activity', {})['AUTOCHESS_SEASON'] = autochess['seasons']
            result['autochessPerm'] = autochess['permanent']
        return result

    def consumables(self):
        from terralocal.server.domain.activity_supplies import snapshot as supply_snapshot
        from terralocal.server.domain.limited_contracts import snapshot
        from terralocal.server.domain.mail_supplies import snapshot as mail_supply_snapshot
        from terralocal.server.domain.periodic_rewards import supply_snapshot as periodic_supply_snapshot
        from terralocal.server.domain.timed_gacha_vouchers import snapshot as voucher_snapshot

        lots = {}
        for group in (snapshot(self.ctx), voucher_snapshot(self.ctx), supply_snapshot(self.ctx),
                      mail_supply_snapshot(self.ctx), periodic_supply_snapshot(self.ctx)):
            for item, instances in group.items():
                target = lots.setdefault(item, {})
                if target.keys() & instances.keys():
                    raise DomainError("CONSUMABLE_SOURCE_CONFLICT", "同一物品实例出现重复来源", 503)
                target.update(instances)
        return {"consumable": lots} if lots else {}

    def namecard(self):
        from terralocal.server.domain.activity_cosmetics import namecard_snapshot

        return namecard_snapshot(self.ctx)
