"""Owned support publication and local-account discovery.

Candidate ordering, all configured slots being open, and the 60-second manual
refresh cooldown are explicit local policies. Reception progression, virtual
friends and borrowing into battles require separate contracts.
"""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import delete, select

from terralocal.server.domain import battle_templates, module_equipment, squad_templates
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operators import check_condition
from terralocal.server.gamedata.friend_assists import rules
from terralocal.server.persistence import models as m

POLICY = "local-owned-friend-assists-v1"
MANUAL_REFRESH_SECONDS = 60
PROFESSIONS = frozenset({"NONE", "PIONEER", "WARRIOR", "TANK", "SNIPER", "CASTER", "MEDIC", "SUPPORT", "SPECIAL"})


def _rules(data):
    try:
        result = rules(data)
    except (ValueError, KeyError, TypeError) as error:
        raise DomainError("ASSIST_DATA_INVALID", "助战游戏表不完整，请保留当前数据", 503) from error
    if result is None:
        raise DomainError("ASSIST_DATA_UNAVAILABLE", "当前数据未提供助战规则", 503)
    return result


def _plain(data, op, skill, module_id, equipment):
    definition = data.character(op.char_id)
    skills = definition["skills"]
    if (type(skill) is not int or (skill not in range(len(skills)) if skills else skill not in {-1, 0})
            or skills and not check_condition(op, skills[skill]["unlockCond"])):
        raise ValueError("助战技能未解锁或索引无效")
    module_equipment.validate_reference(data, op.char_id, module_id, equipment)
    if module_id:
        definition = data.modules.modules[module_id]
        if (definition.category not in {"INITIAL", "ADVANCED"} or definition.special
                or definition.category == "INITIAL" and equipment[module_id]["level"] != 1):
            raise ValueError("助战模组不属于已实现的普通装备")


def _rarity(data, op, slot, limits, template_id=None):
    if type(slot) is not int or slot not in range(len(limits)):
        raise ValueError("助战槽位超出已导入范围")
    rarity = data.rarity(data.character_template(op.char_id, template_id))
    if limits[slot] >= 0 and rarity > limits[slot]:
        raise ValueError("助战干员超过此槽位的稀有度限制")


def _selection(ctx, slot):
    op = ctx.operator(slot.operator_id)
    selection = squad_templates.read(ctx, slot)
    _rarity(ctx.data, op, slot.slot, _rules(ctx.data).rarity_limits, selection.current if selection else None)
    battle_templates.form(ctx, op).require_skill(slot.skill_index)
    module_equipment.resolve(ctx, op, slot.module_id)
    return op, selection


def publish(ctx, slots):
    limits = _rules(ctx.data).rarity_limits
    if len(slots) > len(limits):
        raise DomainError("ASSIST_SLOT_LIMIT", "助战槽位超过当前游戏表限制")
    checked, seen = [], set()
    previous = {row.slot: row for row in ctx.rows(m.SupportUnit)}
    for index, payload in enumerate(slots):
        if payload is None:
            continue
        op = ctx.operator(payload["charInstId"])
        if op.id in seen:
            raise DomainError("DUPLICATE_ASSIST_OPERATOR", "同一干员不能重复发布助战")
        seen.add(op.id)
        state = None
        if payload.get("currentTmpl") is not None:
            selection = squad_templates.prepare(ctx, op, payload)
            state = selection.state(ctx.data)
            base = selection.entries.get(op.char_id)
            old = previous.get(index)
            old = old if old is not None and old.operator_id == op.id else None
            skill = base.skill_index if base else old.skill_index if old else op.default_skill
            module_id = base.module_id if base else old.module_id if old else op.current_module
        else:
            skill, module_id = payload["skillIndex"], payload.get("currentEquip") or None
        row = m.SupportUnit(account_id=ctx.account_id, slot=index, operator_id=op.id,
                            skill_index=skill, module_id=module_id, template_state=state)
        try:
            _selection(ctx, row)
        except ValueError as error:
            raise DomainError("INVALID_ASSIST_SELECTION", str(error), 409) from error
        checked.append(row)
    # Validate the entire submitted list before replacing any existing slot.
    replacement = {row.slot: row.operator_id for row in checked}
    for index, old in previous.items():
        if replacement.get(index) != old.operator_id:
            ctx.session.execute(delete(m.AssistOffer).where(m.AssistOffer.provider_id == ctx.account_id,
                m.AssistOffer.provider_slot == index, m.AssistOffer.operator_id == old.operator_id))
    ctx.session.execute(delete(m.SupportUnit).where(m.SupportUnit.account_id == ctx.account_id))
    ctx.session.add_all(checked)
    ctx.session.flush()
    ctx.emit("SupportUnitsPublished", policy=POLICY, slots=[row.slot for row in checked])
    return {}


