"""Normalized state. JSON columns are bounded per-object attributes, never the entire player."""

from __future__ import annotations

from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from terralocal.server.json_values import same_json_value


class ProfileFlagsJSON(TypeDecorator):
    impl = JSON
    cache_ok = True

    def compare_values(self, value, previous):
        return same_json_value(value, previous)

    def coerce_compared_value(self, op, value):
        return self.impl.coerce_compared_value(op, value)


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    preset: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[int] = mapped_column(Integer)


class PlayerProfile(Base):
    __tablename__ = "player_profiles"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    nickname: Mapped[str] = mapped_column(String(64))
    level: Mapped[int] = mapped_column(default=1)
    exp: Mapped[int] = mapped_column(default=0)
    revision: Mapped[int] = mapped_column(default=0)
    secretary: Mapped[str] = mapped_column(String(96))
    secretary_skin: Mapped[str] = mapped_column(String(128))
    resume: Mapped[str] = mapped_column(String(256), default="")
    registered_at: Mapped[int] = mapped_column(Integer)
    last_online_at: Mapped[int] = mapped_column(Integer)
    flags: Mapped[dict[str, Any]] = mapped_column(ProfileFlagsJSON, default=dict)
    avatar: Mapped[dict[str, Any]] = mapped_column(JSON, default=lambda: {"type": "DEFAULT", "id": "0"})


class HomePreset(Base):
    __tablename__ = "home_presets"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    inst_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    background: Mapped[str] = mapped_column(String(128))
    theme: Mapped[str] = mapped_column(String(128))
    profile_skin: Mapped[str] = mapped_column(String(128))
    profile_sp: Mapped[bool] = mapped_column(Boolean, default=False)


