from __future__ import annotations

from pathlib import Path
from threading import Lock, RLock

from sqlalchemy import select

from terralocal.config import Settings
from terralocal.server.compatibility.profile import (
    CAMPAIGN_CLIENT_PROFILE,
    CAMPAIGN_DATA_HASH,
    CRISIS_NATIVE_PROFILES,
    ROGUE_CLIENT_PROFILE,
    ROGUE_DATA_HASH,
    native_profile,
)
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import account_receipt_key, authenticate_session, receipt_key
from terralocal.server.gamedata import GameData
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import diff
from terralocal.server.protocol.sync import SyncDataAssembler


class StartupInputs:
    """Validate startup data and bindings against the supplied save path."""

    def __init__(self, settings: Settings, database_path: Path, *, accepted_snapshot: AcceptedDataSnapshot | None = None,
                 bootstrap=None):
        from terralocal.server.protocol.bootstrap import Bootstrap

        self.settings = settings
        self.bootstrap = Bootstrap(settings) if bootstrap is None else bootstrap
        if not isinstance(self.bootstrap, Bootstrap) or self.bootstrap.settings is not settings:
            raise ValueError("启动配置提供者不属于当前启动参数")
        if self.bootstrap.accepted_snapshot is not None:
            self.bootstrap.profile()
        if accepted_snapshot is not None and not settings.gamedata_hash:
            raise ValueError("已验数据快照必须绑定明确的 GameData 配置")
        self.protocol_profile = native_profile(settings.client_profile)
        if settings.client_profile == CAMPAIGN_CLIENT_PROFILE and settings.gamedata_hash != CAMPAIGN_DATA_HASH:
            raise ValueError("独立剿灭测试配置只接受已冻结的19表GameData，不转换原存档")
        if settings.client_profile == ROGUE_CLIENT_PROFILE and settings.gamedata_hash != ROGUE_DATA_HASH:
            raise ValueError("独立集成战略测试配置只接受已冻结的现代主题19表GameData，不转换原存档")
        if (settings.client_profile in CRISIS_NATIVE_PROFILES
                and settings.gamedata_hash != CRISIS_NATIVE_PROFILES[settings.client_profile]):
            raise ValueError("独立危机合约测试配置只接受已冻结的20表GameData，不转换原存档")
        self.data = GameData(settings.data_dir / "cache" / settings.gamedata_hash,
                             expected_hash=settings.gamedata_hash,
                             accepted_snapshot=accepted_snapshot) if settings.gamedata_hash else None
        if self.data:
            self.data.verify()
        self.meeting_source = None
        meeting_source_path = settings.data_dir / 'meeting_source.json'
        if meeting_source_path.exists() or meeting_source_path.is_symlink() or meeting_source_path.is_junction():
            from terralocal.server.gamedata.building_meeting_source import read_source as read_meeting_source

            self.meeting_source = read_meeting_source(meeting_source_path, self.data)
            self.data.building_meeting_rules = self.meeting_source.rules
        if self.data:
            self.data.meeting_source = self.meeting_source
        crisis_source_path = settings.data_dir / "crisis_v2_sources.json"
        if crisis_source_path.exists() or crisis_source_path.is_symlink():
            from terralocal.server.gamedata.crisis_v2_supplements import read_catalog

            self.require_data().crisis_v2 = read_catalog(crisis_source_path, self.require_data())
        self.rogue_content_source = None
        content_path = settings.data_dir / "rogue_content.json"
        if content_path.exists():
            from terralocal.server.gamedata.rogue_content_specs import read_source

            self.rogue_content_source = read_source(self.require_data(), content_path, database_path)
        if self.data:
            self.data.rogue_content_source = self.rogue_content_source
        self.headhunting_rules = None
        head_path = settings.data_dir / "headhunting_rules.json"
        if head_path.exists():
            from terralocal.server.gamedata.headhunting import HeadHuntingCatalog
            from terralocal.server.gamedata.headhunting_rules import read_rules

            self.headhunting_rules = read_rules(head_path, self.require_data())
            self.data.headhunting = HeadHuntingCatalog(self.data, self.headhunting_rules)
        path = settings.data_dir / "drop_rules.json"
        self.drop_catalog = None
        if path.exists():
            from terralocal.server.gamedata.drops import read_catalog

            self.drop_catalog = read_catalog(path, self.require_data())
        self.drop_rules = self.drop_catalog.rules(self.data) if self.drop_catalog else {}
        self.skin_shop_catalog = None
        path = settings.data_dir / "skin_shop.json"
        if path.exists():
            from terralocal.server.gamedata.skin_shop import read_catalog

            self.skin_shop_catalog = read_catalog(path, self.require_data(), self.protocol_profile)
        self.voucher_shop_catalog = None
        path = settings.data_dir / "voucher_shop.json"
        from terralocal.server.gamedata.voucher_shop import preflight_saved_catalog

        if path.exists():
            from terralocal.server.gamedata.voucher_shop import read_catalog

            self.voucher_shop_catalog = read_catalog(path, self.require_data(), self.protocol_profile)
        preflight_saved_catalog(self.voucher_shop_catalog, database_path)
        if self.data:
            self.data.voucher_shop_catalog = self.voucher_shop_catalog
        from terralocal.server.domain.gacha_exchange import preflight as exchange_preflight
        from terralocal.server.gamedata.gacha_exchange import read_catalog as read_exchange_catalog

        path = settings.data_dir / "gacha_exchange.json"
        self.gacha_exchange_catalog = (read_exchange_catalog(path, self.require_data(), self.protocol_profile)
                                       if path.exists() or path.is_symlink() else None)
        exchange_preflight(self.gacha_exchange_catalog, database_path)
        if self.data:
            self.data.gacha_exchange_catalog = self.gacha_exchange_catalog
        self.cash_shop_catalog = None
        path = settings.data_dir / "cash_shop.json"
        if path.exists():
            from terralocal.server.gamedata.cash_shop import frozen_products, read_catalog

            self.cash_shop_catalog = read_catalog(path, self.require_data(), self.protocol_profile,
                                                *frozen_products(settings, bootstrap=self.bootstrap))
        if self.data:
            self.data.cash_shop_catalog = self.cash_shop_catalog
        self.gift_pack_catalog = None
        path = settings.data_dir / "gift_packs.json"
        from terralocal.server.gamedata.gift_packs import preflight_saved_catalog as preflight_packs

        if path.exists():
            from terralocal.server.gamedata.cash_shop import frozen_products
            from terralocal.server.gamedata.gift_packs import read_catalog

            self.gift_pack_catalog = read_catalog(path, self.require_data(), self.protocol_profile,
                                                  *frozen_products(settings, bootstrap=self.bootstrap))
            if self.cash_shop_catalog:
                cash_ids = {o.goodId for o in self.cash_shop_catalog.offers}
                pack_ids = {o.goodId for o in self.gift_pack_catalog.all_offers()}
                cash_stores = {o.storeId for o in self.cash_shop_catalog.offers}
                pack_stores = {o.storeId for o in self.gift_pack_catalog.all_offers() if o.storeId is not None}
                if cash_ids & pack_ids or cash_stores & pack_stores:
                    raise ValueError("源石与组合包目录不能使用相同商品或 SDK 标识")
        preflight_packs(self.gift_pack_catalog, database_path)
        if self.data:
            self.data.gift_pack_catalog = self.gift_pack_catalog
        if self.data:
            from terralocal.server.domain.home_rotation import validate_catalog

            validate_catalog(self.data)
        from terralocal.server.domain.campaign import preflight

        preflight(self.data, database_path, require_existing_binding=settings.client_profile == CAMPAIGN_CLIENT_PROFILE)
        from terralocal.server.domain.rogue_topics import preflight as rogue_preflight

        rogue_preflight(self.data, database_path,
                        require_existing_binding=settings.client_profile == ROGUE_CLIENT_PROFILE)
        from terralocal.server.domain.crisis_v2 import preflight as crisis_preflight

        crisis_preflight(self.data, database_path,
                         require_existing_binding=settings.client_profile in CRISIS_NATIVE_PROFILES)
        from terralocal.server.domain import crisis_v2_shop

        shop_file = settings.data_dir / "crisis_v2_local_shop.json"
        self.crisis_v2_local_shop = (crisis_v2_shop.read_catalog(shop_file, self.data)
                                    if shop_file.exists() or shop_file.is_symlink() else None)
        crisis_v2_shop.preflight(self.crisis_v2_local_shop, database_path)
        from terralocal.server.domain.crisis_v2_native_shop import preflight as native_shop_preflight
        from terralocal.server.gamedata.crisis_v2_shop import read_catalog as read_native_shop

        shop_file = settings.data_dir / "crisis_v2_native_shop.json"
        self.crisis_v2_native_shop = (
            read_native_shop(shop_file, self.require_data(), settings.client_profile)
            if shop_file.exists() or shop_file.is_symlink() else None
        )
        sources_file = settings.data_dir / "crisis_v2_shop_sources.json"
        if sources_file.exists() or sources_file.is_symlink():
            from terralocal.server.gamedata.crisis_v2_shop_sources import read_catalog as read_shop_sources

            self.crisis_v2_native_shop = read_shop_sources(
                sources_file, self.require_data(), settings.client_profile, self.crisis_v2_native_shop)
        history_file = settings.data_dir / "crisis_v2_shop_history.json"
        if history_file.exists() or history_file.is_symlink():
            from terralocal.server.gamedata.crisis_v2_shop_history import read_catalog as read_shop_history

            self.crisis_v2_native_shop = read_shop_history(
                history_file, self.require_data(), settings.client_profile, self.crisis_v2_native_shop)
        native_shop_preflight(self.crisis_v2_native_shop, database_path)
        if self.data:
            self.data.crisis_v2_native_shop = self.crisis_v2_native_shop
        from terralocal.server.domain.character_templates import preflight as template_preflight

        template_preflight(self.data, database_path)
        from terralocal.server.domain.squad_templates import preflight as squad_template_preflight

        squad_template_preflight(self.data, database_path)
        from terralocal.server.domain.friend_relations import preflight as friend_preflight

        friend_preflight(self.data, database_path)
        from terralocal.server.domain.friend_assists import preflight as assist_preflight

        assist_preflight(self.data, database_path)
        from terralocal.server.domain.assist_offers import preflight as offer_preflight

        offer_preflight(self.data, database_path)
        from terralocal.server.domain.ordinary_assists import preflight as ordinary_assist_preflight

        ordinary_assist_preflight(self.data, database_path)
        from terralocal.server.domain.social_credit import preflight as credit_preflight

        credit_preflight(self.data, database_path)
        from terralocal.server.domain.social_shop import preflight as social_shop_preflight
        from terralocal.server.gamedata.social_shop import read_catalog as read_social_shop

        social_path = settings.data_dir / "social_shop.json"
        self.social_shop_catalog = (read_social_shop(social_path, self.require_data(), self.protocol_profile)
                                    if social_path.exists() or social_path.is_symlink() else None)
        if self.data:
            self.data.social_shop_catalog = self.social_shop_catalog
        social_shop_preflight(self.data, database_path)
        from terralocal.server.domain.building_visits import preflight as visits_preflight

        visits_preflight(self.data, database_path)
        from terralocal.server.domain.periodic_missions import preflight as periodic_preflight
        from terralocal.server.gamedata.periodic_missions import catalog as periodic_catalog

        self.periodic_mission_catalog = periodic_catalog(self.data)
        if self.data:
            self.data.periodic_mission_catalog = self.periodic_mission_catalog
        periodic_preflight(self.data, database_path)
        from terralocal.server.domain.periodic_rewards import preflight as periodic_reward_preflight

        periodic_reward_preflight(self.data, database_path)
        from terralocal.server.domain.mission_groups import preflight as mission_group_preflight
        from terralocal.server.gamedata.guide_missions import catalog as guide_catalog

        self.guide_mission_catalog = guide_catalog(self.data)
        if self.data:
            self.data.guide_mission_catalog = self.guide_mission_catalog
        mission_group_preflight(self.data, database_path)
        from terralocal.server.gamedata.roster_missions import catalog as roster_catalog

        self.roster_mission_catalog = roster_catalog(self.data)
        if self.data:
            self.data.roster_mission_catalog = self.roster_mission_catalog
        from terralocal.server.gamedata.workshop_missions import catalog as workshop_mission_catalog

        self.workshop_mission_catalog = workshop_mission_catalog(self.data)
        if self.data:
            self.data.workshop_mission_catalog = self.workshop_mission_catalog
        from terralocal.server.gamedata.room_missions import catalog as room_mission_catalog

        self.room_mission_catalog = room_mission_catalog(self.data)
        if self.data:
            self.data.room_mission_catalog = self.room_mission_catalog
        self.construction_catalog = self.data.construction_catalog if self.data else None
        self.building_natural_catalog = self.data.building_natural_catalog if self.data else None
        self.building_skill_effects_catalog = self.data.building_skill_effects_catalog if self.data else None
        self.building_hire_rules = self.data.building_hire_rules if self.data else None
        self.building_meeting_rules = self.data.building_meeting_rules if self.data else None
        self.room_state_catalog = self.data.room_state_catalog if self.data else None
        self.building_access_catalog = self.data.building_access_catalog if self.data else None
        self.initial_furniture_catalog = self.data.initial_furniture_catalog if self.data else None
        self.building_diy_catalog = self.data.building_diy_catalog if self.data else None
        self.building_staff_catalog = self.data.building_staff_catalog if self.data else None
        self.building_manufacture_catalog = self.data.building_manufacture_catalog if self.data else None
        self.building_workshop_catalog = self.data.building_workshop_catalog if self.data else None
        self.building_workshop_skill_catalog = self.data.building_workshop_skill_catalog if self.data else None
        self.building_decomposition_catalog = self.data.building_decomposition_catalog if self.data else None
        self.building_workshop_selection_catalog = self.data.building_workshop_selection_catalog if self.data else None
        self.building_workshop_family_catalog = self.data.building_workshop_family_catalog if self.data else None
        self.building_workshop_environment_catalog = self.data.building_workshop_environment_catalog if self.data else None
        self.building_workshop_outcome_catalog = self.data.building_workshop_outcome_catalog if self.data else None
        self.building_workshop_original_cost_catalog = self.data.building_workshop_original_cost_catalog if self.data else None
        self.building_r6_conditions_catalog = self.data.building_r6_conditions_catalog if self.data else None
        self.building_trading_catalog = self.data.building_trading_catalog if self.data else None
        from terralocal.server.domain.building_training import preflight as training_preflight
        from terralocal.server.domain.building_training_journal import preflight as training_assist_preflight
        from terralocal.server.gamedata.building_training import catalog as training_catalog

        self.training_catalog = training_catalog(self.data)
        if self.data:
            self.data.training_catalog = self.training_catalog
        from terralocal.server.domain.building_construction import preflight as construction_preflight

        construction_preflight(self.data, database_path)
        training_preflight(self.data, database_path)
        training_assist_preflight(self.data, database_path)
        from terralocal.server.domain.building_staffing import preflight as staff_preflight

        staff_preflight(self.data, database_path)
        from terralocal.server.domain.building_natural import preflight as natural_preflight

        natural_preflight(self.data, database_path)
        from terralocal.server.domain.building_morale import preflight as morale_preflight

        morale_preflight(self.data, database_path)
        from terralocal.server.domain.building_morale_cursor import preflight as morale_cursor_preflight

        morale_cursor_preflight(self.data, database_path)
        from terralocal.server.domain.building_hire import preflight as hire_preflight

        hire_preflight(self.data, database_path)
        from terralocal.server.domain.building_meeting import preflight as meeting_preflight

        meeting_preflight(self.data, database_path)
        from terralocal.server.domain.building_workshop import preflight as workshop_preflight

        workshop_preflight(self.data, database_path)
        from terralocal.server.domain.workshop_missions import preflight as workshop_mission_preflight

        workshop_mission_preflight(self.data, database_path)
        from terralocal.server.domain.battle_templates import preflight as battle_template_preflight

        battle_template_preflight(self.data, database_path)
        from terralocal.server.domain.module_missions import preflight as module_mission_preflight

        module_mission_preflight(self.data, database_path)
        from terralocal.server.domain.modules import preflight as modules_preflight

        modules_preflight(self.data, database_path)
        from terralocal.server.domain.retro import preflight as retro_preflight

        retro_preflight(self.data, database_path)
        from terralocal.server.domain.mainline_records import preflight as mainline_record_preflight

        mainline_record_preflight(self.data, database_path)
        from terralocal.server.domain.mainline_cache import preflight as mainline_cache_preflight

        mainline_cache_preflight(self.data, database_path)
        from terralocal.server.domain.limited_headhunting import preflight as limited_preflight

        limited_preflight(self.data, database_path)
        from terralocal.server.domain.linkage_headhunting import preflight as linkage_preflight

        linkage_preflight(self.data, database_path)
        from terralocal.server.domain.timed_gacha_vouchers import preflight as voucher_preflight

        voucher_preflight(self.data, database_path)
        from terralocal.server.domain.activity_login import preflight as activity_login_preflight

        activity_login_preflight(self.data, database_path)
        from terralocal.server.domain.activity_checkin import preflight as activity_checkin_preflight

        activity_checkin_preflight(self.data, database_path)
        from terralocal.server.domain.activity_cosmetics import preflight as cosmetic_preflight

        cosmetic_preflight(self.data, database_path)
        from terralocal.server.domain.mail import preflight as mail_preflight

        mail_preflight(self.data, database_path)
        from terralocal.server.domain.mail_campaigns import preflight as mail_campaign_preflight

        mail_campaign_preflight(self.data, database_path)
        from terralocal.server.domain.mail_attachments import preflight as mail_attachment_preflight

        mail_attachment_preflight(self.data, database_path)
        from terralocal.server.domain.mail_collection import preflight as mail_collection_preflight

        mail_collection_preflight(self.data, database_path)
        from terralocal.server.domain.mail_supplies import preflight as mail_supply_preflight

        mail_supply_preflight(self.data, database_path)
        from terralocal.server.domain.battle_rules import preflight as battle_rules_preflight

        battle_rules_preflight(self.data, database_path)
        from terralocal.server.domain.autochess_training import preflight as autochess_training_preflight

        autochess_training_preflight(self.data, database_path)
        from terralocal.server.domain.autochess_activity import preflight as autochess_activity_preflight

        autochess_activity_preflight(self.data, database_path)
        from terralocal.server.domain.autochess_pool import preflight as autochess_pool_preflight

        autochess_pool_preflight(self.data, database_path)

    def require_data(self):
        if not self.data:
            raise DomainError("GAMEDATA_NOT_READY", "请先导入并选择匹配的 GameData", 503)
        return self.data

    def initialize_database(self, database: Database) -> None:
        from terralocal.server.gamedata.gift_packs import admit_catalog as admit_packs
        from terralocal.server.gamedata.voucher_shop import admit_catalog

        database.initialize()
        admit_catalog(self.voucher_shop_catalog, database)
        admit_packs(self.gift_pack_catalog, database)
        from terralocal.server.domain.gacha_exchange import admit as admit_exchange

        admit_exchange(self.gacha_exchange_catalog, database)
        self.initialize_home(database)
        self.initialize_campaign(database)
        self.initialize_rogue_topics(database)
        self.initialize_crisis_v2(database)
        self.validate_retro(database)

    def validate_retro(self, database):
        from terralocal.server.domain.retro import available, snapshot

        if available(self.data):
            with database.transaction(write=False) as session:
                for account in session.scalars(select(m.Account)):
                    snapshot(Context(session, self.data, account.id))

    def initialize_crisis_v2(self, database):
        from terralocal.server.domain.crisis_v2 import available, initialize, snapshot

        if available(self.data):
            with database.transaction() as session:
                for account in session.scalars(select(m.Account)):
                    ctx = Context(session, self.data, account.id)
                    if initialize(ctx):
                        ctx.profile.revision += 1
                    snapshot(ctx)

    def initialize_rogue_topics(self, database):
        from terralocal.server.domain.rogue_topics import available, initialize, snapshot

        if available(self.data):
            with database.transaction() as session:
                for account in session.scalars(select(m.Account)):
                    ctx = Context(session, self.data, account.id)
                    initialize(ctx)
                    snapshot(ctx)

    def initialize_campaign(self, database):
        from terralocal.server.domain.campaign import available, initialize, snapshot

        if available(self.data):
            with database.transaction() as session:
                for account in session.scalars(select(m.Account)):
                    ctx = Context(session, self.data, account.id)
                    initialize(ctx)
                    snapshot(ctx)

    def initialize_home(self, database):
        from terralocal.server.domain.home_rotation import available, initialize

        if self.data and available(self.data):
            with database.transaction() as session:
                for account in session.scalars(select(m.Account)):
                    initialize(Context(session, self.data, account.id))


