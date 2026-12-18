"""Session-bound authority for the exact support candidates actually returned.

Thirty-minute expiry, a 1024-offer session budget, and revocation after a
publisher removes/replaces its unit are explicit local policies. These grants
do not enable borrowing into a battle or prove official growth-limit rules.
"""

import copy
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from types import SimpleNamespace

from pydantic import Field
from sqlalchemy import delete, func, select

from terralocal.server.api.schemas import Command
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operator_limits import maximum_trust
from terralocal.server.domain.operators import check_condition
from terralocal.server.domain.sessions import battle_binding
from terralocal.server.gamedata.friend_assists import rules
from terralocal.server.gamedata.repository import SHA256, canonical, fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.protocol.crisis_v2_snapshots import SharedCharWire
from terralocal.server.protocol.crisis_v2_state import Count, Key

POLICY = "local-session-support-offer-v1"
LIFETIME = 30 * 60
MAX_OFFERS = 1024
MAX_PAYLOAD_BYTES = 64 * 1024
PROFILE_FIELDS = frozenset({"uid", "nickName", "nickNumber", "serverName", "level", "lastOnlineTime",
    "recentVisited", "avatar", "secretary", "secretarySkinId", "secretarySkinSp"})


class OfferedChar(SharedCharWire):
    currentTmpl: Key | None = None
    # SharedCharWire already bounds and validates the independently typed map.
    crisisRecord: dict[Key, Count] = Field(default_factory=dict, max_length=4096)
    crisisV2Record: dict[Key, Count] = Field(default_factory=dict, max_length=4096)


class PublicAvatar(Command):
    type: str = Field(min_length=1, max_length=32)
    id: str = Field(min_length=1, max_length=128)


class PublicProfile(Command):
    uid: str = Field(min_length=1, max_length=32)
    nickName: str = Field(min_length=1, max_length=64)
    nickNumber: str = Field(min_length=1, max_length=32)
    serverName: str = Field(min_length=1, max_length=64)
    level: int = Field(ge=1, le=1000)
    lastOnlineTime: int = Field(ge=0, le=MAX_TIMESTAMP)
    recentVisited: bool
    avatar: PublicAvatar
    secretary: Key
    secretarySkinId: Key
    secretarySkinSp: bool


@dataclass(frozen=True)
class Permission:
    id: int
    provider_id: int
    provider_uid: str
    provider_slot: int
    operator_id: int
    is_friend: bool
    offered_at: int
    expires_at: int
    shared_data: dict
    friend_profile: dict


def _character(data, payload):
    payload = {"currentTmpl": None, "tmpl": None, **payload}
    char = OfferedChar.model_validate(payload)
    base = data.character(char.charId)
    if (char.evolvePhase >= len(base["phases"])
            or char.level > base["phases"][char.evolvePhase]["maxLevel"]
            or char.potentialRank > base["maxPotentialLevel"]
            or char.favorPoint > maximum_trust(data)):
        raise ValueError("候选的培养数值超过匹配游戏表")
    op = SimpleNamespace(evolve_phase=char.evolvePhase, level=char.level)
    if char.mainSkillLvl > len(base["allSkillLvlup"]) + 1 or any(
            not check_condition(op, row["unlockCond"]) for row in base["allSkillLvlup"][:char.mainSkillLvl - 1]):
        raise ValueError("候选通用技能等级尚未解锁")
    entries = [(None, char), *((char.tmpl or {}).items())]
    if char.tmpl:
        group = data.character_patches.groups.get(char.charId)
        if group is None or not set(char.tmpl) <= set(group.templates):
            raise ValueError("候选包含不属于该角色的形态")
    for template, entry in entries:
        definition = data.character_template(char.charId, template)
        skills = definition["skills"]
        if [row.skillId for row in entry.skills] != [row["skillId"] for row in skills]:
            raise ValueError("候选技能列表与匹配形态不符")
        if (entry.skillIndex not in range(len(skills)) if skills else entry.skillIndex not in {-1, 0}):
            raise ValueError("候选技能索引无效")
        if skills and not check_condition(op, skills[entry.skillIndex]["unlockCond"]):
            raise ValueError("候选选中技能未解锁")
        for skill, source in zip(entry.skills, skills, strict=True):
            mastery = source.get("levelUpCostCond") or []
            if (skill.specializeLevel > len(mastery) or skill.specializeLevel and (
                    char.mainSkillLvl != len(base["allSkillLvlup"]) + 1
                    or not check_condition(op, mastery[skill.specializeLevel - 1]["unlockCond"]))):
                raise ValueError("候选专精超过来源或未满足条件")
        if "skin_table" in data.manifest["tables"]:
            from terralocal.server.domain.battle_templates import _skin

            _skin(data, char.charId, template or char.charId, entry.skinId, char.evolvePhase)
        scope = None if template in (None, char.charId) else template
        for ident, owned in entry.equip.items():
            definition = data.modules.modules.get(ident) if "uniequip_table" in data.manifest["tables"] else None
            if (definition is None or definition.char_id != char.charId or definition.template_id != scope
                    or owned.locked != (owned.level == 0)
                    or definition.category not in {"INITIAL", "ADVANCED"} or definition.special
                    or definition.category == "INITIAL" and owned.level not in (0, 1)):
                raise ValueError("候选模组的角色、形态或普通等级无效")
    return char.model_dump()


