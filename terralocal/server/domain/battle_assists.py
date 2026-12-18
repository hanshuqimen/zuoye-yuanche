"""Freeze an issued support choice independently of the provider's later state.

CN 2.7.71 postdates the official 2025-12-05 support growth change: receiver
growth and friendship do not reduce source levels, modules or mastery. The
ordinary/Crisis launch path uses the submitted squadSlots array LENGTH for
the fake instance bias; the common minigame plugin has a different caller.
This preparation alone does not admit an assist into any battle mode.
"""

import copy
from types import SimpleNamespace
from typing import Literal

from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.domain import assist_offers
from terralocal.server.domain.assist_offers import OfferedChar, PublicProfile
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.replays import ReplayMember
from terralocal.server.domain.sessions import battle_binding
from terralocal.server.gamedata.friend_assists import rules
from terralocal.server.gamedata.repository import canonical, fingerprint
from terralocal.server.persistence import models as m

VERSION = "cn-2.7.71-original-support-growth-v1"
FAKE_ASSIST_BASE = 0x810000


class FriendChoice(PublicProfile):
    # SquadFriendData inherits precisely FriendCommonData, not the larger
    # candidate card's notes/star/request/assistCharList fields.
    assistSlotIndex: int = Field(ge=0, le=11)
    assistChar: OfferedChar


class Capture(Command):
    version: Literal[VERSION]
    gamedata_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    account_id: int = Field(ge=1)
    session_id: int = Field(ge=1)
    session_binding: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider_id: int = Field(ge=1)
    provider_uid: str = Field(min_length=1, max_length=32)
    provider_slot: int = Field(ge=0, le=11)
    operator_id: int = Field(ge=1)
    offer_id: int = Field(ge=1)
    offer_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    offered_at: int = Field(ge=0, le=MAX_TIMESTAMP)
    expires_at: int = Field(ge=0, le=MAX_TIMESTAMP)
    started_at: int = Field(ge=0, le=MAX_TIMESTAMP)
    is_friend: bool
    source: OfferedChar
    selected: OfferedChar
    profile: PublicProfile
    slot_count: int = Field(ge=1, le=12)
    fake_inst_id: int = Field(ge=1, lt=2**31)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


def _active(value):
    return value["tmpl"][value["currentTmpl"]] if value["currentTmpl"] is not None else value


def _selection(source, selected):
    """M119985 changes only the active form's skill/equipment selectors."""
    original, chosen = copy.deepcopy(source), copy.deepcopy(selected)
    if original["currentTmpl"] != chosen["currentTmpl"]:
        raise ValueError("不能将候选改成另一个未发布的角色形态")
    source_active, selected_active = _active(original), _active(chosen)
    for name in ("skillIndex", "currentEquip"):
        selected_active[name] = source_active[name]
    if original != chosen:
        raise ValueError("助战的培养、技能、模组拥有或其他属性不是已发候选的原练度")


def _native(payload):
    if type(payload) is not dict or len(canonical(payload)) > assist_offers.MAX_PAYLOAD_BYTES:
        raise ValueError("助战请求超出有界对象范围")
    payload = copy.deepcopy(payload)
    for key in ("recentVisited", "secretarySkinSp"):
        value = payload.get(key)
        if type(value) is int and value in {0, 1}:
            payload[key] = bool(value)
    shared = payload.get("assistChar")
    if type(shared) is dict:
        shared.setdefault("currentTmpl", None)
        shared.setdefault("tmpl", None)
        for entry in [shared, *((shared.get("tmpl") or {}).values() if type(shared.get("tmpl")) is dict else [])]:
            if type(entry) is dict and type(entry.get("equip")) is dict:
                for equipment in entry["equip"].values():
                    if type(equipment) is dict:
                        value = equipment.get("locked")
                        if type(value) is int and value in {0, 1}:
                            equipment["locked"] = bool(value)
    return payload


