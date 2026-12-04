"""Owned, immutable season-best snapshots for the frozen native client.

Record selection follows the versioned local clear policy. Default-template,
owned ordinary equipment starts preserve SharedCharData at admission. Old starts
retain a simple portrait record; absent historic HP is never synthesized.
"""

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter
from sqlalchemy import select

from terralocal.server.api.schemas import Command
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.protocol.crisis_v2_snapshots import (
    CAPTURE_VERSION,
    EQUIPMENT_CAPTURE_VERSION,
    DetailSnapshot,
    LeftHp,
    SharedChar,
    SharedCharWire,
    SharedSquadCapture,
    SimpleSnapshot,
    SnapshotResponse,
)
from terralocal.server.protocol.crisis_v2_state import Count

VERSION = "cn-2.7.71-crisis-v2-snapshot-receipt-v2"
PREFIX = "crisis-v2-snapshot:"
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SnapshotReceipt(Command):
    version: Literal[VERSION]
    start_hash: Digest
    settlement_hash: Digest
    left_hp: Count | None
    hash: Digest


def capture_squad(ctx, members):
    from terralocal.server.domain import module_equipment, modules

    has_equipment = any(member.module_id for member in members)
    owned = modules.owned_view(ctx, ctx.read_rows(m.Operator)) if has_equipment else {}
    squad = [None] * 12
    for member in members:
        op = ctx.operator(member.operator_id)
        progress = {row.skill_id: row for row in ctx.session.scalars(
            select(m.OperatorSkill).where(m.OperatorSkill.operator_id == op.id))}
        skills = [{"skillId": skill["skillId"],
                   "specializeLevel": progress[skill["skillId"]].mastery if skill["skillId"] in progress else 0}
                  for skill in ctx.data.character(op.char_id)["skills"]]
        chosen = module_equipment.resolve(ctx, op, member.module_id, level=member.module_level)
        equipment = {key:{field:value[field] for field in ("locked", "level")}
                     for key, value in owned.get(op.id, {}).items()} if has_equipment else {}
        squad[member.slot] = SharedChar(charId=op.char_id, potentialRank=op.potential,
            skillIndex=member.skill_index, skinId=op.skin, skills=skills, currentEquip=chosen.id, equip=equipment,
            mainSkillLvl=op.skill_level, evolvePhase=op.evolve_phase, level=op.level, favorPoint=op.trust,
            currentTmpl=None, tmpl=None)
    return SharedSquadCapture(version=EQUIPMENT_CAPTURE_VERSION if has_equipment else CAPTURE_VERSION,
                              squad=squad).model_dump()


def validate_capture(data, parent):
    from terralocal.server.domain import module_equipment, module_missions

    raw = parent["native_context"]
    if "snapshot_squad" not in raw:
        return None
    captured = SharedSquadCapture.model_validate(raw["snapshot_squad"])
    members = {row["slot"]: row for row in parent["squad_snapshot"]}
    for slot, char in enumerate(captured.squad):
        member = members.get(slot)
        if char is None:
            if member is not None:
                raise ValueError("危机合约历史队伍缺少开战干员")
            continue
        if member is None:
            raise ValueError("危机合约历史队伍多出开战干员")
        fields = {"charId": "charId", "potentialRank": "potentialRank", "skillIndex": "skillIndex",
                  "skinId": "skinId", "mainSkillLvl": "skillLevel", "evolvePhase": "evolvePhase",
                  "level": "level", "favorPoint": "trust"}
        if any(getattr(char, field) != member[source] for field, source in fields.items()):
            raise ValueError("危机合约历史队伍与开战快照不一致")
        equipment = module_equipment.from_snapshot(data, member)
        if (char.currentEquip or None) != equipment.id:
            raise ValueError("危机合约历史模组与开战选择不一致")
        if equipment.id and char.equip[equipment.id].level != equipment.level:
            raise ValueError("危机合约历史模组等级与开战选择不一致")
        for key, value in char.equip.items():
            definition = data.modules.modules.get(key) if module_missions.available(data) else None
            if (definition is None or definition.char_id != char.charId or definition.template_id is not None
                    or value.locked != (value.level == 0)):
                raise ValueError("危机合约历史模组字典的身份或等级无效")
        if [skill.skillId for skill in char.skills] != [row["skillId"] for row in data.character(char.charId)["skills"]]:
            raise ValueError("危机合约历史技能不属于已绑定干员")
    return captured