def _hash(row):
    # This seals a structured permission, never the contents of a file.
    return fingerprint({key: getattr(row, key) for key in (
        "policy", "gamedata_hash", "provider_id", "provider_uid", "provider_slot", "operator_id",
        "shared_data", "friend_profile", "is_friend")})


def _validate(data, row, session, provider, operator):
    configured = rules(data)
    if (configured is None or row.policy != POLICY or row.gamedata_hash != data.manifest["hash"]
            or type(row.account_id) is not int or type(row.session_id) is not int
            or session is None or session.account_id != row.account_id or session.kind != "game"
            or row.session_binding != battle_binding(session)
            or provider is None or provider.id != row.provider_id or provider.uid != row.provider_uid
            or row.provider_id == row.account_id or type(row.is_friend) is not bool
            or operator is None or operator.account_id != row.provider_id
            or type(row.provider_slot) is not int or row.provider_slot not in range(len(configured.rarity_limits))
            or any(type(getattr(row, key)) is not int or not 0 <= getattr(row, key) <= MAX_TIMESTAMP
                   for key in ("offered_at", "expires_at"))
            or row.expires_at != min(MAX_TIMESTAMP, row.offered_at + LIFETIME)
            or row.expires_at <= row.offered_at):
        raise ValueError("助战候选的账号、会话、发布者、时限或版本不匹配")
    shared = _character(data, row.shared_data)
    profile = PublicProfile.model_validate(row.friend_profile).model_dump()
    if len(canonical({"shared": shared, "profile": profile})) > MAX_PAYLOAD_BYTES:
        raise ValueError("助战候选内容超过本地预算")
    if (shared != row.shared_data or shared["charId"] != operator.char_id
            or profile != row.friend_profile or profile["uid"] != row.provider_uid
            or type(row.offer_hash) is not str or not SHA256.fullmatch(row.offer_hash)
            or row.offer_hash != _hash(row)):
        raise ValueError("助战候选的不可变内容或标识不匹配")
    limit = configured.rarity_limits[row.provider_slot]
    if limit >= 0 and data.rarity(data.character_template(shared["charId"], shared["currentTmpl"])) > limit:
        raise ValueError("助战候选超过此槽位的稀有度限制")


def _session(ctx):
    local = ctx.local_session
    if (local is None or local.account_id != ctx.account_id or local.kind != "game"
            or local.expires_at <= int(time.time())):
        raise DomainError("INVALID_SESSION", "请重新登录后刷新助战候选", 401)
    return local