class Runtime(StartupInputs):
    def __init__(self, settings: Settings, *, accepted_snapshot: AcceptedDataSnapshot | None = None,
                 accepted_bootstrap_snapshot=None):
        from terralocal.server.protocol.bootstrap import Bootstrap

        settings.prepare()
        super().__init__(settings, settings.database_path, accepted_snapshot=accepted_snapshot,
                         bootstrap=Bootstrap(settings, accepted_snapshot=accepted_bootstrap_snapshot))
        self.maintenance = RLock()
        self.backup_files = Lock()
        # Reject incompatible policies before upgrading or touching a save.
        self.database = Database(settings.database_path)
        try:
            self.initialize_database(self.database)
        except BaseException:
            self.database.close()
            raise

    def mutate(self, token: str, uid: str | None, key: str, operation: str, payload: dict, action,
               *, account_scoped: bool = False, preserve_result_ts: bool = False) -> dict:
        if not key or len(key) > 120:
            raise DomainError("IDEMPOTENCY_REQUIRED", "写操作需要有效的幂等键")
        hashed = fingerprint({"operation": operation, "payload": payload})
        with self.maintenance, self.database.transaction() as session:
            account, local_session = authenticate_session(session, token, uid)
            session_key = receipt_key(local_session, operation, key)
            namespaced_key = account_receipt_key(operation, key) if account_scoped else session_key
            old = session.get(m.Receipt, (account.id, namespaced_key))
            if account_scoped and old is None:
                old = session.get(m.Receipt, (account.id, session_key))
            if old is not None:
                if old.request_hash != hashed:
                    raise DomainError("IDEMPOTENCY_CONFLICT", "同一幂等键不能提交不同请求", 409)
                from terralocal.server.protocol.training_projection import adapt, legacy_slots

                replay = (adapt(Context(session, self.require_data(), account.id, local_session=local_session), old.result)
                          if legacy_slots(old.result) else old.result)
                if old.key != namespaced_key:
                    # A matching retry in its original session confirms the legacy receipt.
                    session.add(m.Receipt(account_id=account.id, key=namespaced_key,
                                          request_hash=old.request_hash, result=old.result,
                                          created_at=old.created_at))
                return replay
            ctx = Context(session, self.require_data(), account.id, local_session=local_session)
            from terralocal.server.domain.campaign import available as campaign_available
            from terralocal.server.domain.campaign import initialize as initialize_campaign
            from terralocal.server.domain.campaign_weeks import advance
            from terralocal.server.domain.refresh import last_refreshed_at

            # A client may still hold the prior calendar view at a weekly
            # rollover. Reasserting that view's changes is safe after syncData.
            period_at = last_refreshed_at(ctx) if campaign_available(ctx.data) else ctx.now
            before = SyncDataAssembler(ctx, period_at=period_at).assemble()
            from terralocal.server.domain.building_construction import reconcile as reconcile_building
            from terralocal.server.domain.building_training import reconcile as reconcile_training

            reconcile_building(ctx)
            reconcile_training(ctx)
            from terralocal.server.domain.building_morale import reconcile as reconcile_morale

            reconcile_morale(ctx)
            from terralocal.server.domain.social_credit import reconcile as reconcile_credit

            reconcile_credit(ctx)
            from terralocal.server.domain.periodic_missions import reconcile as reconcile_periodic

            reconcile_periodic(ctx)
            from terralocal.server.domain.mission_roster import reconcile as reconcile_roster

            reconcile_roster(ctx)
            from terralocal.server.domain.guide_missions import reconcile as reconcile_guide

            reconcile_guide(ctx)
            from terralocal.server.domain.room_missions import reconcile as reconcile_rooms

            reconcile_rooms(ctx)
            from terralocal.server.domain.workshop_missions import reconcile as reconcile_workshop

            reconcile_workshop(ctx)
            from terralocal.server.domain.crisis_v2 import initialize as initialize_crisis

            initialize_crisis(ctx)
            ctx.sanity()
            initialize_campaign(ctx)
            advance(ctx)
            from terralocal.server.domain.limited_contracts import reconcile as reconcile_contracts

            reconcile_contracts(ctx)
            from terralocal.server.domain.timed_gacha_vouchers import reconcile as reconcile_vouchers

            reconcile_vouchers(ctx)
            from terralocal.server.domain.ap_supplies import reconcile as reconcile_supplies

            reconcile_supplies(ctx)
            from terralocal.server.domain.mail import reconcile as reconcile_mail

            reconcile_mail(ctx)
            result = action(ctx)
            reconcile_roster(ctx)
            reconcile_guide(ctx)
            reconcile_rooms(ctx)
            reconcile_workshop(ctx)
            from terralocal.server.domain.mission_stages import reconcile as reconcile_stage_missions

            reconcile_stage_missions(ctx)
            from terralocal.server.domain.character_templates import reconcile as reconcile_templates

            reconcile_templates(ctx)
            response_ts = ctx.now
            from terralocal.server.domain.building_morale import refresh as refresh_morale

            refresh_morale(ctx)
            from terralocal.server.domain.building_natural import refresh as refresh_natural

            refresh_natural(ctx)
            from terralocal.server.domain.building_hire import initialize_new as initialize_office

            initialize_office(ctx)
            from terralocal.server.domain.recruitment import reconcile_office

            reconcile_office(ctx)
            if preserve_result_ts:
                response_ts = result.get("ts")
                if type(response_ts) is not int or not 0 <= response_ts < 2**63:
                    raise DomainError("INVALID_RESPONSE_TIMESTAMP", "响应时间无效；本次修改已回滚", 503)
            ctx.profile.revision += 1
            session.flush()
            after = SyncDataAssembler(ctx).assemble()
            delta = diff(before, after)
            if ("labor" in after.get("building", {}).get("status", {})
                    or "TRAINING" in after.get("building", {}).get("rooms", {})):
                # Reassert timers against the client's earlier clock baseline.
                delta["modified"]["building"] = after["building"]
            if getattr(ctx.data, "social_shop_catalog", None) is not None:
                delta["modified"].setdefault("shop", {})["SOCIAL"] = after["shop"]["SOCIAL"]
            from terralocal.server.domain.periodic_missions import reassert as reassert_periodic

            reassert_periodic(ctx.data, after["mission"], delta)
            if "yesterdayReward" in after.get("social", {}):
                delta["modified"].setdefault("social", {})["yesterdayReward"] = after["social"]["yesterdayReward"]
            from terralocal.server.gamedata.friends import rules as friend_rules

            if friend_rules(ctx.data) is not None:
                # Peer actions can change the inbox between two requests. A
                # before/after diff alone would lose that earlier notification.
                delta["modified"].setdefault("pushFlags", {})["hasFriendRequest"] = after["pushFlags"]["hasFriendRequest"]
            if getattr(ctx.data, 'building_meeting_rules', None) is not None:
                delta["modified"].setdefault("pushFlags", {})["hasClues"] = after["pushFlags"]["hasClues"]
            if after.get("gacha", {}).get("limit"):
                # Daily free state may have rolled over since either the last
                # calendar acknowledgement or a newer full sync. Reassert the
                # complete bounded view so both client baselines converge.
                delta["modified"].setdefault("gacha", {})["limit"] = after["gacha"]["limit"]
            envelope = {"result": 0, **result, "playerDataDelta": delta,
                        "ts": response_ts, "revision": ctx.profile.revision}
            session.add(m.Receipt(account_id=account.id, key=namespaced_key, request_hash=hashed,
                                  result=envelope, created_at=ctx.now))
            # The enclosing context commits before this response becomes visible to the caller.
            return envelope

    def sync(self, token: str, uid: str | None = None) -> dict:
        from terralocal.server.domain.campaign import initialize as initialize_campaign
        from terralocal.server.domain.campaign_weeks import advance
        from terralocal.server.domain.cash_shop import reconcile_before_sync
        from terralocal.server.domain.character_templates import reconcile as reconcile_templates
        from terralocal.server.domain.gift_packs import reconcile_before_sync as reconcile_packs
        from terralocal.server.domain.mission_stages import reconcile as reconcile_stage_missions
        from terralocal.server.domain.story import reconcile_stages

        with self.maintenance, self.database.transaction() as session:
            account, local_session = authenticate_session(session, token, uid)
            ctx = Context(session, self.require_data(), account.id, local_session=local_session)
            from terralocal.server.domain.building_construction import reconcile as reconcile_building
            from terralocal.server.domain.building_training import reconcile as reconcile_training

            if reconcile_building(ctx):
                ctx.profile.revision += 1
            if reconcile_training(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.building_morale import reconcile as reconcile_morale

            if reconcile_morale(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.crisis_v2 import initialize as initialize_crisis
            from terralocal.server.domain.social_credit import reconcile as reconcile_credit

            if reconcile_credit(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.periodic_missions import reconcile as reconcile_periodic

            if reconcile_periodic(ctx):
                ctx.profile.revision += 1
            if initialize_crisis(ctx):
                ctx.profile.revision += 1
            reconcile_before_sync(ctx, self.protocol_profile)
            reconcile_packs(ctx, self.protocol_profile)
            initialize_campaign(ctx)
            if reconcile_stages(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.guide_missions import reconcile as reconcile_guide
            from terralocal.server.domain.mission_roster import reconcile as reconcile_roster

            if reconcile_roster(ctx):
                ctx.profile.revision += 1
            if reconcile_guide(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.room_missions import reconcile as reconcile_rooms

            if reconcile_rooms(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.workshop_missions import reconcile as reconcile_workshop

            if reconcile_workshop(ctx):
                ctx.profile.revision += 1
            if reconcile_stage_missions(ctx):
                ctx.profile.revision += 1
            if reconcile_templates(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.limited_contracts import reconcile as reconcile_contracts

            if reconcile_contracts(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.timed_gacha_vouchers import reconcile as reconcile_vouchers

            if reconcile_vouchers(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.activity_checkin import attend as activity_signin
            from terralocal.server.domain.ap_supplies import reconcile as reconcile_supplies

            if reconcile_supplies(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.mail import reconcile as reconcile_mail

            if reconcile_mail(ctx):
                ctx.profile.revision += 1
            if activity_signin(ctx):
                ctx.profile.revision += 1
            if advance(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.retro import signin as retro_signin

            if retro_signin(ctx):
                ctx.profile.revision += 1
            ctx.sanity()
            from terralocal.server.domain.building_morale import refresh as refresh_morale
            from terralocal.server.domain.building_natural import refresh as refresh_natural

            refreshed_morale = refresh_morale(ctx)
            if refresh_natural(ctx) or refreshed_morale:
                ctx.profile.revision += 1
            from terralocal.server.domain.building_hire import initialize_new as initialize_office

            if initialize_office(ctx):
                ctx.profile.revision += 1
            from terralocal.server.domain.recruitment import reconcile_office

            if reconcile_office(ctx):
                ctx.profile.revision += 1
            return {"result": 0, "user": SyncDataAssembler(ctx).assemble(), "ts": ctx.now,
                    "revision": ctx.profile.revision}
