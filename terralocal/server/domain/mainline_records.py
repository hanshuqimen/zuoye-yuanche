"""Atomic notebook claims. Unknown mission/limited-buff contracts fail closed.

The projected record value 1 is an emulator presence marker. Frozen consumer
evidence establishes ContainsKey, not the complete official integer semantics.
"""

import json
import sqlite3
from contextlib import closing

from terralocal.server.domain import mainline_record_missions
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.context import CURRENCY_TYPES
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.stage_access import StageAccess
from terralocal.server.gamedata.mainline_records import PERMIT_ID, PERMIT_ZONE, identifier
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "mainline-record-presence-v1"
EXPIRED_PERMIT_POLICY = "mainline-record-expired-permit-v2"
SUPPORTED = CURRENCY_TYPES | {"MATERIAL", "CARD_EXP", "CHAR", "FURN", "PLAYER_AVATAR", "EXP_PLAYER"}
TABLES = {"mainline_record_claims", "mainline_record_avatars"}


def available(data):
    return (data is not None and "zone_table" in data.manifest["tables"]
            and bool(data.table("zone_table").get("zoneRecordGroupedData")))


def _reward_plan(data, definition, timestamp):
    window = data.mainline_records.permit_window
    if definition.zone_id != PERMIT_ZONE or window is None or timestamp <= window.ends_at:
        return POLICY, definition.rewards
    expired = tuple(r for r in definition.rewards if r.item_id == PERMIT_ID and r.item_type == "LIMITED_BUFF")
    if not expired:
        return POLICY, definition.rewards
    if data.item(PERMIT_ID)["itemType"] != "LIMITED_BUFF":
        raise ValueError("已过期后勤许可证与匹配物品目录类型不符")
    return EXPIRED_PERMIT_POLICY, tuple(r for r in definition.rewards if r not in expired)


def _validate_claim(row, data):
    definition = data.mainline_records.claims.get(row["stage_id"])
    if (definition is None or row["gamedata_hash"] != data.manifest["hash"]
            or row["policy"] not in {POLICY, EXPIRED_PERMIT_POLICY}
            or row["zone_id"] != definition.zone_id or row["record_id"] != definition.record_id
            or type(row["claimed_at"]) is not int or not 0 <= row["claimed_at"] <= MAX_TIMESTAMP):
        raise ValueError("主线笔记本领取记录与匹配数据或策略不符")
    expected_policy, rewards = ((POLICY, definition.rewards) if row["policy"] == POLICY
                                else _reward_plan(data, definition, row["claimed_at"]))
    if row["policy"] != expected_policy or not same_json_value(row["rewards"], [r.wire() for r in rewards]):
        raise ValueError("主线笔记本实发奖励与领取时的限时规则不符")
    if ((definition.mission_id is not None and definition.stage_id not in data.mainline_records.missions)
            or any(r.item_type not in SUPPORTED for r in rewards)):
        raise ValueError("主线笔记本领取记录包含尚未支持的任务或奖励")


def _avatars(data):
    if "display_meta_table" not in data.manifest["tables"]:
        return {}
    table = data.table("display_meta_table").get("playerAvatarData")
    rows = table.get("avatarList") if type(table) is dict else None
    if type(rows) is not list:
        raise DomainError("MAINLINE_AVATAR_DATA_INVALID", "头像奖励缺少匹配的头像目录", 503)
    result = {}
    for row in rows:
        if (type(row) is not dict or not identifier(row.get("avatarId")) or row["avatarId"] in result
                or type(row.get("avatarStartTs")) is not int):
            raise DomainError("MAINLINE_AVATAR_DATA_INVALID", "头像奖励目录或开放时间非法", 503)
        result[row["avatarId"]] = row
    return result


def snapshot(ctx):
    records = ctx.read_rows(m.MainlineRecordClaim)
    try:
        for row in records:
            _validate_claim(row._mapping, ctx.data)
            if ctx.data.mainline_records.claims[row.stage_id].mission_id is not None:
                _claimed_mission(ctx, row.stage_id)
    except ValueError as error:
        raise DomainError("MAINLINE_RECORD_STATE_INCOMPATIBLE", str(error), 503) from error
    from terralocal.server.domain.mainline_cache import snapshot as cache_snapshot

    return {"record": {r.stage_id: 1 for r in records}, "cache": cache_snapshot(ctx),
            "additionalMission": mainline_record_missions.snapshot(ctx), "missionArchive": {}}