def record(ctx, cards):
    """Called inside the list transaction, only for the returned selected slots."""
    local = _session(ctx)
    checked = {}
    try:
        from terralocal.server.domain.friend_assists import shared as owned_shared

        configured = rules(ctx.data)
        if configured is None or type(cards) is not list or len(cards) > 2 * configured.display_limit:
            raise ValueError("候选授权必须来自有界的实际返回列表")
        for card in cards:
            uid, index = card["uid"], card["assistSlotIndex"]
            if type(uid) is not str or type(index) is not int or not 0 <= index < len(card["assistCharList"]):
                raise ValueError("候选发布者或槽位无效")
            provider = ctx.session.scalar(select(m.Account).where(m.Account.uid == uid))
            slot = ctx.session.get(m.SupportUnit, (provider.id, index)) if provider else None
            if slot is None:
                raise ValueError("候选没有对应的已发布助战")
            shared = _character(ctx.data, card["assistCharList"][index])
            if shared != _character(ctx.data, owned_shared(Context(ctx.session, ctx.data, provider.id), slot)):
                raise ValueError("候选属性不是发布者当前拥有的已发布配置")
            profile = PublicProfile.model_validate({key: card[key] for key in PROFILE_FIELDS}).model_dump()
            row = m.AssistOffer(account_id=ctx.account_id, session_id=local.id, session_binding=battle_binding(local),
                provider_id=provider.id, provider_uid=uid, provider_slot=index, operator_id=slot.operator_id,
                policy=POLICY, gamedata_hash=ctx.data.manifest["hash"], shared_data=shared, friend_profile=profile,
                is_friend=card["isFriend"], offered_at=ctx.now,
                expires_at=min(MAX_TIMESTAMP, ctx.now + LIFETIME))
            row.offer_hash = _hash(row)
            _validate(ctx.data, row, local, provider, ctx.session.get(m.Operator, slot.operator_id))
            checked[(uid, index, row.offer_hash)] = row
    except (DomainError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise DomainError("ASSIST_OFFER_SOURCE_INVALID", "返回的助战候选无法绑定到有效发布者，本次列表已回滚", 503) from error
    ctx.session.execute(delete(m.AssistOffer).where(m.AssistOffer.account_id == ctx.account_id,
        m.AssistOffer.session_id == local.id, m.AssistOffer.expires_at <= ctx.now))
    count = ctx.session.scalar(select(func.count()).select_from(m.AssistOffer).where(
        m.AssistOffer.account_id == ctx.account_id, m.AssistOffer.session_id == local.id))
    for (uid, index, seal), proposed in checked.items():
        old = ctx.session.scalar(select(m.AssistOffer).where(m.AssistOffer.account_id == ctx.account_id,
            m.AssistOffer.session_id == local.id, m.AssistOffer.provider_uid == uid,
            m.AssistOffer.provider_slot == index, m.AssistOffer.offer_hash == seal))
        if old:
            try:
                _validate(ctx.data, old, local, ctx.session.get(m.Account, old.provider_id),
                          ctx.session.get(m.Operator, old.operator_id))
            except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
                raise DomainError("ASSIST_OFFER_INCOMPATIBLE", "既有助战候选无法验证，请保留存档", 503) from error
            if old.offered_at > ctx.now:
                raise DomainError("ASSIST_OFFER_CLOCK_REVERSED", "游戏时间早于上次候选发放，请恢复时间或重新登录刷新", 409)
            old.offered_at = max(old.offered_at, proposed.offered_at)
            old.expires_at = min(MAX_TIMESTAMP, old.offered_at + LIFETIME)
        else:
            if count >= MAX_OFFERS:
                raise DomainError("ASSIST_OFFER_LIMIT", "当前登录的有效助战候选较多，请稍后刷新", 409)
            ctx.session.add(proposed)
            count += 1
    ctx.session.flush()


def available(ctx, uid, slot):
    """Read surviving issued versions; battle admission must validate its choice."""
    local = _session(ctx)
    configured = rules(ctx.data)
    if configured is None:
        raise DomainError("ASSIST_DATA_UNAVAILABLE", "当前数据未提供助战规则", 503)
    if (type(uid) is not str or not 1 <= len(uid) <= 32 or any(value.isspace() for value in uid)
            or type(slot) is not int or slot not in range(len(configured.rarity_limits))):
        raise DomainError("INVALID_ASSIST_OFFER", "助战发布者或槽位无效")
    result = []
    for row in ctx.session.scalars(select(m.AssistOffer).where(m.AssistOffer.account_id == ctx.account_id,
            m.AssistOffer.session_id == local.id, m.AssistOffer.provider_uid == uid,
            m.AssistOffer.provider_slot == slot).order_by(m.AssistOffer.id.desc())):
        try:
            _validate(ctx.data, row, local, ctx.session.get(m.Account, row.provider_id),
                      ctx.session.get(m.Operator, row.operator_id))
        except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise DomainError("ASSIST_OFFER_INCOMPATIBLE", "助战候选保存无法验证，请保留存档", 503) from error
        if not row.offered_at <= ctx.now < row.expires_at:
            continue
        published = ctx.session.get(m.SupportUnit, (row.provider_id, row.provider_slot))
        if published is None or published.operator_id != row.operator_id:
            continue
        result.append(Permission(row.id, row.provider_id, row.provider_uid, row.provider_slot, row.operator_id,
            row.is_friend, row.offered_at, row.expires_at, copy.deepcopy(row.shared_data), copy.deepcopy(row.friend_profile)))
    return result


def preflight(data, path):
    """Check issued authority before any migration, WAL or restore activation."""
    from terralocal.server.persistence.migrations import ASSIST_OFFER_REVISION, revision_at_least

    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            revisions = [row[0] for row in db.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in names else []
            current = any(revision_at_least(value, ASSIST_OFFER_REVISION) for value in revisions)
            if "assist_offers" not in names:
                if current:
                    raise ValueError("助战候选版本缺少授权表")
                return
            required = set(m.AssistOffer.__table__.columns.keys())
            if required - {row[1] for row in db.execute("PRAGMA table_info(assist_offers)")}:
                raise ValueError("助战候选表字段不完整")
            if db.execute("SELECT 1 FROM assist_offers LIMIT 1").fetchone() is None:
                return
            if db.execute("SELECT 1 FROM assist_offers WHERE length(CAST(shared_data AS BLOB))>? "
                          "OR length(CAST(friend_profile AS BLOB))>? LIMIT 1",
                          (MAX_PAYLOAD_BYTES, MAX_PAYLOAD_BYTES)).fetchone():
                raise ValueError("助战候选保存内容超过本地预算")
            sessions = {row["id"]: SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM local_sessions")}
            accounts = {row["id"]: SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM accounts")}
            operators = {row["id"]: SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM operators")}
            counts, identities = {}, set()
            for raw in db.execute("SELECT * FROM assist_offers"):
                row = dict(raw)
                if type(row["is_friend"]) is not int or row["is_friend"] not in {0, 1}:
                    raise ValueError("助战候选好友标记无效")
                row["is_friend"] = bool(row["is_friend"])
                for field in ("shared_data", "friend_profile"):
                    row[field] = json.loads(row[field])
                row = SimpleNamespace(**row)
                if row.account_id not in accounts:
                    raise ValueError("助战候选缺少接收账号")
                _validate(data, row, sessions.get(row.session_id), accounts.get(row.provider_id), operators.get(row.operator_id))
                identity = row.account_id, row.session_id, row.provider_uid, row.provider_slot, row.offer_hash
                if identity in identities:
                    raise ValueError("助战候选授权重复")
                identities.add(identity)
                key = row.account_id, row.session_id
                counts[key] = counts.get(key, 0) + 1
                if counts[key] > MAX_OFFERS:
                    raise ValueError("助战候选记录超过本地预算")
    except (DomainError, sqlite3.DatabaseError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError("助战候选保存无法验证；请保留原配置和存档") from error