def snapshot(ctx):
    configured = rules(ctx.data)
    rows = ctx.read_rows(m.SupportUnit)
    if configured is None:
        if rows:
            raise DomainError("ASSIST_DATA_UNAVAILABLE", "已保存助战缺少匹配游戏表", 503)
        return None
    result, seen = [None] * len(configured.rarity_limits), set()
    try:
        for row in rows:
            _selection(ctx, row)
            if row.operator_id in seen:
                raise ValueError("已保存的助战干员重复")
            seen.add(row.operator_id)
            result[row.slot] = squad_templates.view(ctx, row)
    except (DomainError, ValueError, KeyError, TypeError, IndexError) as error:
        raise DomainError("ASSIST_STATE_INCOMPATIBLE", "助战保存无法验证，请保留存档", 503) from error
    return {"assistCharList": result}


def _form(ctx, op, skill, module_id, template_id=None):
    form = battle_templates.form(ctx, op, template_id)
    form.require_skill(skill)
    selected = module_equipment.resolve(ctx, op, module_id, template_id=template_id)
    return {"skillIndex": skill, "skinId": form.skin_id,
            "skills": [row.snapshot() for row in form.skills], "currentEquip": selected.id,
            "equip": battle_templates.equipment_view(ctx, op, template_id)}


def shared(ctx, slot):
    """Build SharedCharData only from the publishing account's owned records."""
    op, selection = _selection(ctx, slot)
    result = {"charId": op.char_id, "potentialRank": op.potential, "mainSkillLvl": op.skill_level,
              "evolvePhase": op.evolve_phase, "level": op.level, "favorPoint": op.trust,
              **_form(ctx, op, slot.skill_index, slot.module_id),
              "crisisRecord": {}, "crisisV2Record": {}}
    if selection:
        result.update(currentTmpl=selection.current, tmpl={
            key: _form(ctx, op, row.skill_index, row.module_id, key) for key, row in selection.entries.items()})
    return result


def _refresh_values(data, row):
    if (row.policy != POLICY or row.gamedata_hash != data.manifest["hash"]
            or any(type(getattr(row, key)) is not int or not 0 <= getattr(row, key) <= MAX_TIMESTAMP
                   for key in ("period_start", "refreshed_at", "allow_ask_at"))
            or type(row.generation) is not int or not 0 <= row.generation < 2**63
            or row.period_start > row.refreshed_at
            or row.allow_ask_at not in {0, min(MAX_TIMESTAMP, row.refreshed_at + MANUAL_REFRESH_SECONDS)}):
        raise ValueError("助战刷新记录的版本、时间或代数无效")
    if row.period_start != _rules(data).period(row.refreshed_at):
        raise ValueError("助战刷新时段与来源日历不匹配")