class HomePresetSlot(Base):
    __tablename__ = "home_preset_slots"
    __table_args__ = (ForeignKeyConstraint(["account_id", "inst_id"],
                                         ["home_presets.account_id", "home_presets.inst_id"],
                                         ondelete="CASCADE"), CheckConstraint("position >= 0"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    inst_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    char_id: Mapped[str] = mapped_column(String(96))
    skin_id: Mapped[str] = mapped_column(String(128))
    skin_sp: Mapped[bool] = mapped_column(Boolean, default=False)


class HomeRotation(Base):
    __tablename__ = "home_rotation"
    __table_args__ = (ForeignKeyConstraint(["account_id", "current_id"],
                                         ["home_presets.account_id", "home_presets.inst_id"]),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    current_id: Mapped[str] = mapped_column(String(128))


class LocalSession(Base):
    __tablename__ = "local_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(16))
    expires_at: Mapped[int] = mapped_column(Integer)
    last_sequence: Mapped[int] = mapped_column(default=0)


class AgreementConsent(Base):
    """Acceptance of TerraLocal's own local-storage notice, never official consent."""

    __tablename__ = "agreement_consents"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    accepted_at: Mapped[int] = mapped_column(Integer)


class StoryCompletion(Base):
    __tablename__ = "story_completions"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    story_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    completed_at: Mapped[int] = mapped_column(Integer)


class ActivityRewardClaim(Base):
    __tablename__ = "activity_reward_claims"
    __table_args__ = (CheckConstraint("claimed_at >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    activity_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    claim_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    activity_type: Mapped[str] = mapped_column(String(48))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    rewards: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    claimed_at: Mapped[int] = mapped_column(Integer)


class ActivityRewardAvatar(Base):
    __tablename__ = "activity_reward_avatars"
    __table_args__ = (ForeignKeyConstraint(["account_id", "source_activity_id", "source_claim_key"],
        ["activity_reward_claims.account_id", "activity_reward_claims.activity_id", "activity_reward_claims.claim_key"],
        ondelete="CASCADE"), CheckConstraint("obtained_at >= 0"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    avatar_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    source_activity_id: Mapped[str] = mapped_column(String(96))
    source_claim_key: Mapped[str] = mapped_column(String(96))
    obtained_at: Mapped[int] = mapped_column(Integer)


class ActivityCheckinState(Base):
    __tablename__ = "activity_checkin_states"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    activity_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    attendance: Mapped[list[int]] = mapped_column(JSON)


class ActivityRewardSupply(Base):
    __tablename__ = "activity_reward_supplies"
    __table_args__ = (ForeignKeyConstraint(["account_id", "activity_id", "claim_key"],
        ["activity_reward_claims.account_id", "activity_reward_claims.activity_id", "activity_reward_claims.claim_key"],
        ondelete="CASCADE"), CheckConstraint("credited > 0 AND spent >= 0 AND expired >= 0"),
        CheckConstraint("spent + expired <= credited"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    claim_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    consumable_id: Mapped[int] = mapped_column(ForeignKey("consumables.id"), unique=True)
    credited: Mapped[int] = mapped_column(Integer)
    spent: Mapped[int] = mapped_column(default=0)
    expired: Mapped[int] = mapped_column(default=0)
    expired_at: Mapped[int | None] = mapped_column(Integer)


class ActivityRewardCosmetic(Base):
    __tablename__ = "activity_reward_cosmetics"
    __table_args__ = (ForeignKeyConstraint(["account_id", "source_activity_id", "source_claim_key"],
        ["activity_reward_claims.account_id", "activity_reward_claims.activity_id", "activity_reward_claims.claim_key"],
        ondelete="CASCADE"), CheckConstraint("obtained_at >= 0"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(48), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    source_activity_id: Mapped[str] = mapped_column(String(96))
    source_claim_key: Mapped[str] = mapped_column(String(96))
    obtained_at: Mapped[int] = mapped_column(Integer)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)


class NameCardPreference(Base):
    __tablename__ = "name_card_preferences"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    selected: Mapped[str] = mapped_column(String(96))
    component_order: Mapped[list[str]] = mapped_column(JSON)
    misc: Mapped[dict[str, Any]] = mapped_column(JSON)
    templates: Mapped[dict[str, Any]] = mapped_column(JSON)
    edited_at: Mapped[int] = mapped_column(Integer)


class MainlineRecordClaim(Base):
    __tablename__ = "mainline_record_claims"
    __table_args__ = (CheckConstraint("claimed_at >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    zone_id: Mapped[str] = mapped_column(String(96))
    record_id: Mapped[str] = mapped_column(String(96))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rewards: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    claimed_at: Mapped[int] = mapped_column(Integer)


class MainlineRecordAvatar(Base):
    """Only ownership originating in this notebook ledger, not all avatar systems."""

    __tablename__ = "mainline_record_avatars"
    __table_args__ = (ForeignKeyConstraint(["account_id", "source_stage_id"],
        ["mainline_record_claims.account_id", "mainline_record_claims.stage_id"], ondelete="CASCADE"),
        CheckConstraint("obtained_at >= 0"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    avatar_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    source_stage_id: Mapped[str] = mapped_column(String(96))
    obtained_at: Mapped[int] = mapped_column(Integer)


class MainlineRecordMission(Base):
    """A completed notebook task supported by one owned, settled battle."""

    __tablename__ = "mainline_record_missions"
    __table_args__ = (CheckConstraint("achieved_at >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    battle_id: Mapped[str] = mapped_column(ForeignKey("battle_sessions.id"), unique=True)
    achieved_at: Mapped[int] = mapped_column(Integer)


class MainlineCacheGrant(Base):
    """Identified local compensation; retained after its native cache claim."""

    __tablename__ = "mainline_cache_grants"
    __table_args__ = (CheckConstraint("created_at >= 0"),
                     CheckConstraint("claimed_at IS NULL OR claimed_at >= 0"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    source_audit_id: Mapped[int] = mapped_column(ForeignKey("audit_log.id"), unique=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(256))
    rewards: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)
    claimed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Currency(Base):
    __tablename__ = "currencies"
    __table_args__ = (CheckConstraint("balance >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    balance: Mapped[int] = mapped_column(default=0)


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (CheckConstraint("count >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    count: Mapped[int] = mapped_column(default=0)


class OwnedFurniture(Base):
    __tablename__ = "owned_furniture"
    __table_args__ = (CheckConstraint("count >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    count: Mapped[int] = mapped_column(default=0)


class Consumable(Base):
    __tablename__ = "consumables"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[str] = mapped_column(String(96))
    count: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[int | None] = mapped_column(Integer)


class SanityState(Base):
    __tablename__ = "sanity_states"
    __table_args__ = (CheckConstraint("current >= 0"), CheckConstraint("maximum > 0"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    current: Mapped[int] = mapped_column(default=82)
    maximum: Mapped[int] = mapped_column(default=82)
    last_recovery_at: Mapped[int] = mapped_column(Integer)
    interval: Mapped[int] = mapped_column(default=360)


class Operator(Base):
    __tablename__ = "operators"
    __table_args__ = (UniqueConstraint("account_id", "char_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    char_id: Mapped[str] = mapped_column(String(96))
    level: Mapped[int] = mapped_column(default=1)
    exp: Mapped[int] = mapped_column(default=0)
    evolve_phase: Mapped[int] = mapped_column(default=0)
    potential: Mapped[int] = mapped_column(default=0)
    skill_level: Mapped[int] = mapped_column(default=1)
    trust: Mapped[int] = mapped_column(default=0)
    default_skill: Mapped[int] = mapped_column(default=0)
    skin: Mapped[str] = mapped_column(String(128))
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    current_module: Mapped[str | None] = mapped_column(String(96))
    voice_language: Mapped[str] = mapped_column(String(32), default="JP", server_default="JP")
    gained_at: Mapped[int] = mapped_column(Integer)
    current_template: Mapped[str | None] = mapped_column(String(96))


class OperatorTemplate(Base):
    __tablename__ = "operator_templates"
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"), primary_key=True)
    template_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    skin_id: Mapped[str] = mapped_column(String(128))
    default_skill: Mapped[int] = mapped_column(Integer, default=0)
    current_module: Mapped[str | None] = mapped_column(String(96))
    unlocked_at: Mapped[int] = mapped_column(Integer)
    gamedata_hash: Mapped[str] = mapped_column(String(64))


class OperatorSkill(Base):
    __tablename__ = "operator_skills"
    __table_args__ = (UniqueConstraint("operator_id", "skill_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[str] = mapped_column(String(96))
    mastery: Mapped[int] = mapped_column(default=0)
    training_complete_at: Mapped[int | None] = mapped_column(Integer)


class OperatorModule(Base):
    __tablename__ = "operator_modules"
    __table_args__ = (UniqueConstraint("operator_id", "module_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"), index=True)
    module_id: Mapped[str] = mapped_column(String(96))
    level: Mapped[int] = mapped_column(default=0)
    unlocked: Mapped[bool] = mapped_column(Boolean, default=False)


class OwnedSkin(Base):
    __tablename__ = "owned_skins"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    skin_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    obtained_at: Mapped[int] = mapped_column(Integer)


class Squad(Base):
    __tablename__ = "squads"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    squad_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


class SquadSlot(Base):
    __tablename__ = "squad_slots"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    squad_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"))
    skill_index: Mapped[int] = mapped_column(default=0)
    module_id: Mapped[str | None] = mapped_column(String(96))
    template_state: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class StageProgress(Base):
    __tablename__ = "stage_progress"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    stars: Mapped[int] = mapped_column(default=0)
    start_count: Mapped[int] = mapped_column(default=0)
    clear_count: Mapped[int] = mapped_column(default=0)
    first_clear_claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    unlocked: Mapped[bool] = mapped_column(Boolean, default=False)


class CampaignAccount(Base):
    __tablename__ = "campaign_accounts"
    __table_args__ = (CheckConstraint("initial_fee >= 0 AND initial_fee <= 2147483647"),
                      CheckConstraint("current_fee >= 0 AND current_fee <= 2147483647"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    initial_fee: Mapped[int] = mapped_column(Integer)
    current_fee: Mapped[int] = mapped_column(default=0)
    initialized_at: Mapped[int] = mapped_column(Integer)


class RetroAccount(Base):
    __tablename__ = "retro_accounts"
    __table_args__ = (CheckConstraint("coin >= 0 AND coin <= 2147483647"),
                      CheckConstraint("initialized_at >= 0 AND observed_at >= initialized_at AND last_login_id >= 0"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    coin: Mapped[int] = mapped_column(Integer)
    initialized_at: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[int] = mapped_column(Integer)
    highest_week: Mapped[str] = mapped_column(String(10))
    last_login_id: Mapped[int] = mapped_column(Integer, default=0)
    last_login_binding: Mapped[str | None] = mapped_column(String(64))


class RetroBlock(Base):
    __tablename__ = "retro_blocks"
    __table_args__ = (CheckConstraint("unlock_cost >= 0 AND unlock_cost <= 2147483647"),
                      CheckConstraint("(locked = 1 AND unlocked_at IS NULL AND unlock_cost = 0) OR "
                                      "(locked = 0 AND unlocked_at IS NOT NULL AND unlocked_at >= 0)"))
    account_id: Mapped[int] = mapped_column(ForeignKey("retro_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    retro_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    locked: Mapped[bool] = mapped_column(Boolean, default=True)
    opened: Mapped[bool] = mapped_column(Boolean, default=False)
    unlocked_at: Mapped[int | None] = mapped_column(Integer)
    unlock_cost: Mapped[int] = mapped_column(Integer, default=0)


class RetroWeek(Base):
    __tablename__ = "retro_weeks"
    __table_args__ = (CheckConstraint("created_at >= 0 AND granted >= 0 AND granted <= 2147483647"),
                      CheckConstraint("(claimed_at IS NULL AND granted = 0 AND claim_level IS NULL AND cap IS NULL) OR "
                                      "(claimed_at >= created_at AND granted > 0 AND claim_level >= 1 AND cap >= 0)"))
    account_id: Mapped[int] = mapped_column(ForeignKey("retro_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    created_at: Mapped[int] = mapped_column(Integer)
    claimed_at: Mapped[int | None] = mapped_column(Integer)
    granted: Mapped[int] = mapped_column(Integer, default=0)
    claim_level: Mapped[int | None] = mapped_column(Integer)
    cap: Mapped[int | None] = mapped_column(Integer)


class RetroCoinEvent(Base):
    __tablename__ = "retro_coin_events"
    __table_args__ = (UniqueConstraint("account_id", "event_key"),
                      CheckConstraint("kind IN ('INITIAL','WEEKLY','UNLOCK')"),
                      CheckConstraint("amount >= -2147483647 AND amount <= 2147483647 AND "
                                      "balance_after >= 0 AND balance_after <= 2147483647 AND created_at >= 0"))
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("retro_accounts.account_id", ondelete="CASCADE"), index=True)
    event_key: Mapped[str] = mapped_column(String(280))
    kind: Mapped[str] = mapped_column(String(16))
    amount: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)
    retro_id: Mapped[str | None] = mapped_column(String(256))
    period: Mapped[str | None] = mapped_column(String(10))


class CampaignWeek(Base):
    __tablename__ = "campaign_weeks"
    __table_args__ = (CheckConstraint("length(period) = 10"),
                      CheckConstraint("earned_fee >= 0 AND earned_fee <= 2147483647"),
                      CheckConstraint("closed_at IS NULL OR (closed_at >= 0 AND closed_at <= 253402271999)"))
    account_id: Mapped[int] = mapped_column(ForeignKey("campaign_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    earned_fee: Mapped[int] = mapped_column(default=0)
    closed_at: Mapped[int | None] = mapped_column(Integer)


class CampaignStageProgress(Base):
    __tablename__ = "campaign_stage_progress"
    __table_args__ = (CheckConstraint("max_kills >= 0 AND max_kills <= 2147483647"),
                      CheckConstraint("sweep_max_kills IS NULL OR (sweep_max_kills >= 0 AND sweep_max_kills <= 2147483647)"))
    account_id: Mapped[int] = mapped_column(ForeignKey("campaign_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    max_kills: Mapped[int] = mapped_column(default=0)
    # A missing sweep entry differs from an independently recorded zero.
    sweep_max_kills: Mapped[int | None] = mapped_column(Integer)


class CampaignBreakClaim(Base):
    __tablename__ = "campaign_break_claims"
    __table_args__ = (ForeignKeyConstraint(["account_id", "stage_id"],
                        ["campaign_stage_progress.account_id", "campaign_stage_progress.stage_id"], ondelete="CASCADE"),
                      CheckConstraint("ladder_index >= 0"),
                      CheckConstraint("fee_add >= 0 AND fee_add <= 2147483647"))
    account_id: Mapped[int] = mapped_column(primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    ladder_index: Mapped[int] = mapped_column(primary_key=True)
    fee_add: Mapped[int] = mapped_column(Integer)
    rewards: Mapped[list[dict]] = mapped_column(JSON)
    claimed_at: Mapped[int] = mapped_column(Integer)


class CampaignMission(Base):
    __tablename__ = "campaign_missions"
    __table_args__ = (CheckConstraint("state IN (0, 1, 2)"),
                      CheckConstraint("(state = 2 AND fee_add IS NOT NULL AND claimed_at IS NOT NULL) OR "
                                      "(state != 2 AND fee_add IS NULL AND claimed_at IS NULL)"),
                      CheckConstraint("fee_add IS NULL OR (fee_add >= 0 AND fee_add <= 2147483647)"))
    account_id: Mapped[int] = mapped_column(ForeignKey("campaign_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    state: Mapped[int] = mapped_column(default=0)
    fee_add: Mapped[int | None] = mapped_column(Integer)
    claimed_at: Mapped[int | None] = mapped_column(Integer)


class BattleSession(Base):
    __tablename__ = "battle_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    stage_id: Mapped[str] = mapped_column(String(96))
    state: Mapped[str] = mapped_column(String(16))
    sanity_cost: Mapped[int] = mapped_column(Integer)
    practice: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[int] = mapped_column(Integer)
    finished_at: Mapped[int | None] = mapped_column(Integer)
    seed: Mapped[int] = mapped_column(Integer)
    squad_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    settlement: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    native_context: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class StageReplay(Base):
    __tablename__ = "stage_replays"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    battle_id: Mapped[str] = mapped_column(ForeignKey("battle_sessions.id"))
    replay: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)


class ModuleMissionProgress(Base):
    __tablename__ = "module_mission_progress"
    __table_args__ = (CheckConstraint("progress >= 0 AND target > 0 AND progress <= target"),
                      CheckConstraint("updated_at >= 0 AND length(rule_hash)=64 AND length(data_hash)=64"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    rule_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    module_id: Mapped[str] = mapped_column(String(160))
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id"))
    progress: Mapped[int] = mapped_column(Integer)
    target: Mapped[int] = mapped_column(Integer)
    battle_id: Mapped[str] = mapped_column(ForeignKey("battle_sessions.id"))
    updated_at: Mapped[int] = mapped_column(Integer)
    data_hash: Mapped[str] = mapped_column(String(64))


class ModuleMissionEvent(Base):
    __tablename__ = "module_mission_events"
    __table_args__ = (
        ForeignKeyConstraint(["account_id", "mission_id", "rule_hash"],
                             ["module_mission_progress.account_id", "module_mission_progress.mission_id",
                              "module_mission_progress.rule_hash"], ondelete="CASCADE"),
        CheckConstraint("observed_count >= 0 AND observed_count <= 100000 AND credited_at >= 0"),
    )
    battle_id: Mapped[str] = mapped_column(ForeignKey("battle_sessions.id"), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    rule_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id"))
    observed_count: Mapped[int] = mapped_column(Integer)
    credited_at: Mapped[int] = mapped_column(Integer)


class PeriodicMissionAccount(Base):
    __tablename__ = "periodic_mission_accounts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    initialized_at: Mapped[int] = mapped_column(Integer)
    last_at: Mapped[int] = mapped_column(Integer)


class PeriodicMissionPeriod(Base):
    __tablename__ = "periodic_mission_periods"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(String(8), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    created_at: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("category IN ('DAILY','WEEKLY')"),)


class PeriodicMissionEvent(Base):
    __tablename__ = "periodic_mission_events"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    occurred_at: Mapped[int] = mapped_column(Integer)
    daily_period: Mapped[str | None] = mapped_column(String(10), nullable=True)
    weekly_period: Mapped[str | None] = mapped_column(String(10), nullable=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (
        Index("ix_periodic_event_daily", "account_id", "daily_period"),
        Index("ix_periodic_event_weekly", "account_id", "weekly_period"),
    )


class PeriodicPointClaim(Base):
    __tablename__ = "periodic_point_claims"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(String(8), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    claimed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36))
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("category IN ('DAILY','WEEKLY')"),)


class PeriodicRewardClaim(Base):
    __tablename__ = "periodic_reward_claims"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    category: Mapped[str] = mapped_column(String(8), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    reward_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    claimed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36))
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("category IN ('DAILY','WEEKLY')"),)


class PeriodicSupplyGrant(Base):
    __tablename__ = "periodic_supply_grants"
    consumable_id: Mapped[int] = mapped_column(ForeignKey("consumables.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(8))
    period: Mapped[str] = mapped_column(String(10))
    reward_id: Mapped[str] = mapped_column(String(96))
    item_id: Mapped[str] = mapped_column(String(96))
    granted_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36))
    credited: Mapped[int] = mapped_column(Integer)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    expired: Mapped[int] = mapped_column(Integer, default=0)
    expired_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("account_id", "category", "period", "reward_id", "item_id"),)


class MissionGroupClaim(Base):
    __tablename__ = "mission_group_claims"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    claimed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36))
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class MissionProgress(Base):
    __tablename__ = "mission_progress"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    period: Mapped[str] = mapped_column(String(32), primary_key=True)
    progress: Mapped[int] = mapped_column(default=0)
    claimed: Mapped[bool] = mapped_column(Boolean, default=False)


class RecruitSlot(Base):
    __tablename__ = "recruit_slots"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(16), default="IDLE")
    tags: Mapped[list[int]] = mapped_column(JSON, default=list)
    available_tags: Mapped[list[int]] = mapped_column(JSON, default=list)
    started_at: Mapped[int | None] = mapped_column(Integer)
    finishes_at: Mapped[int | None] = mapped_column(Integer)
    seed: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_finishes_at: Mapped[int | None] = mapped_column(Integer)
    retained_tags: Mapped[list[int]] = mapped_column(JSON, default=list, server_default="[]")
    result_char_id: Mapped[str | None] = mapped_column(String(96))
    policy_version: Mapped[str | None] = mapped_column(String(64))
    gamedata_hash: Mapped[str | None] = mapped_column(String(64))


class GachaPity(Base):
    __tablename__ = "gacha_pity"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    pulls_without_six: Mapped[int] = mapped_column(default=0)
    total_pulls: Mapped[int] = mapped_column(default=0)
    guarantee_used: Mapped[bool] = mapped_column(Boolean, default=False)
    rng_counter: Mapped[int] = mapped_column(default=0)
    seed: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[str | None] = mapped_column(String(64))
    gamedata_hash: Mapped[str | None] = mapped_column(String(64))


class GachaHistory(Base):
    __tablename__ = "gacha_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    banner_id: Mapped[str] = mapped_column(String(96))
    char_id: Mapped[str] = mapped_column(String(96))
    rarity: Mapped[int] = mapped_column(Integer)
    is_new: Mapped[bool] = mapped_column(Boolean)
    drawn_at: Mapped[int] = mapped_column(Integer)


class HeadHuntingBanner(Base):
    __tablename__ = "headhunting_banners"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    pool_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    rules_hash: Mapped[str] = mapped_column(String(64))
    total_pulls: Mapped[int] = mapped_column(default=0)
    guarantee_used: Mapped[bool] = mapped_column(Boolean, default=False)
    double_guarantees: Mapped[int] = mapped_column(default=0)
    first_target: Mapped[str | None] = mapped_column(String(96))
    selected_up: Mapped[dict | None] = mapped_column(JSON)


class LimitedHeadHunting(Base):
    __tablename__ = "limited_headhunting"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    pool_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(Integer)
    free_draw_count: Mapped[int] = mapped_column(Integer, default=0)
    extra_claimed_at: Mapped[int | None] = mapped_column(Integer)
    extra_source_id: Mapped[int | None] = mapped_column(ForeignKey("gacha_history.id"))
    extra_reward: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class LimitedFreeDraw(Base):
    __tablename__ = "limited_free_draws"
    account_id: Mapped[int] = mapped_column(primary_key=True)
    pool_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    history_id: Mapped[int] = mapped_column(ForeignKey("gacha_history.id"), unique=True)
    used_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (ForeignKeyConstraint(["account_id", "pool_id"],
        ["limited_headhunting.account_id", "limited_headhunting.pool_id"], ondelete="CASCADE"),)


class LimitedContract(Base):
    """One stable local lot per contract; conversion and spending are monotone."""

    __tablename__ = "limited_contracts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)
    credited: Mapped[int] = mapped_column(Integer, default=0)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    converted: Mapped[int] = mapped_column(Integer, default=0)
    converted_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("credited >= 0 AND spent >= 0 AND converted >= 0 "
        "AND credited >= spent + converted", name="limited_contract_values"),)


class TimedGachaVoucher(Base):
    """An explicit grant/spend/expiry ledger, never a reconstructed login gift."""

    __tablename__ = "timed_gacha_vouchers"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)
    credited: Mapped[int] = mapped_column(Integer, default=0)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    expired: Mapped[int] = mapped_column(Integer, default=0)
    expired_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("credited >= 0 AND spent >= 0 AND expired >= 0 "
        "AND credited >= spent + expired", name="timed_gacha_voucher_values"),)


class OperatorAcquisition(Base):
    __tablename__ = "operator_acquisitions"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    char_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    stream: Mapped[str] = mapped_column(String(16), primary_key=True)
    count: Mapped[int] = mapped_column(default=0)
    basis: Mapped[str] = mapped_column(String(64))


class Building(Base):
    __tablename__ = "buildings"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    control_level: Mapped[int] = mapped_column(default=1)
    last_settled_at: Mapped[int] = mapped_column(Integer)
    clues: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)


class BuildingRoom(Base):
    __tablename__ = "building_rooms"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    room_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    room_type: Mapped[str] = mapped_column(String(32))
    level: Mapped[int] = mapped_column(default=1)
    recipe_id: Mapped[str | None] = mapped_column(String(96))
    accumulated: Mapped[int] = mapped_column(default=0)
    partial_work: Mapped[int] = mapped_column(default=0)
    last_settled_at: Mapped[int] = mapped_column(Integer)
    decoration: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class BuildingOperatorAssignment(Base):
    __tablename__ = "building_assignments"
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    room_id: Mapped[str] = mapped_column(String(32))
    slot: Mapped[int] = mapped_column(Integer)
    morale: Mapped[int] = mapped_column(default=24000000)
    updated_at: Mapped[int] = mapped_column(Integer)


class NativeBuildingAccount(Base):
    __tablename__ = "native_building_accounts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(Integer)
    last_observed_at: Mapped[int] = mapped_column(Integer)
    labor_value: Mapped[int] = mapped_column(Integer)
    labor_progress: Mapped[int] = mapped_column(Integer)
    preparation_event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class NativeBuildingSlot(Base):
    __tablename__ = "native_building_slots"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    slot_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    cleaned_at: Mapped[int] = mapped_column(Integer)
    current_version: Mapped[str | None] = mapped_column(ForeignKey("building_room_versions.id", ondelete="RESTRICT"), nullable=True)


class BuildingRoomVersion(Base):
    __tablename__ = "building_room_versions"
    __table_args__ = (UniqueConstraint("account_id", "sequence"),
        CheckConstraint("origin IN ('PREPARED', 'BUILD', 'UPGRADE')"), CheckConstraint("state = 'COMPLETED'"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    slot_id: Mapped[str] = mapped_column(String(32))
    room_id: Mapped[str] = mapped_column(String(32))
    level: Mapped[int] = mapped_column(Integer)
    previous_id: Mapped[str | None] = mapped_column(ForeignKey("building_room_versions.id", ondelete="RESTRICT"), nullable=True)
    origin: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[int] = mapped_column(Integer)
    completed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16))
    start_event_id: Mapped[str] = mapped_column(String(36))
    completion_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class BuildingMoraleCursor(Base):
    __tablename__ = "building_morale_cursors"
    __table_args__ = (CheckConstraint("observed_at >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    version_id: Mapped[str] = mapped_column(ForeignKey("building_morale_versions.id", ondelete="RESTRICT"))
    observed_at: Mapped[int] = mapped_column(Integer)
    frame: Mapped[dict] = mapped_column(JSON)
    production: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    state_hash: Mapped[str] = mapped_column(String(64))


class BuildingMoraleVersion(Base):
    __tablename__ = "building_morale_versions"
    __table_args__ = (UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND observed_at >= 0"),
        CheckConstraint("origin IN ('PREPARE', 'OBSERVE', 'INPUTS', 'ACTIVITY')"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    previous_id: Mapped[str | None] = mapped_column(ForeignKey("building_morale_versions.id", ondelete="RESTRICT"), nullable=True)
    origin: Mapped[str] = mapped_column(String(16))
    observed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class BuildingStaffVersion(Base):
    __tablename__ = "building_staff_versions"
    __table_args__ = (UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND after_version_sequence > 0 AND assigned_at >= 0"),
        CheckConstraint("origin IN ('ASSIGN', 'TRAINING_RELEASE')"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    after_version_sequence: Mapped[int] = mapped_column(Integer)
    room_version_id: Mapped[str] = mapped_column(ForeignKey("building_room_versions.id", ondelete="RESTRICT"))
    previous_id: Mapped[str | None] = mapped_column(ForeignKey("building_staff_versions.id", ondelete="RESTRICT"), nullable=True)
    origin: Mapped[str] = mapped_column(String(32))
    assigned_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class BuildingDiyVersion(Base):
    __tablename__ = "building_diy_versions"
    __table_args__ = (UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND after_version_sequence > 0 AND saved_at >= 0"),
        CheckConstraint("origin IN ('AUTO', 'SAVE')"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    slot_id: Mapped[str] = mapped_column(String(128))
    sequence: Mapped[int] = mapped_column(Integer)
    after_version_sequence: Mapped[int] = mapped_column(Integer)
    room_version_id: Mapped[str] = mapped_column(ForeignKey("building_room_versions.id", ondelete="RESTRICT"))
    previous_id: Mapped[str | None] = mapped_column(ForeignKey("building_diy_versions.id", ondelete="RESTRICT"), nullable=True)
    origin: Mapped[str] = mapped_column(String(8))
    saved_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class BuildingSlotClearing(Base):
    __tablename__ = "building_slot_clearings"
    __table_args__ = (UniqueConstraint("account_id", "sequence"), UniqueConstraint("account_id", "slot_id"),
        CheckConstraint("sequence > 0 AND after_version_sequence >= 0 AND cleared_at >= 0"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    slot_id: Mapped[str] = mapped_column(String(128))
    after_version_sequence: Mapped[int] = mapped_column(Integer)
    automatic_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("building_room_versions.id", ondelete="RESTRICT"), nullable=True, unique=True)
    cleared_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class NativeTrainingRoom(Base):
    __tablename__ = "native_training_rooms"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    slot_id: Mapped[str] = mapped_column(String(32))
    level: Mapped[int] = mapped_column(Integer)
    trainee_id: Mapped[int | None] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    last_observed_at: Mapped[int] = mapped_column(Integer)
    preparation_event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class AutoChessPoolChange(Base):
    __tablename__ = "autochess_pool_changes"
    __table_args__ = (
        UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND changed_at >= 0"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    sequence: Mapped[int] = mapped_column(Integer)
    activity_id: Mapped[str] = mapped_column(String(128))
    policy: Mapped[str] = mapped_column(String(64))
    data_hash: Mapped[str] = mapped_column(String(128))
    source_hash: Mapped[str] = mapped_column(String(64))
    changed_at: Mapped[int] = mapped_column(Integer)
    patch: Mapped[dict] = mapped_column(JSON)
    event_id: Mapped[str] = mapped_column(ForeignKey("domain_events.id", ondelete="RESTRICT"), unique=True)


class AutoChessTrainingSession(Base):
    __tablename__ = "autochess_training_sessions"
    __table_args__ = (
        UniqueConstraint("account_id", "request_id"),
        UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND started_at >= 0"),
        CheckConstraint("state IN ('OPEN', 'FINISHED')"),
        Index("one_open_autochess_training", "account_id", unique=True,
              sqlite_where=text("state = 'OPEN'")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    sequence: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[str] = mapped_column(String(128))
    policy: Mapped[str] = mapped_column(String(64))
    data_hash: Mapped[str] = mapped_column(String(128))
    activity_id: Mapped[str] = mapped_column(String(128))
    stage_id: Mapped[str] = mapped_column(String(128))
    mode_id: Mapped[str] = mapped_column(String(128))
    started_at: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    source: Mapped[dict] = mapped_column(JSON)
    start_event_id: Mapped[str] = mapped_column(ForeignKey("domain_events.id", ondelete="RESTRICT"), unique=True)
    native_context: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AutoChessTrainingFinish(Base):
    __tablename__ = "autochess_training_finishes"
    __table_args__ = (
        CheckConstraint("ended_at >= 0"),
        CheckConstraint("outcome IN ('CLEAR', 'FAILED', 'ABANDONED')"),
    )
    session_id: Mapped[str] = mapped_column(
        ForeignKey("autochess_training_sessions.id", ondelete="RESTRICT"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    ended_at: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    finish_event_id: Mapped[str] = mapped_column(ForeignKey("domain_events.id", ondelete="RESTRICT"), unique=True)
    native_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class TrainingJob(Base):
    __tablename__ = "training_jobs"
    __table_args__ = (
        UniqueConstraint("account_id", "operator_id", "skill_id", "target_level"),
        Index("one_running_training_per_account", "account_id", unique=True, sqlite_where=text("state = 'RUNNING'")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    room_slot: Mapped[str] = mapped_column(String(32))
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="RESTRICT"))
    char_id: Mapped[str] = mapped_column(String(96))
    skill_id: Mapped[str] = mapped_column(String(96))
    skill_index: Mapped[int] = mapped_column(Integer)
    initial_level: Mapped[int] = mapped_column(Integer)
    target_level: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int] = mapped_column(Integer)
    due_at: Mapped[int] = mapped_column(Integer)
    last_observed_at: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16))
    completed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_event_id: Mapped[str] = mapped_column(String(36), unique=True)
    completion_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class TrainingAssistVersion(Base):
    __tablename__ = "training_assist_versions"
    __table_args__ = (UniqueConstraint("account_id", "sequence"),
        CheckConstraint("sequence > 0 AND observed_at >= 0"),
        CheckConstraint("origin IN ('ADOPT', 'ASSIGN', 'START', 'COMPLETE')"))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    previous_id: Mapped[str | None] = mapped_column(
        ForeignKey("training_assist_versions.id", ondelete="RESTRICT"), nullable=True)
    origin: Mapped[str] = mapped_column(String(16))
    observed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class TrainingAssistJob(Base):
    __tablename__ = "training_assist_jobs"
    __table_args__ = (CheckConstraint("mode IN ('NEW', 'LEGACY')"),
        CheckConstraint("adopted_at >= 0 AND initial_due_at > adopted_at"))
    job_id: Mapped[str] = mapped_column(ForeignKey("training_jobs.id", ondelete="RESTRICT"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    version_id: Mapped[str] = mapped_column(ForeignKey("training_assist_versions.id", ondelete="RESTRICT"), unique=True)
    mode: Mapped[str] = mapped_column(String(8))
    adopted_at: Mapped[int] = mapped_column(Integer)
    initial_due_at: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class Mail(Base):
    __tablename__ = "mails"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text)
    sender: Mapped[str] = mapped_column(String(64), default="TerraLocal")
    rewards: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int | None] = mapped_column(Integer)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    claimed: Mapped[bool] = mapped_column(Boolean, default=False)


class NativeMailState(Base):
    __tablename__ = "mail_lifecycle_states"
    __table_args__ = (CheckConstraint("from_type IN (0, 1)"),
        CheckConstraint("received_at IS NULL OR received_at >= 0"),
        CheckConstraint("removed_at IS NULL OR removed_at >= 0"),
        CheckConstraint("expired_at IS NULL OR expired_at >= 0"))
    mail_id: Mapped[int] = mapped_column(ForeignKey("mails.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    from_type: Mapped[int] = mapped_column(default=0)
    legacy_claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    received_at: Mapped[int | None] = mapped_column(Integer)
    removed_at: Mapped[int | None] = mapped_column(Integer)
    expired_at: Mapped[int | None] = mapped_column(Integer)


class MailCollectionLink(Base):
    __tablename__ = "mail_collection_links"
    __table_args__ = (UniqueConstraint("account_id", "collection_id"),
        CheckConstraint("origin IN ('GM_STATIC','CAMPAIGN')"), CheckConstraint("linked_at >= 0"))
    mail_id: Mapped[int] = mapped_column(ForeignKey("mails.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    collection_id: Mapped[str] = mapped_column(String(96))
    origin: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str | None] = mapped_column(String(96))
    slot: Mapped[int | None] = mapped_column(Integer)
    policy: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    linked_at: Mapped[int] = mapped_column(Integer)


class MailCollectionUnlock(Base):
    __tablename__ = "mail_collection_unlocks"
    __table_args__ = (UniqueConstraint("mail_id"), CheckConstraint("unlocked_at >= 0"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    collection_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mail_id: Mapped[int] = mapped_column(ForeignKey("mail_collection_links.mail_id", ondelete="CASCADE"))
    policy: Mapped[str] = mapped_column(String(64))
    link_hash: Mapped[str] = mapped_column(String(64))
    unlocked_at: Mapped[int] = mapped_column(Integer)


class MailSupplyGrant(Base):
    __tablename__ = "mail_supply_grants"
    __table_args__ = (UniqueConstraint("consumable_id"),
        CheckConstraint("credited > 0 AND spent >= 0 AND expired >= 0"),
        CheckConstraint("spent + expired <= credited"), CheckConstraint("granted_at >= 0"))
    mail_id: Mapped[int] = mapped_column(ForeignKey("mails.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    consumable_id: Mapped[int] = mapped_column(ForeignKey("consumables.id"))
    policy: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    granted_at: Mapped[int] = mapped_column(Integer)
    credited: Mapped[int] = mapped_column(Integer)
    spent: Mapped[int] = mapped_column(default=0)
    expired: Mapped[int] = mapped_column(default=0)
    expired_at: Mapped[int | None] = mapped_column(Integer)


class MailAttachmentGrant(Base):
    __tablename__ = "mail_attachment_grants"
    __table_args__ = (CheckConstraint("ap_amount >= 0 AND ap_amount <= 2000000000"),
        CheckConstraint("granted_at IS NULL OR granted_at >= 0"))
    mail_id: Mapped[int] = mapped_column(ForeignKey("mails.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    policy: Mapped[str] = mapped_column(String(64))
    legacy: Mapped[bool] = mapped_column(Boolean, default=False)
    gamedata_hash: Mapped[str | None] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    granted_at: Mapped[int | None] = mapped_column(Integer)
    ap_amount: Mapped[int] = mapped_column(Integer, default=0)
    ap_before: Mapped[int | None] = mapped_column(Integer)
    ap_after: Mapped[int | None] = mapped_column(Integer)


class MailCampaignDelivery(Base):
    __tablename__ = "mail_campaign_deliveries"
    __table_args__ = (UniqueConstraint("mail_id"), CheckConstraint("slot >= 1 AND slot <= 366"),
        CheckConstraint("account_created_at >= 0 AND delivered_at >= account_created_at"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    mail_id: Mapped[int] = mapped_column(ForeignKey("mails.id", ondelete="CASCADE"))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    account_created_at: Mapped[int] = mapped_column(Integer)
    delivered_at: Mapped[int] = mapped_column(Integer)


class Friend(Base):
    __tablename__ = "friends"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    friend_uid: Mapped[str] = mapped_column(String(32), primary_key=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    profile: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class FriendSocialChange(Base):
    """Permanent relationship projection facts, including pre-existing local state."""

    __tablename__ = "friend_social_changes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    uid: Mapped[str] = mapped_column(String(32), index=True)
    actor_uid: Mapped[str] = mapped_column(String(32), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    occurred_at: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))
    data_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict] = mapped_column(JSON)
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    __table_args__ = (UniqueConstraint("uid", "sequence"), UniqueConstraint("uid", "event_id"),
        CheckConstraint("sequence > 0"), CheckConstraint("occurred_at >= 0"))


class LocalFriendRequest(Base):
    """A send fact survives resolution and deletion of either local account."""

    __tablename__ = "local_friend_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    recipient_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    sender_uid: Mapped[str] = mapped_column(String(32), index=True)
    recipient_uid: Mapped[str] = mapped_column(String(32), index=True)
    requested_at: Mapped[int] = mapped_column(Integer)
    data_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))
    definition: Mapped[dict] = mapped_column(JSON)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    state: Mapped[str] = mapped_column(String(16))
    resolved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolver_uid: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolution_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    __table_args__ = (CheckConstraint("sender_uid != recipient_uid"), CheckConstraint("requested_at >= 0"),
        CheckConstraint("state IN ('PENDING','ACCEPTED','REFUSED','SUPERSEDED')"),
        Index("uq_friend_pending_direction", "sender_uid", "recipient_uid", unique=True,
            sqlite_where=text("state = 'PENDING'")))


class SupportUnit(Base):
    __tablename__ = "support_units"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    slot: Mapped[int] = mapped_column(primary_key=True)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"))
    skill_index: Mapped[int] = mapped_column(default=0)
    module_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    template_state: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class AssistRefreshState(Base):
    __tablename__ = "assist_refresh_states"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    policy: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    period_start: Mapped[int] = mapped_column(Integer)
    generation: Mapped[int] = mapped_column(Integer)
    refreshed_at: Mapped[int] = mapped_column(Integer)
    allow_ask_at: Mapped[int] = mapped_column(Integer)


class AssistOffer(Base):
    """A bounded server-issued permission, separate from owned operators."""

    __tablename__ = "assist_offers"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("local_sessions.id", ondelete="CASCADE"))
    session_binding: Mapped[str] = mapped_column(String(64))
    provider_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    provider_uid: Mapped[str] = mapped_column(String(32))
    provider_slot: Mapped[int] = mapped_column(Integer)
    operator_id: Mapped[int] = mapped_column(ForeignKey("operators.id", ondelete="CASCADE"))
    policy: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    offer_hash: Mapped[str] = mapped_column(String(64))
    shared_data: Mapped[dict] = mapped_column(JSON)
    friend_profile: Mapped[dict] = mapped_column(JSON)
    is_friend: Mapped[bool] = mapped_column(Boolean)
    offered_at: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("account_id", "session_id", "provider_uid", "provider_slot", "offer_hash"),
        Index("ix_assist_offer_lookup", "account_id", "session_id", "provider_uid", "provider_slot"),
    )


class SocialCreditAccount(Base):
    __tablename__ = "social_credit_accounts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    definition: Mapped[dict] = mapped_column(JSON)
    rules_hash: Mapped[str] = mapped_column(String(64))
    initialized_at: Mapped[int] = mapped_column(Integer)
    last_at: Mapped[int] = mapped_column(Integer)
    last_period: Mapped[str] = mapped_column(String(10))
    first_overflow_used: Mapped[bool] = mapped_column(Boolean, default=False)


class SocialCreditBattle(Base):
    """Historical support evidence survives either actor's later deletion."""

    __tablename__ = "social_credit_battles"
    battle_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    receiver_id: Mapped[int] = mapped_column(Integer)
    receiver_uid: Mapped[str] = mapped_column(String(32))
    provider_id: Mapped[int] = mapped_column(Integer)
    provider_uid: Mapped[str] = mapped_column(String(32))
    source: Mapped[dict] = mapped_column(JSON)
    source_hash: Mapped[str] = mapped_column(String(64))
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    closed_period: Mapped[str | None] = mapped_column(String(10), nullable=True)
    stars: Mapped[int] = mapped_column(Integer, default=0)
    settlement: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    __table_args__ = (
        Index("ix_social_credit_receiver_period", "receiver_uid", "closed_period"),
        Index("ix_social_credit_provider_period", "provider_uid", "closed_period"),
        CheckConstraint("stars >= 0 AND stars <= 3"),
    )


class SocialCreditClaim(Base):
    __tablename__ = "social_credit_claims"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    claimed_at: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("amount > 0"),)


class SocialCreditRollover(Base):
    __tablename__ = "social_credit_rollovers"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class SocialShopAccount(Base):
    __tablename__ = "social_shop_accounts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    uid: Mapped[str] = mapped_column(String(32))
    definition: Mapped[dict] = mapped_column(JSON)
    catalog_hash: Mapped[str] = mapped_column(String(64))
    initialized_at: Mapped[int] = mapped_column(Integer)
    last_at: Mapped[int] = mapped_column(Integer)
    last_period: Mapped[str] = mapped_column(String(10))
    spent: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (CheckConstraint("spent >= 0 AND spent <= 2000000000"),)


class SocialShopDay(Base):
    __tablename__ = "social_shop_days"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(10), primary_key=True)
    created_at: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class SocialShopPurchase(Base):
    __tablename__ = "social_shop_purchases"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    good_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    period: Mapped[str] = mapped_column(String(10))
    sequence: Mapped[int] = mapped_column(Integer)
    purchased_at: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (
        UniqueConstraint("account_id", "sequence"),
        Index("ix_social_shop_purchase_day", "account_id", "period"),
        CheckConstraint("sequence > 0 AND amount > 0 AND amount <= 2000000000"),
    )


class ShopState(Base):
    __tablename__ = "shop_states"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    shop_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    offer_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    period: Mapped[str] = mapped_column(String(32), primary_key=True)
    bought: Mapped[int] = mapped_column(default=0)


class ShopCatalogCycle(Base):
    """Immutable admitted supply definition, independent of account purchases."""

    __tablename__ = "shop_catalog_cycles"
    shop_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    period: Mapped[str] = mapped_column(String(32), primary_key=True)
    definition_hash: Mapped[str] = mapped_column(String(64))


class ShopProgress(Base):
    __tablename__ = "shop_progress"
    __table_args__ = (CheckConstraint('"order" >= 1'), CheckConstraint('count IN (0, 1)'))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    shop_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    progress_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    period: Mapped[str] = mapped_column(String(32), primary_key=True)
    order: Mapped[int] = mapped_column(default=1)
    count: Mapped[int] = mapped_column(default=0)


class LowShopProgress(Base):
    __tablename__ = "low_shop_progress"
    __table_args__ = (CheckConstraint('lgg_cost_total >= 0 AND lgg_cost_total <= 2000000000'),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    period: Mapped[str] = mapped_column(String(32), primary_key=True)
    cur_group_id: Mapped[str] = mapped_column(String(96))
    lgg_cost_total: Mapped[int] = mapped_column(default=0)


class PurchaseHistory(Base):
    __tablename__ = "purchase_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    shop_id: Mapped[str] = mapped_column(String(96))
    offer_id: Mapped[str] = mapped_column(String(96))
    count: Mapped[int] = mapped_column(Integer)
    cost: Mapped[dict[str, Any]] = mapped_column(JSON)
    purchased_at: Mapped[int] = mapped_column(Integer)


class LocalOrder(Base):
    """Local fulfillment queue. No financial authorization or official order IDs."""

    __tablename__ = "local_orders"
    __table_args__ = (CheckConstraint("state IN ('READY', 'CONFIRMED', 'CANCELLED')"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(96))
    state: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[int | None] = mapped_column(Integer)


class LocalCashOrder(Base):
    """Server-authored virtual quote; a client callback never sets rewards."""

    __tablename__ = "local_cash_orders"
    __table_args__ = (ForeignKeyConstraint(
        ["account_id", "order_id"], ["local_orders.account_id", "local_orders.order_id"],
        ondelete="CASCADE"),)
    account_id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    client_profile: Mapped[str] = mapped_column(String(96))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    offer: Mapped[dict[str, Any]] = mapped_column(JSON)
    quote_hash: Mapped[str] = mapped_column(String(64))
    callback_secret_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(Integer)
    approved_at: Mapped[int | None] = mapped_column(Integer)
    fulfillment: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class LocalCashClaim(Base):
    """Client acknowledgment is separate from durable originite fulfillment."""

    __tablename__ = "local_cash_claims"
    __table_args__ = (ForeignKeyConstraint(
        ["account_id", "order_id"], ["local_cash_orders.account_id", "local_cash_orders.order_id"],
        ondelete="CASCADE"),)
    account_id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    acknowledged_at: Mapped[int] = mapped_column(Integer)


class LocalPackOrder(Base):
    """GP quote snapshot and fulfillment, separate from originite bonuses."""

    __tablename__ = "local_pack_orders"
    __table_args__ = (ForeignKeyConstraint(
        ["account_id", "order_id"], ["local_orders.account_id", "local_orders.order_id"],
        ondelete="CASCADE"),)
    account_id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    client_profile: Mapped[str] = mapped_column(String(96))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    offer: Mapped[dict[str, Any]] = mapped_column(JSON)
    period: Mapped[str] = mapped_column(String(32))
    quote_hash: Mapped[str] = mapped_column(String(64))
    callback_secret_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(Integer)
    approved_at: Mapped[int | None] = mapped_column(Integer)
    fulfillment: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class LocalPackClaim(Base):
    __tablename__ = "local_pack_claims"
    __table_args__ = (ForeignKeyConstraint(
        ["account_id", "order_id"], ["local_pack_orders.account_id", "local_pack_orders.order_id"],
        ondelete="CASCADE"),)
    account_id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    acknowledged_at: Mapped[int] = mapped_column(Integer)


class EventProgress(Base):
    __tablename__ = "event_progress"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    key: Mapped[str] = mapped_column(String(96), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)


class RogueTopicAccount(Base):
    __tablename__ = "rlv2_accounts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    pinned: Mapped[str | None] = mapped_column(String(128))
    initialized_at: Mapped[int] = mapped_column(Integer)


class RogueTopicOuter(Base):
    __tablename__ = "rlv2_topics"
    account_id: Mapped[int] = mapped_column(ForeignKey("rlv2_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    topic_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # One bounded theme object, never a whole-player or current-run snapshot.
    state: Mapped[dict[str, Any]] = mapped_column(JSON)


class RogueTopicRun(Base):
    __tablename__ = "rlv2_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("rlv2_accounts.account_id", ondelete="CASCADE"))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    topic_id: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(24))
    grade: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(24))
    seed: Mapped[int] = mapped_column(Integer)
    hp: Mapped[int] = mapped_column(Integer)
    hp_max: Mapped[int] = mapped_column(Integer)
    shield: Mapped[int] = mapped_column(Integer)
    gold: Mapped[int] = mapped_column(Integer)
    hope_max: Mapped[int] = mapped_column(Integer)
    hope_cost: Mapped[int] = mapped_column(Integer)
    squad_capacity: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    max_level: Mapped[int] = mapped_column(Integer)
    exp: Mapped[int] = mapped_column(Integer)
    band_id: Mapped[str | None] = mapped_column(String(128))
    recruit_group: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[int] = mapped_column(Integer)
    ended_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        Index("uq_rlv2_active_run", "account_id", unique=True, sqlite_where=text("ended_at IS NULL")),
        CheckConstraint("grade >= 0 AND seed >= 0 AND hp >= 0 AND hp_max >= 0 AND shield >= 0 AND gold >= 0 "
                        "AND hope_cost >= 0 AND hope_max >= hope_cost AND squad_capacity >= 0 "
                        "AND level >= 1 AND max_level >= level AND exp >= 0", name="rlv2_run_values"),
        CheckConstraint("state IN ('INIT_RELIC','INIT_GROUP','INIT_RECRUIT','MAP_READY','ABANDONED','SETTLED')",
                        name="rlv2_run_state"),
    )


class RogueRunClosure(Base):
    """Explicit give-up intent, retained independently of reward confirmation."""

    __tablename__ = "rlv2_run_closures"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    rule_hash: Mapped[str] = mapped_column(String(64))
    facts: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("created_at >= 0", name="rlv2_closure_time"),)


class RogueGameSettlement(Base):
    """One acknowledged exploration; immutable result and owned progress ledger."""

    __tablename__ = "rlv2_game_settlements"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    rule_hash: Mapped[str] = mapped_column(String(64))
    facts: Mapped[dict[str, Any]] = mapped_column(JSON)
    before: Mapped[dict[str, Any]] = mapped_column(JSON)
    after: Mapped[dict[str, Any]] = mapped_column(JSON)
    response: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("created_at >= 0", name="rlv2_game_settle_time"),)


class RogueRunEvent(Base):
    __tablename__ = "rlv2_events"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    completed_at: Mapped[int | None] = mapped_column(Integer)


class RogueRunRelic(Base):
    __tablename__ = "rlv2_relics"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[str] = mapped_column(String(128))
    count: Mapped[int] = mapped_column(Integer)
    layer: Mapped[int] = mapped_column(Integer)
    acquired_at: Mapped[int] = mapped_column(Integer)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (CheckConstraint("count > 0 AND layer >= 0", name="rlv2_relic_values"),)


class RogueRunTicket(Base):
    __tablename__ = "rlv2_tickets"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[str] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[int] = mapped_column(Integer)
    elite_pool: Mapped[list[str]] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    direct_pool: Mapped[list[str]] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    __table_args__ = (CheckConstraint("state IN ('CREATE','ACTIVE','DONE')", name="rlv2_ticket_state"),)


class RogueRecruitOption(Base):
    __tablename__ = "rlv2_recruit_options"
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ticket_ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_operator_id: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    hope_cost: Mapped[int] = mapped_column(Integer)
    character: Mapped[dict[str, Any]] = mapped_column(JSON)
    target_char_ordinal: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "ticket_ordinal"], ["rlv2_tickets.run_id", "rlv2_tickets.ordinal"],
                             ondelete="CASCADE"),
        CheckConstraint("ordinal >= 0 AND hope_cost >= 0 AND kind IN ('NORMAL','THIRD_LOW','UPGRADE','UPGRADE_PAID','FREE','THIRD','DIRECT')",
                        name="rlv2_option_values"),
        CheckConstraint("kind!='FREE' OR (hope_cost=0 AND source_operator_id IS NULL)", name="rlv2_free_source"),
        CheckConstraint("kind!='THIRD' OR (hope_cost=0 AND source_operator_id IS NULL)", name="rlv2_elite_source"),
        CheckConstraint("kind!='DIRECT' OR source_operator_id>0 AND source_operator_id IS NOT NULL", name="rlv2_direct_source"),
        CheckConstraint("(kind='UPGRADE' AND target_char_ordinal IS NOT NULL AND target_char_ordinal >= 1 AND hope_cost=0) OR "
                        "(kind='UPGRADE_PAID' AND target_char_ordinal IS NOT NULL AND target_char_ordinal >= 1 AND hope_cost>0) OR "
                        "(kind NOT IN ('UPGRADE','UPGRADE_PAID') AND target_char_ordinal IS NULL)", name="rlv2_upgrade_target"),
    )


class RogueRunChar(Base):
    __tablename__ = "rlv2_chars"
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_ordinal: Mapped[int] = mapped_column(Integer)
    option_ordinal: Mapped[int] = mapped_column(Integer)
    training: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    __table_args__ = (
        ForeignKeyConstraint(["run_id", "ticket_ordinal", "option_ordinal"],
                             ["rlv2_recruit_options.run_id", "rlv2_recruit_options.ticket_ordinal",
                              "rlv2_recruit_options.ordinal"], ondelete="CASCADE"),
        UniqueConstraint("run_id", "ticket_ordinal", name="uq_rlv2_ticket_character"),
        CheckConstraint("ordinal >= 1", name="rlv2_character_index"),
    )


class RogueMapDraft(Base):
    """Versioned first-floor or explicit floor-sequence recipe; not a cursor."""

    __tablename__ = "rlv2_map_drafts"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    seed: Mapped[int] = mapped_column(Integer)
    plan: Mapped[dict[str, Any]] = mapped_column(JSON)
    plan_hash: Mapped[str] = mapped_column(String(64))
    graph: Mapped[dict[str, Any]] = mapped_column(JSON)
    prepared_at: Mapped[int] = mapped_column(Integer)
    activated_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("prepared_at >= 0 AND seed >= 0", name="rlv2_map_draft_values"),)


class RogueFloorCursor(Base):
    """Owned cursor and append-only completed-floor bindings; maps stay immutable."""

    __tablename__ = "rlv2_floor_cursors"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    map_hash: Mapped[str] = mapped_column(String(64))
    zone_index: Mapped[int] = mapped_column(Integer)
    activated_at: Mapped[int] = mapped_column(Integer)
    journal: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    rule_hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("zone_index >= 1 AND activated_at >= 0", name="rlv2_floor_cursor_values"),)


class RogueSceneVisit(Base):
    """Immutable node assignment plus ordered, owned scene decisions."""

    __tablename__ = "rlv2_scene_visits"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    zone_index: Mapped[int] = mapped_column(Integer)
    node_x: Mapped[int] = mapped_column(Integer)
    node_y: Mapped[int] = mapped_column(Integer)
    program_id: Mapped[str] = mapped_column(String(128))
    policy_version: Mapped[str] = mapped_column(String(64))
    rule_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    before: Mapped[dict[str, Any]] = mapped_column(JSON)
    recruit_count: Mapped[int | None] = mapped_column(Integer)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    prepared_at: Mapped[int] = mapped_column(Integer)
    entered_at: Mapped[int | None] = mapped_column(Integer)
    ended_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("run_id", "zone_index", "node_x", "node_y", name="uq_rlv2_scene_node"),
        CheckConstraint("zone_index >= 1 AND node_x >= 0 AND node_y >= 0 AND prepared_at >= 0",
                        name="rlv2_scene_values"),
        CheckConstraint("state IN ('PREPARED','ACTIVE','FINISHED','ABANDONED')", name="rlv2_scene_state"),
    )


class RogueShopVisit(Base):
    """Owned immutable shop quote and append-only purchase bindings."""

    __tablename__ = "rlv2_shop_visits"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    zone_index: Mapped[int] = mapped_column(Integer)
    node_x: Mapped[int] = mapped_column(Integer)
    node_y: Mapped[int] = mapped_column(Integer)
    quote: Mapped[dict[str, Any]] = mapped_column(JSON)
    rule_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    before: Mapped[dict[str, Any]] = mapped_column(JSON)
    first_ticket: Mapped[int | None] = mapped_column(Integer)
    purchases: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    prepared_at: Mapped[int] = mapped_column(Integer)
    entered_at: Mapped[int | None] = mapped_column(Integer)
    ended_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("run_id", "zone_index", "node_x", "node_y", name="uq_rlv2_shop_node"),
        CheckConstraint("zone_index >= 1 AND node_x >= 0 AND node_y >= 0 AND prepared_at >= 0",
                        name="rlv2_shop_values"),
        CheckConstraint("state IN ('PREPARED','ACTIVE','FINISHED','ABANDONED')", name="rlv2_shop_state"),
    )


class RogueBankWallet(Base):
    """First-theme authoritative balance folded from owned bank visit journals."""

    __tablename__ = "rlv2_bank_wallets"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    state: Mapped[dict[str, Any]] = mapped_column(JSON)
    visits: Mapped[int] = mapped_column(Integer)
    head_hash: Mapped[str] = mapped_column(String(64))
    awards: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    __table_args__ = (CheckConstraint("visits >= 0", name="rlv2_bank_wallet_values"),)


class RogueBankVisit(Base):
    """Explicit bank plan and the shared financial log for one owned shop."""

    __tablename__ = "rlv2_bank_visits"
    visit_id: Mapped[str] = mapped_column(ForeignKey("rlv2_shop_visits.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"))
    policy_version: Mapped[str] = mapped_column(String(64))
    plan: Mapped[dict[str, Any]] = mapped_column(JSON)
    plan_hash: Mapped[str] = mapped_column(String(64))
    prepared_at: Mapped[int] = mapped_column(Integer)
    ordinal: Mapped[int | None] = mapped_column(Integer)
    before_bank: Mapped[dict[str, Any]] = mapped_column(JSON)
    faulted_before: Mapped[bool | None] = mapped_column(Boolean)
    journal: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("account_id", "ordinal", name="uq_rlv2_bank_visit_order"),
        CheckConstraint("prepared_at >= 0 AND (ordinal IS NULL OR ordinal >= 0)", name="rlv2_bank_visit_values"),
    )


class RogueBattle(Base):
    __tablename__ = "rlv2_battles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"))
    session_id: Mapped[int] = mapped_column(ForeignKey("local_sessions.id"))
    session_binding: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    zone_index: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    node_x: Mapped[int] = mapped_column(Integer)
    node_y: Mapped[int] = mapped_column(Integer)
    stage_id: Mapped[str] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(16))
    seed: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int] = mapped_column(Integer)
    ended_at: Mapped[int | None] = mapped_column(Integer)
    login_time: Mapped[int] = mapped_column(Integer)
    request_hash: Mapped[str] = mapped_column(String(64))
    squad: Mapped[list[dict[str, Any] | None]] = mapped_column(JSON)
    roster_revisions: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, server_default=text("'{}'"))
    __table_args__ = (
        Index("uq_rlv2_account_active_battle", "account_id", unique=True, sqlite_where=text("state='STARTED'")),
        UniqueConstraint("run_id", "zone_index", "node_x", "node_y", name="uq_rlv2_battle_node"),
        CheckConstraint("state IN ('STARTED','FINISHED','ABANDONED')", name="rlv2_battle_state"),
        CheckConstraint("zone_index >= 1 AND node_x >= 0 AND node_y >= 0 AND seed >= 0 AND seed <= 2147483647 "
                        "AND started_at >= 0 AND login_time >= 0", name="rlv2_battle_values"),
    )


class RogueBattleLootPlan(Base):
    """Immutable server-authored extra loot, fixed before the node starts."""

    __tablename__ = "rlv2_battle_loot_plans"
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"), primary_key=True)
    zone_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_x: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_y: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    policy_version: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    map_hash: Mapped[str] = mapped_column(String(64))
    stage_id: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32))
    spec: Mapped[dict[str, Any]] = mapped_column(JSON)
    rule_hash: Mapped[str] = mapped_column(String(64))
    prepared_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        CheckConstraint("zone_index >= 1 AND node_x >= 0 AND node_y >= 0 AND prepared_at >= 0", name="rlv2_loot_plan_values"),
    )


class RogueBattleSettlement(Base):
    """One battle's normalized result, independent loot and claim audit.

    Never stores encrypted telemetry/auth fields or a whole-player snapshot.
    Facts/effects/loot are immutable; claims and acknowledgement are monotone.
    """

    __tablename__ = "rlv2_battle_settlements"
    battle_id: Mapped[str] = mapped_column(ForeignKey("rlv2_battles.id", ondelete="CASCADE"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("rlv2_runs.id", ondelete="CASCADE"))
    ordinal: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[str] = mapped_column(String(64))
    rule_hash: Mapped[str] = mapped_column(String(64))
    facts: Mapped[dict[str, Any]] = mapped_column(JSON)
    effects: Mapped[dict[str, Any]] = mapped_column(JSON)
    loot: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    claims: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    # Original bounded journal/snapshot, loaded only for explicit inspection.
    # Ordinary sync never serializes these archives into playerDataDelta.
    records: Mapped[dict[str, object]] = mapped_column(JSON, deferred=True)
    created_at: Mapped[int] = mapped_column(Integer)
    completed_at: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("run_id", "ordinal", name="uq_rlv2_settlement_order"),
        CheckConstraint("ordinal >= 0 AND created_at >= 0", name="rlv2_settlement_values"),
    )


class RoguelikeRun(Base):
    __tablename__ = "roguelike_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    topic_id: Mapped[str] = mapped_column(String(96))
    state: Mapped[str] = mapped_column(String(16))
    seed: Mapped[int] = mapped_column(Integer)
    floor: Mapped[int] = mapped_column(default=1)
    hp: Mapped[int] = mapped_column(default=1)
    hope: Mapped[int] = mapped_column(default=0)
    coins: Mapped[int] = mapped_column(default=0)
    current_node: Mapped[str | None] = mapped_column(String(96))
    created_at: Mapped[int] = mapped_column(Integer)


class RogueNode(Base):
    __tablename__ = "rogue_nodes"
    run_id: Mapped[str] = mapped_column(ForeignKey("roguelike_runs.id", ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    visited: Mapped[bool] = mapped_column(Boolean, default=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)


class RogueInventory(Base):
    __tablename__ = "rogue_inventory"
    run_id: Mapped[str] = mapped_column(ForeignKey("roguelike_runs.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(96), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    count: Mapped[int] = mapped_column(default=1)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)


class CrisisV2Account(Base):
    __tablename__ = "crisis_v2_accounts"
    __table_args__ = (CheckConstraint("shop_coin >= 0 AND new_record_ts >= 0 AND next_refresh_ts >= 0"),)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    current_season: Mapped[str] = mapped_column(String(160), default="")
    new_record_ts: Mapped[int] = mapped_column(Integer, default=0)
    next_refresh_ts: Mapped[int] = mapped_column(Integer, default=0)
    shop_coin: Mapped[int] = mapped_column(Integer, default=0)
    shop_info: Mapped[list] = mapped_column(JSON, default=list)
    shop_progress: Mapped[dict] = mapped_column(JSON, default=dict)
    initialized_at: Mapped[int] = mapped_column(Integer)


class CrisisV2Season(Base):
    __tablename__ = "crisis_v2_seasons"
    __table_args__ = (CheckConstraint("coin >= 0 AND assist_count >= 0 AND assist_max_points >= 0"),)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("crisis_v2_accounts.account_id", ondelete="CASCADE"), primary_key=True)
    season_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    coin: Mapped[int] = mapped_column(Integer, default=0)
    assist_count: Mapped[int] = mapped_column(Integer, default=0)
    assist_max_points: Mapped[int] = mapped_column(Integer, default=0)
    assist_chars: Mapped[list] = mapped_column(JSON, default=list)


class CrisisV2MapProgress(Base):
    __tablename__ = "crisis_v2_maps"
    __table_args__ = (
        ForeignKeyConstraint(["account_id", "season_id"],
                             ["crisis_v2_seasons.account_id", "crisis_v2_seasons.season_id"], ondelete="CASCADE"),
        CheckConstraint("kind IN ('PERMANENT','TEMPORARY')"),
    )
    account_id: Mapped[int] = mapped_column(primary_key=True)
    season_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    map_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    cleared: Mapped[bool] = mapped_column(Boolean, default=False)
    score_total: Mapped[list] = mapped_column(JSON, default=lambda: [0] * 6)
    score_single: Mapped[list] = mapped_column(JSON, default=lambda: [0] * 6)
    runes: Mapped[dict] = mapped_column(JSON, default=dict)
    challenges: Mapped[dict] = mapped_column(JSON, default=dict)
    extra_runes: Mapped[dict] = mapped_column(JSON, default=dict)
    rune_packs: Mapped[dict] = mapped_column(JSON, default=dict)
    rewards: Mapped[dict] = mapped_column(JSON, default=dict)
    comments: Mapped[list] = mapped_column(JSON, default=list)


class CrisisV2Battle(Base):
    __tablename__ = "crisis_v2_battles"
    __table_args__ = (
        ForeignKeyConstraint(["account_id", "season_id", "map_id"],
            ["crisis_v2_maps.account_id", "crisis_v2_maps.season_id", "crisis_v2_maps.map_id"], ondelete="CASCADE"),
    )
    # The common parent provides the account-wide one_active_battle index.
    battle_id: Mapped[str] = mapped_column(ForeignKey("battle_sessions.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int] = mapped_column(index=True)
    season_id: Mapped[str] = mapped_column(String(160))
    map_id: Mapped[str] = mapped_column(String(160))
    level_id: Mapped[str] = mapped_column(String(160))
    policy_version: Mapped[str] = mapped_column(String(64))
    gamedata_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    map_hash: Mapped[str] = mapped_column(String(64))
    challenge_hash: Mapped[str] = mapped_column(String(64))
    # Bounded map inputs and derived selection, never an entire player save.
    selection: Mapped[dict] = mapped_column(JSON)
    start_hash: Mapped[str] = mapped_column(String(64))


class GachaExchangeCatalog(Base):
    __tablename__ = "gacha_exchange_catalogs"
    shop_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    period: Mapped[str] = mapped_column(String(96), primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("shop_id IN ('LMTGS','EPGS')", name="gacha_exchange_shop"),)


class GachaExchangePurchase(Base):
    __tablename__ = "gacha_exchange_purchases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    shop_id: Mapped[str] = mapped_column(String(8))
    period: Mapped[str] = mapped_column(String(96))
    good_id: Mapped[str] = mapped_column(String(96))
    count: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        ForeignKeyConstraint(["shop_id", "period"],
                             ["gacha_exchange_catalogs.shop_id", "gacha_exchange_catalogs.period"]),
        CheckConstraint("shop_id IN ('LMTGS','EPGS') AND count > 0 AND count <= 2000000000 "
                        "AND unit_price > 0 AND unit_price <= 2000000000 "
                        "AND created_at >= 0 AND created_at <= 253402271999", name="gacha_exchange_purchase_values"),
    )


class ServerClockState(Base):
    __tablename__ = "server_clock"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    mode: Mapped[str] = mapped_column(String(16), default="realtime")
    fixed_at: Mapped[int | None] = mapped_column(Integer)
    offset: Mapped[int] = mapped_column(default=0)


class Receipt(Base):
    __tablename__ = "receipts"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)


class DomainEvent(Base):
    __tablename__ = "domain_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    occurred_at: Mapped[int] = mapped_column(Integer)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(64))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    action: Mapped[str] = mapped_column(String(96))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[int] = mapped_column(Integer)


class BuildingWorkshopCraft(Base):
    __tablename__ = 'building_workshop_crafts'
    __table_args__ = (UniqueConstraint('account_id', 'sequence'),
        CheckConstraint('sequence > 0 AND times > 0 AND processed_at >= 0 AND room_cut > 0 AND staff_cut >= 0'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    formula_id: Mapped[str] = mapped_column(String(128))
    times: Mapped[int] = mapped_column(Integer)
    processed_at: Mapped[int] = mapped_column(Integer)
    room_cut: Mapped[int] = mapped_column(Integer)
    staff_cut: Mapped[int] = mapped_column(Integer)
    room_version_id: Mapped[str] = mapped_column(ForeignKey('building_room_versions.id', ondelete='RESTRICT'))
    staff_version_id: Mapped[str | None] = mapped_column(ForeignKey('building_staff_versions.id', ondelete='RESTRICT'), nullable=True)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)


class BuildingClueGrant(Base):
    __tablename__ = 'building_clue_grants'
    __table_args__ = (UniqueConstraint('account_id', 'origin', 'source_ref'), UniqueConstraint('account_id', 'sequence'),
        CheckConstraint("origin IN ('DAILY','SEARCH','GIFT')"), CheckConstraint('offered_at >= 0 AND sequence > 0'))
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), primary_key=True)
    clue_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer)
    owner_uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    source_identity: Mapped[str] = mapped_column(String(128))
    origin: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(String(128))
    room_version_id: Mapped[str] = mapped_column(ForeignKey('building_room_versions.id', ondelete='RESTRICT'))
    offered_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)


class BuildingClueClaim(Base):
    __tablename__ = 'building_clue_claims'
    __table_args__ = (ForeignKeyConstraint(['account_id', 'clue_id'],
        ['building_clue_grants.account_id', 'building_clue_grants.clue_id'], ondelete='RESTRICT'),
        UniqueConstraint('account_id', 'sequence'), CheckConstraint("pool IN ('OWN','RECEIVED')"),
        CheckConstraint('claimed_at >= 0 AND sequence > 0'))
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), primary_key=True)
    clue_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer)
    pool: Mapped[str] = mapped_column(String(16))
    claimed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)


class BuildingClueBoardChange(Base):
    __tablename__ = 'building_clue_board_changes'
    __table_args__ = (ForeignKeyConstraint(['account_id', 'clue_id'],
        ['building_clue_claims.account_id', 'building_clue_claims.clue_id'], ondelete='RESTRICT'),
        UniqueConstraint('account_id', 'sequence'), CheckConstraint("action IN ('PUT','TAKE')"),
        CheckConstraint('sequence > 0 AND changed_at >= 0'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(8))
    clue_type: Mapped[str] = mapped_column(String(96))
    clue_id: Mapped[str] = mapped_column(String(128))
    room_version_id: Mapped[str] = mapped_column(ForeignKey('building_room_versions.id', ondelete='RESTRICT'))
    changed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)


class BuildingClueRecycle(Base):
    __tablename__ = 'building_clue_recycles'
    __table_args__ = (ForeignKeyConstraint(['account_id', 'clue_id'],
        ['building_clue_claims.account_id', 'building_clue_claims.clue_id'], ondelete='RESTRICT'),
        UniqueConstraint('account_id', 'sequence'), UniqueConstraint('account_id', 'clue_id'),
        CheckConstraint('sequence > 0 AND claim_cut > 0 AND board_cut >= 0 AND exchange_cut >= 0'),
        CheckConstraint('recycled_at >= 0 AND amount >= 0'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    owner_uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    source_identity: Mapped[str] = mapped_column(String(128))
    clue_id: Mapped[str] = mapped_column(String(128))
    room_version_id: Mapped[str] = mapped_column(ForeignKey('building_room_versions.id', ondelete='RESTRICT'))
    recycled_at: Mapped[int] = mapped_column(Integer)
    claim_cut: Mapped[int] = mapped_column(Integer)
    board_cut: Mapped[int] = mapped_column(Integer)
    exchange_cut: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)


class BuildingVisit(Base):
    __tablename__ = 'building_visits'
    __table_args__ = (UniqueConstraint('visitor_uid', 'sequence'),
        UniqueConstraint('visitor_uid', 'rewarded_exchange_id'),
        CheckConstraint('sequence > 0 AND visited_at >= 0 AND amount >= 0'),
        CheckConstraint('visitor_uid <> host_uid'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    host_account_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    visitor_uid: Mapped[str] = mapped_column(String(32), index=True)
    host_uid: Mapped[str] = mapped_column(String(32), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    visited_at: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    rewarded_exchange_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Immutable facts survive account deletion; all remaining live bindings are checked.
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)


class BuildingMeetingExchange(Base):
    __tablename__ = 'building_meeting_exchanges'
    __table_args__ = (UniqueConstraint('account_id', 'sequence'), UniqueConstraint('account_id', 'board_cut'),
        CheckConstraint('sequence > 0 AND claim_cut > 0 AND board_cut > 0'),
        CheckConstraint('started_at >= 0 AND ends_at > started_at'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    owner_uid: Mapped[str] = mapped_column(String(32))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    source_identity: Mapped[str] = mapped_column(String(128))
    room_version_id: Mapped[str] = mapped_column(ForeignKey('building_room_versions.id', ondelete='RESTRICT'))
    started_at: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[int] = mapped_column(Integer)
    claim_cut: Mapped[int] = mapped_column(Integer)
    board_cut: Mapped[int] = mapped_column(Integer)
    clues: Mapped[dict[str, str]] = mapped_column(JSON)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)


class BuildingMeetingExchangeClaim(Base):
    __tablename__ = 'building_meeting_exchange_claims'
    exchange_id: Mapped[str] = mapped_column(ForeignKey('building_meeting_exchanges.id', ondelete='RESTRICT'), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), index=True)
    claimed_at: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)
    __table_args__ = (CheckConstraint('claimed_at >= 0 AND amount >= 0'),)


class BuildingClueTransfer(Base):
    __tablename__ = 'building_clue_transfers'
    __table_args__ = (UniqueConstraint('sender_uid', 'sequence'),
        UniqueConstraint('sender_uid', 'original_clue_id'), UniqueConstraint('recipient_uid', 'gift_clue_id'),
        CheckConstraint('sender_uid <> recipient_uid'),
        CheckConstraint('sequence > 0 AND sent_at >= 0 AND claim_cut > 0 AND board_cut >= 0 AND exchange_cut >= 0'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    recipient_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    sender_uid: Mapped[str] = mapped_column(String(32), index=True)
    recipient_uid: Mapped[str] = mapped_column(String(32), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    original_clue_id: Mapped[str] = mapped_column(String(128))
    gift_clue_id: Mapped[str] = mapped_column(String(128))
    sent_at: Mapped[int] = mapped_column(Integer)
    claim_cut: Mapped[int] = mapped_column(Integer)
    board_cut: Mapped[int] = mapped_column(Integer)
    exchange_cut: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    delivery_event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)


class BuildingClueReceiveBaseline(Base):
    __tablename__ = 'building_clue_receive_baselines'
    uid: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    claim_cut: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (CheckConstraint('claim_cut >= 0 AND observed_at >= 0'),)


class BuildingClueReceiveReward(Base):
    __tablename__ = 'building_clue_receive_rewards'
    uid: Mapped[str] = mapped_column(String(32), primary_key=True)
    claim_sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey('accounts.id', ondelete='SET NULL'), nullable=True, index=True)
    clue_id: Mapped[str] = mapped_column(String(128))
    claimed_at: Mapped[int] = mapped_column(Integer)
    day: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    definition: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (UniqueConstraint('uid', 'clue_id'), UniqueConstraint('uid', 'day', 'rank'),
        CheckConstraint('claim_sequence > 0 AND claimed_at >= 0 AND rank > 0 AND amount >= 0'))


class BuildingNaturalSource(Base):
    __tablename__ = 'building_natural_sources'
    __table_args__ = (CheckConstraint('initialized_at >= 0'),)
    account_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True)
    uid: Mapped[str] = mapped_column(String(64))
    data_hash: Mapped[str] = mapped_column(String(64))
    catalog_hash: Mapped[str] = mapped_column(String(64))
    initialized_at: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[str] = mapped_column(ForeignKey('domain_events.id', ondelete='RESTRICT'), unique=True)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    definition_hash: Mapped[str] = mapped_column(String(64))


class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[int | None] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(default=0)


Index("one_active_battle", BattleSession.account_id, unique=True, sqlite_where=BattleSession.state == "STARTED")