def _hp(submission):
    stats = submission.facts.battleData.stats
    if "leftHp" not in stats:
        return None
    try:
        return TypeAdapter(LeftHp).validate_python(stats["leftHp"])
    except ValueError as exc:
        raise DomainError("INVALID_CRISIS_V2_SNAPSHOT_HP", "危机合约结算血量字段无效，尚未保存结算") from exc


def _binding(parent, saved):
    return fingerprint({"version": VERSION, "battle_id": parent["id"], "start_hash": saved["start_hash"],
                        "settlement_hash": parent["settlement"]["hash"]})


def project(data, parent, saved, evaluation, left_hp):
    from terralocal.server.domain import crisis_v2_clears, crisis_v2_native

    if parent["state"] != "FINISHED" or not crisis_v2_clears.is_clear_version(parent["settlement"].get("version")):
        raise ValueError("成绩快照必须属于通关战斗")
    result = crisis_v2_clears.ClearResult.model_validate(parent["settlement"]["result"])
    common = {"scoreCurrent": result.scoreCurrent, "ts": parent["finished_at"],
              "CommentOld": result.previouslyEarnedComments, "CommentNew": result.newComments,
              "rune": crisis_v2_native._runes(data, saved, evaluation)}
    simple_squad = [None] * 12
    for row in parent["squad_snapshot"]:
        simple_squad[row["slot"]] = {"charId": row["charId"], "tmplId": None}
    simple = SimpleSnapshot(**common, squad=simple_squad, assistSkinId=None)
    captured = validate_capture(data, parent)
    detail = (DetailSnapshot(**common, leftHp=left_hp, scoreRecord=result.axisRecordsBefore,
                            squad=[SharedCharWire(**(char.model_dump() | {"currentEquip": char.currentEquip or None})) if char else None
                                   for char in captured.squad], assistFriend=None)
              if captured is not None and left_hp is not None else None)
    return simple, detail


def validate(data, parent, saved, evaluation, record):
    from terralocal.server.domain import crisis_v2_clears

    receipt = SnapshotReceipt.model_validate(record["result"])
    if validate_capture(data, parent) is None:
        raise ValueError("成绩快照收据缺少同版本开战捕获")
    if (parent["state"] != "FINISHED" or not isinstance(parent["settlement"], dict)
            or not crisis_v2_clears.is_clear_version(parent["settlement"].get("version"))
            or record["account_id"] != parent["account_id"] or record["key"] != PREFIX + parent["id"]
            or record["request_hash"] != _binding(parent, saved) or record["created_at"] != parent["finished_at"]
            or receipt.start_hash != saved["start_hash"] or receipt.settlement_hash != parent["settlement"]["hash"]
            or receipt.hash != fingerprint(receipt.model_dump(exclude={"hash"}))):
        raise ValueError("危机合约成绩快照与通关记录不一致")
    return receipt


def prepare(ctx, pending, submission, parent):
    from terralocal.server.domain.crisis_v2_battles import _values

    if validate_capture(ctx.data, parent) is None:
        return None
    saved = _values(pending.crisis)
    left_hp = _hp(submission)
    body = {"version": VERSION, "start_hash": saved["start_hash"], "settlement_hash": parent["settlement"]["hash"],
            "left_hp": left_hp}
    record = {"account_id": ctx.account_id, "key": PREFIX + parent["id"], "request_hash": _binding(parent, saved),
              "created_at": parent["finished_at"], "result": body | {"hash": fingerprint(body)}}
    validate(ctx.data, parent, saved, pending.evaluation, record)
    return m.Receipt(**record)