def _claimed_mission(ctx, stage_id):
    try:
        mainline_record_missions.require(ctx, stage_id)
    except DomainError as error:
        raise DomainError("MAINLINE_RECORD_STATE_INCOMPATIBLE", "已领任务奖励缺少对应完成证据", 503) from error


def avatar_snapshot(ctx):
    return {"avatar_icon": {r.avatar_id: {"ts": r.obtained_at, "src": ""}
                            for r in ctx.read_rows(m.MainlineRecordAvatar)}}


def claim(ctx, stage_ids):
    if not available(ctx.data):
        raise DomainError("MAINLINE_RECORD_DATA_MISSING", "缺少匹配的主线笔记本数据", 503)
    if (type(stage_ids) is not list or not 1 <= len(stage_ids) <= 128
            or any(not identifier(x) for x in stage_ids) or len(stage_ids) != len(set(stage_ids))):
        raise DomainError("INVALID_MAINLINE_RECORD_IDS", "领奖关卡清单不能为空、重复或包含无效标识")
    catalog, access, pending = ctx.data.mainline_records, StageAccess(ctx), []
    avatars = None
    # Validate the entire request before awarding its first entry.
    for stage_id in stage_ids:
        definition = catalog.claims.get(stage_id)
        if definition is None:
            raise DomainError("UNKNOWN_MAINLINE_RECORD", "此关卡不在当前版本笔记本领奖清单中", 404)
        old = ctx.session.get(m.MainlineRecordClaim, (ctx.account_id, stage_id))
        if old is not None:
            try:
                _validate_claim({k: getattr(old, k) for k in
                    ("stage_id", "zone_id", "record_id", "gamedata_hash", "policy", "rewards", "claimed_at")}, ctx.data)
            except ValueError as error:
                raise DomainError("MAINLINE_RECORD_STATE_INCOMPATIBLE", str(error), 503) from error
            if definition.mission_id is not None:
                _claimed_mission(ctx, stage_id)
            continue  # A new-sequence retry cannot pay the same claim again.
        if definition.opens_at >= 0 and ctx.now < definition.opens_at:
            raise DomainError("MAINLINE_RECORD_NOT_OPEN", "此章节笔记本尚未开放", 409)
        access.select(stage_id, required=True)
        if definition.mission_id is not None:
            mainline_record_missions.require(ctx, stage_id)
        progress = ctx.session.get(m.StageProgress, (ctx.account_id, stage_id))
        if progress is not None and (type(progress.stars) is not int or not 0 <= progress.stars <= 3
                or type(progress.clear_count) is not int or progress.clear_count < 0):
            raise DomainError("MAINLINE_RECORD_PROGRESS_INVALID", "笔记本所需通关记录非法，请保留原存档", 503)
        if progress is None or progress.stars < 1 or progress.clear_count < 1:
            raise DomainError("MAINLINE_RECORD_NOT_ELIGIBLE", "此账号尚未通关对应的具体环境关卡", 409)
        try:
            policy, rewards = _reward_plan(ctx.data, definition, ctx.now)
        except ValueError as error:
            raise DomainError("MAINLINE_RECORD_EXPIRY_DATA_INVALID", str(error), 503) from error
        for reward in rewards:
            if reward.item_type not in SUPPORTED:
                raise DomainError("MAINLINE_RECORD_REWARD_UNSUPPORTED", "此奖励包含尚未适配的限时或特殊物品", 501)
            if reward.item_type == "PLAYER_AVATAR":
                if avatars is None:
                    avatars = _avatars(ctx.data)
                avatar = avatars.get(reward.item_id)
                if avatar is None or reward.count != 1:
                    raise DomainError("MAINLINE_AVATAR_DATA_INVALID", "头像奖励标识或数量与匹配目录不符", 503)
                if avatar["avatarStartTs"] >= 0 and ctx.now < avatar["avatarStartTs"]:
                    raise DomainError("MAINLINE_AVATAR_NOT_OPEN", "此头像奖励尚未开放", 409)
            elif ctx.data.item(reward.item_id)["itemType"] != reward.item_type:
                raise DomainError("MAINLINE_REWARD_TYPE_MISMATCH", "奖励类型与匹配物品目录不一致", 503)
        pending.append((definition, policy, rewards))
    items = []
    for definition, policy, rewards in pending:
        ctx.session.add(m.MainlineRecordClaim(account_id=ctx.account_id, stage_id=definition.stage_id,
            zone_id=definition.zone_id, record_id=definition.record_id, gamedata_hash=ctx.data.manifest["hash"],
            policy=policy, rewards=[r.wire() for r in rewards], claimed_at=ctx.now))
        ctx.session.flush()
        for reward in rewards:
            if reward.item_type == "PLAYER_AVATAR":
                owned = ctx.session.get(m.MainlineRecordAvatar, (ctx.account_id, reward.item_id))
                if owned is None:
                    ctx.session.add(m.MainlineRecordAvatar(account_id=ctx.account_id, avatar_id=reward.item_id,
                        source_stage_id=definition.stage_id, obtained_at=ctx.now))
                granted = [reward.wire()]
            else:
                granted = ctx.rewards([reward.wire()])
            items.extend({**entry, "charGet": entry.get("charGet")} for entry in granted)
        ctx.emit("MainlineRecordClaimed", stage_id=definition.stage_id, record_id=definition.record_id,
                 policy=policy, gamedata_hash=ctx.data.manifest["hash"])
    ctx.session.flush()
    return {"items": items}