def _refresh(ctx, configured, ask):
    row = ctx.session.get(m.AssistRefreshState, ctx.account_id)
    period = configured.period(ctx.now)
    if row is None:
        row = m.AssistRefreshState(account_id=ctx.account_id, policy=POLICY,
            gamedata_hash=ctx.data.manifest["hash"], period_start=period,
            generation=0, refreshed_at=ctx.now, allow_ask_at=0)
        ctx.session.add(row)
    try:
        _refresh_values(ctx.data, row)
    except ValueError as error:
        raise DomainError("ASSIST_STATE_INCOMPATIBLE", "助战刷新记录无法验证，请保留存档", 503) from error
    if period > row.period_start:
        if row.generation >= 2**63 - 1:
            raise DomainError("ASSIST_REFRESH_LIMIT", "助战刷新代数已到可保存范围边界", 409)
        row.period_start, row.refreshed_at, row.allow_ask_at = period, ctx.now, 0
        row.generation += 1
    if ask:
        if ctx.now > MAX_TIMESTAMP - MANUAL_REFRESH_SECONDS or row.generation >= 2**63 - 1:
            raise DomainError("ASSIST_REFRESH_LIMIT", "助战刷新时间或代数已到可保存范围边界", 409)
        if ctx.now < row.allow_ask_at:
            raise DomainError("ASSIST_REFRESH_COOLDOWN", "助战列表尚未到可主动刷新时间", 409)
        if ctx.now < row.refreshed_at:
            raise DomainError("ASSIST_CLOCK_REVERSED", "服务器时间早于上次助战刷新，请恢复时间", 409)
        row.generation += 1
        row.refreshed_at, row.allow_ask_at = ctx.now, min(MAX_TIMESTAMP, ctx.now + MANUAL_REFRESH_SECONDS)
    return row


def candidates(ctx, profession, ask_refresh, squad_id):
    configured = _rules(ctx.data)
    if profession not in PROFESSIONS:
        raise DomainError("UNKNOWN_ASSIST_PROFESSION", "助战职业不在已支持范围")
    if squad_id not in {"", "-1"} and ctx.session.get(m.Squad, (ctx.account_id, squad_id)) is None:
        raise DomainError("INVALID_SQUAD", "助战请求引用了不存在的编队", 404)
    refresh = _refresh(ctx, configured, ask_refresh)
    relations = {row.friend_uid: row for row in ctx.rows(m.Friend) if not row.synthetic}
    grouped = {}
    for slot in ctx.session.scalars(select(m.SupportUnit).where(m.SupportUnit.account_id != ctx.account_id)
                                    .order_by(m.SupportUnit.account_id, m.SupportUnit.slot)):
        grouped.setdefault(slot.account_id, []).append(slot)
    cards = []
    for account_id, slots in grouped.items():
        account = ctx.session.get(m.Account, account_id)
        owner = Context(ctx.session, ctx.data, account_id)
        social = snapshot(owner)  # Do not conceal an invalid published slot.
        if account is None or social is None:
            raise DomainError("ASSIST_STATE_INCOMPATIBLE", "助战发布账号或规则缺失", 503)
        profile = owner.profile
        if profile is None:
            raise DomainError("ASSIST_STATE_INCOMPATIBLE", "助战发布账号缺少玩家资料", 503)
        relation = relations.get(account.uid)
        if relation is not None and type(relation.profile) is not dict:
            raise DomainError("FRIEND_STATE_INCOMPATIBLE", "好友记录无效", 503)
        alias = relation.profile.get("aliasName", "") if relation else ""
        star = relation.profile.get("isStarFriend", False) if relation else False
        if type(alias) is not str or len(alias) > 64 or type(star) is not bool:
            raise DomainError("FRIEND_STATE_INCOMPATIBLE", "好友备注或星标记录无效", 503)
        units = [None] * len(configured.rarity_limits)
        from terralocal.server.domain.friend_relations import can_request

        request_allowed = can_request(ctx, account.uid)
        for slot in slots:
            units[slot.slot] = shared(owner, slot)
        for slot in slots:
            unit = units[slot.slot]
            definition = ctx.data.character_template(unit["charId"], unit.get("currentTmpl"))
            if profession != "NONE" and definition.get("profession") != profession:
                continue
            cards.append({"nickName": profile.nickname, "uid": account.uid, "serverName": "TerraLocal",
                "nickNumber": "0001", "level": profile.level, "lastOnlineTime": profile.last_online_at,
                "recentVisited": False, "avatar": profile.avatar, "secretary": profile.secretary,
                "secretarySkinId": profile.secretary_skin, "secretarySkinSp": False,
                "assistSlotIndex": slot.slot, "aliasName": alias, "assistCharList": units,
                "isFriend": relation is not None, "canRequestFriend": request_allowed, "isStarFriend": star})
    # Deterministic local rotation; no official matching or random pool claim.
    cards.sort(key=lambda row: (not row["isFriend"], row["uid"], row["assistSlotIndex"]))
    if cards:
        offset = refresh.generation % len(cards)
        cards = cards[offset:] + cards[:offset]
    result = {"allowAskTs": refresh.allow_ask_at, "assistList": cards[:configured.display_limit],
              "starFriendAssistList": [row for row in cards if row["isStarFriend"]][:configured.display_limit]}
    from terralocal.server.domain.assist_offers import record

    record(ctx, [*result["assistList"], *result["starFriendAssistList"]])
    return result