def validate(data, payload, *, account_id, session_binding, started_at, slot_count, owned):
    """Validate a past capture without consulting a mutable offer/provider row."""
    if len(canonical(payload)) > 2 * assist_offers.MAX_PAYLOAD_BYTES + 4096:
        raise ValueError("助战历史快照超过本地保存预算")
    capture = Capture.model_validate(payload)
    source = assist_offers._character(data, capture.source.model_dump())
    selected = assist_offers._character(data, capture.selected.model_dump())
    _selection(source, selected)
    configured = rules(data)
    if configured is None or capture.provider_slot not in range(len(configured.rarity_limits)):
        raise ValueError("助战来源槽位不在匹配数据的范围内")
    limit = configured.rarity_limits[capture.provider_slot]
    if limit >= 0 and data.rarity(data.character_template(source["charId"], source["currentTmpl"])) > limit:
        raise ValueError("助战来源角色不符合其发布槽位的稀有度限制")
    if (capture.gamedata_hash != data.manifest["hash"] or capture.account_id != account_id
            or capture.session_binding != session_binding or capture.started_at != started_at
            or capture.provider_id == account_id or capture.profile.uid != capture.provider_uid
            or capture.slot_count != slot_count or capture.fake_inst_id != FAKE_ASSIST_BASE + slot_count
            or not capture.offered_at <= started_at < capture.expires_at
            or capture.expires_at != min(MAX_TIMESTAMP, capture.offered_at + assist_offers.LIFETIME)):
        raise ValueError("助战快照的版本、接收账号、会话、时刻或临时身份不匹配")
    if any(row["charId"] == selected["charId"] or row["charInstId"] == capture.fake_inst_id for row in owned):
        raise ValueError("助战与自有编队角色或临时实例身份重复")
    offer = SimpleNamespace(policy=assist_offers.POLICY, gamedata_hash=capture.gamedata_hash,
        provider_id=capture.provider_id, provider_uid=capture.provider_uid, provider_slot=capture.provider_slot,
        operator_id=capture.operator_id, shared_data=source, friend_profile=capture.profile.model_dump(),
        is_friend=capture.is_friend)
    body = capture.model_dump(exclude={"hash"})
    if capture.offer_hash != assist_offers._hash(offer) or capture.hash != fingerprint(body):
        raise ValueError("助战快照的候选来源或不可变内容不一致")
    return capture


def prepare(ctx, payload, *, slot_count, owned):
    """Read issued authority and freeze a choice; no roster/offer mutation."""
    try:
        if type(slot_count) is not int or not 1 <= slot_count <= 12:
            raise ValueError("助战临时身份必须绑定原提交编队槽位数组长度")
        request = FriendChoice.model_validate(_native(payload))
        selected = assist_offers._character(ctx.data, request.assistChar.model_dump())
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise DomainError("INVALID_BATTLE_ASSIST", "助战请求字段或选择无效") from error
    permissions = assist_offers.available(ctx, request.uid, request.assistSlotIndex)
    for permission in permissions:
        try:
            _selection(permission.shared_data, selected)
        except ValueError:
            continue
        row = ctx.session.get(m.AssistOffer, permission.id)
        if row is None:
            raise DomainError("BATTLE_ASSIST_INCOMPATIBLE", "助战候选来源已不可验证，请刷新候选", 503)
        body = {"version": VERSION, "gamedata_hash": ctx.data.manifest["hash"], "account_id": ctx.account_id,
            "session_id": ctx.local_session.id, "session_binding": battle_binding(ctx.local_session),
            "provider_id": permission.provider_id, "provider_uid": permission.provider_uid,
            "provider_slot": permission.provider_slot, "operator_id": permission.operator_id,
            "offer_id": permission.id, "offer_hash": row.offer_hash,
            "offered_at": permission.offered_at, "expires_at": permission.expires_at, "started_at": ctx.now,
            "is_friend": permission.is_friend, "source": permission.shared_data, "selected": selected,
            "profile": permission.friend_profile, "slot_count": slot_count,
            "fake_inst_id": FAKE_ASSIST_BASE + slot_count}
        try:
            captured = validate(ctx.data, body | {"hash": fingerprint(body)}, account_id=ctx.account_id,
                session_binding=body["session_binding"], started_at=ctx.now, slot_count=slot_count, owned=owned)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise DomainError("INVALID_BATTLE_ASSIST", str(error), 409) from error
        return captured.model_dump()
    raise DomainError("BATTLE_ASSIST_NOT_OFFERED", "该助战配置未在本次登录的有效候选中，请重新选择助战", 409)


def log_member(capture):
    selected = capture.selected.model_dump()
    active = _active(selected)
    skills, index = active["skills"], active["skillIndex"]
    module_id = active["currentEquip"]
    return ReplayMember(capture.fake_inst_id, selected["currentTmpl"],
        skills[index]["skillId"] if skills else None, index, module_id or "",
        active["equip"][module_id]["level"] if module_id else 0, True)


def wire(capture):
    # Always use the server-issued public identity; submitted display fields
    # are bounded protocol input, never authority for another player's profile.
    return {**capture.profile.model_dump(), "assistSlotIndex": capture.provider_slot,
            "assistChar": capture.selected.model_dump()}


def from_battle(data, parent):
    context = parent["native_context"]
    if "assist_capture" not in context:
        return None
    payload = context["assist_capture"]
    return validate(data, payload, account_id=parent["account_id"],
        session_binding=context["session_binding"], started_at=parent["started_at"],
        slot_count=Capture.model_validate(payload).slot_count, owned=parent["squad_snapshot"])


def professions(data, parent):
    result = tuple(data.character_template(row["charId"], row.get("tmplId"))["profession"]
                   for row in parent["squad_snapshot"])
    assist = from_battle(data, parent)
    if assist is not None:
        result += (data.character_template(assist.selected.charId, assist.selected.currentTmpl)["profession"],)
    return result