def preflight(data, path):
    completed_missions = mainline_record_missions.preflight(data, path)
    enabled = available(data)
    if enabled:
        data.mainline_records  # Validate the matched catalog before creating/migrating a database.
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        from terralocal.server.persistence.migrations import MAINLINE_RECORD_REVISION, revision_at_least

        if version and revision_at_least(version[0], MAINLINE_RECORD_REVISION) and TABLES - tables:
            raise ValueError("主线笔记本数据库版本缺少必要数据表")
        if TABLES - tables:
            if any(db.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone() for table in TABLES & tables):
                raise ValueError("主线笔记本数据表不完整，不能自动重建领取记录")
            return  # An additive migration creates empty ledgers, never inferred historical claims.
        rows = list(db.execute("SELECT * FROM mainline_record_claims"))
        avatars = list(db.execute("SELECT * FROM mainline_record_avatars"))
        if not enabled:
            if rows or avatars:
                raise ValueError("主线笔记本存档需要原匹配数据，不能移除奖励目录")
            return
        owners = {r[0] for r in db.execute("SELECT id FROM accounts")}
        claims = {}
        for row in rows:
            entry = dict(row)
            entry["rewards"] = json.loads(entry["rewards"])
            if row["account_id"] not in owners:
                raise ValueError("主线笔记本领取记录缺少所属账号")
            _validate_claim(entry, data)
            if (data.mainline_records.claims[row["stage_id"]].mission_id is not None
                    and (row["account_id"],row["stage_id"]) not in completed_missions):
                raise ValueError("已领主线附加任务奖励缺少对应完成证据")
            claims[(row["account_id"], row["stage_id"])] = entry
        known_avatars = _avatars(data) if avatars else {}
        owned_avatars = {(r["account_id"], r["avatar_id"]) for r in avatars}
        for entry in claims.values():
            for reward in entry["rewards"]:
                if reward["type"] == "PLAYER_AVATAR" and (entry["account_id"], reward["id"]) not in owned_avatars:
                    raise ValueError("主线笔记本已领取头像的所有权记录缺失")
        for row in avatars:
            source = claims.get((row["account_id"], row["source_stage_id"]))
            if (row["avatar_id"] not in known_avatars or source is None or row["obtained_at"] != source["claimed_at"]
                    or {"id": row["avatar_id"], "type": "PLAYER_AVATAR", "count": 1} not in source["rewards"]):
                raise ValueError("主线笔记本头像缺少对应的真实领取记录")