def preflight(data, path):
    """Reject corrupt existing support selections before migrations or WAL."""
    from terralocal.server.persistence.migrations import FRIEND_ASSIST_REVISION, revision_at_least

    try:
        if data is not None:
            rules(data)
        if not path.exists():
            return
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            versions = [row[0] for row in db.execute("SELECT version_num FROM alembic_version")] if "alembic_version" in names else []
            current = any(revision_at_least(value, FRIEND_ASSIST_REVISION) for value in versions)
            columns = {row[1] for row in db.execute("PRAGMA table_info(support_units)")}
            if current and (not {"module_id", "template_state"} <= columns or "assist_refresh_states" not in names):
                raise ValueError("助战版本缺少必要表或字段")
            slots = list(db.execute("SELECT * FROM support_units")) if "support_units" in names else []
            refreshes = list(db.execute("SELECT * FROM assist_refresh_states")) if "assist_refresh_states" in names else []
            if not slots and not refreshes:
                return
            configured = _rules(data)
            accounts = {row[0] for row in db.execute("SELECT id FROM accounts")}
            operators = {row["id"]: SimpleNamespace(**dict(row)) for row in db.execute("SELECT * FROM operators")}
            templates, equipment = {}, {}
            for row in db.execute("SELECT operator_id,template_id FROM operator_templates"):
                templates.setdefault(row["operator_id"], set()).add(row["template_id"])
            for row in db.execute("SELECT operator_id,module_id,unlocked,level FROM operator_modules"):
                equipment.setdefault(row["operator_id"], {})[row["module_id"]] = {
                    "locked": not bool(row["unlocked"]), "level": row["level"]}
            seen = set()
            for source in slots:
                row = {"module_id": None, "template_state": None, **dict(source)}
                op = operators.get(row["operator_id"])
                key = row["account_id"], row["operator_id"]
                if (op is None or op.account_id != row["account_id"] or row["account_id"] not in accounts
                        or key in seen):
                    raise ValueError("助战账号、干员拥有权或唯一性不匹配")
                seen.add(key)
                _plain(data, op, row["skill_index"], row["module_id"], equipment.get(op.id, {}))
                selection = squad_templates._parse(data, op, json.loads(row["template_state"]),
                    templates.get(op.id, set()), equipment.get(op.id, {})) if row["template_state"] is not None else None
                _rarity(data, op, row["slot"], configured.rarity_limits, selection.current if selection else None)
            for source in refreshes:
                if source["account_id"] not in accounts:
                    raise ValueError("助战刷新缺少账号")
                _refresh_values(data, SimpleNamespace(**dict(source)))
    except (DomainError, sqlite3.DatabaseError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("助战保存无法验证；请保留原配置和存档") from error