def check_retry(ctx, pending, submission):
    from terralocal.server.domain.crisis_v2_battles import _values

    old = ctx.session.get(m.Receipt, (ctx.account_id, PREFIX + pending.battle.id))
    if old is None:
        # Old starts intentionally ignored this telemetry; never reinterpret a
        # new retry as authority to manufacture missing historic detail.
        if "snapshot_squad" in pending.battle.native_context:
            raise DomainError("CRISIS_V2_SNAPSHOT_INCOMPATIBLE", "危机合约成绩快照收据缺失", 503)
        return
    try:
        receipt = validate(ctx.data, _values(pending.battle), _values(pending.crisis), pending.evaluation, _values(old))
    except (ValueError, KeyError, TypeError) as exc:
        raise DomainError("CRISIS_V2_SNAPSHOT_INCOMPATIBLE", "危机合约成绩快照校验失败", 503) from exc
    if receipt.left_hp != _hp(submission):
        raise DomainError("CRISIS_V2_SNAPSHOT_CONFLICT", "危机合约战斗已按不同血量保存，原成绩未改变", 409)


def view(ctx):
    from terralocal.server.domain import crisis_v2, crisis_v2_battles, crisis_v2_clears

    if not crisis_v2.available(ctx.data):
        raise DomainError("CRISIS_V2_NOT_CONFIGURED", "尚未导入匹配的危机合约信息源", 503)
    crisis_v2.initialize(ctx)
    catalog = ctx.data.crisis_v2
    candidates = {}
    try:
        # The native achievement model looks up detail first, then simple,
        # using the season ID; temporary map records are not this page's key.
        for battle_id, season_id, map_id in ctx.session.execute(select(
                m.CrisisV2Battle.battle_id, m.CrisisV2Battle.season_id, m.CrisisV2Battle.map_id)
                .join(m.BattleSession, m.BattleSession.id == m.CrisisV2Battle.battle_id)
                .where(m.CrisisV2Battle.account_id == ctx.account_id, m.BattleSession.account_id == ctx.account_id,
                       m.BattleSession.state == "FINISHED")):
            if catalog.permanent.get(season_id) != map_id:
                continue
            pending = crisis_v2_battles.context(ctx, battle_id)
            settlement = pending.battle.settlement
            if not crisis_v2_clears.is_clear_version(settlement.get("version")):
                continue
            result = settlement["result"]
            # Strictly better sum replaces a best record; equal scores keep
            # their original squad. v1's first zero clear had no new flag, but
            # its immutable before-image still proves it was the first clear.
            if result["newSingleRecord"] or not settlement["map_before"]["state"]:
                candidates.setdefault(season_id, []).append(pending)
        simple, detail = {}, {}
        for row in ctx.rows(m.CrisisV2MapProgress):
            if catalog.permanent.get(row.season_id) != row.map_id or not row.cleared:
                continue
            records = candidates.get(row.season_id, [])
            if not records:
                raise ValueError("永久地图已有成绩，但缺少可证明的通关来源")
            best_sum = max(sum(record.battle.settlement["result"]["scoreCurrent"]) for record in records)
            best = [record for record in records if sum(record.battle.settlement["result"]["scoreCurrent"]) == best_sum]
            if len(best) != 1 or best[0].battle.settlement["result"]["scoreCurrent"] != row.score_single:
                raise ValueError("永久地图最佳成绩与历史来源不一致")
            pending = best[0]
            parent, saved = crisis_v2_battles._values(pending.battle), crisis_v2_battles._values(pending.crisis)
            old = ctx.session.get(m.Receipt, (ctx.account_id, PREFIX + parent["id"]))
            if old is None:
                if validate_capture(ctx.data, parent) is not None:
                    raise ValueError("新开战通关缺少成绩快照收据")
                brief, full = project(ctx.data, parent, saved, pending.evaluation, None)
            else:
                receipt = validate(ctx.data, parent, saved, pending.evaluation, crisis_v2_battles._values(old))
                brief, full = project(ctx.data, parent, saved, pending.evaluation, receipt.left_hp)
            if full is not None:
                detail[row.season_id] = full
            else:
                simple[row.season_id] = brief
        return SnapshotResponse(simple=simple, detail=detail).model_dump()
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise DomainError("CRISIS_V2_SNAPSHOT_INCOMPATIBLE", "危机合约成绩来源无法核对，请保留存档", 503) from exc
