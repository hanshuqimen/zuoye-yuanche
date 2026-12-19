"""Independent permanent GUIDE group rewards; member claims never imply a grant."""
import copy
import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import target
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "independent-permanent-guide-group-rewards-v1"
EVENT = "MissionGroupClaimed"


def definition(data, ident):
    from terralocal.server.domain.missions import CANDIDATE_REWARD_TYPES

    table = data.table("mission_table")
    group = table["missionGroups"].get(ident)
    if group is None:
        raise DomainError("UNKNOWN_MISSION_GROUP", "当前数据没有此任务组", 404)
    if (group.get("id") != ident or group.get("type") != "GUIDE" or group.get("period") is not None
            or group.get("startTs") != -1 or group.get("endTs") != -1):
        raise DomainError("MISSION_GROUP_UNSUPPORTED", "此任务组的独立领奖规则尚未适配", 501)
    ids, entries = group.get("missionIds"), group.get("rewards")
    if (type(ids) is not list or not ids or len(set(ids)) != len(ids)
            or type(entries) is not list or not entries or len(entries) > 32):
        raise DomainError("MISSION_GROUP_DEFINITION", "任务组成员或奖励定义无效", 503)
    members, seen_items = {}, set()
    for key in ids:
        item = table["missions"].get(key)
        if item is None or item.get("missionGroup") != ident or item.get("type") != "GUIDE":
            raise DomainError("MISSION_GROUP_DEFINITION", "任务组成员身份不匹配", 503)
        target(item)
        members[key] = copy.deepcopy(item)
    for entry in entries:
        if (type(entry) is not dict or set(entry) != {"id", "type", "count"}
                or type(entry["id"]) is not str or entry["id"] in seen_items
                or type(entry["count"]) is not int or not 1 <= entry["count"] <= 2_000_000_000
                or data.item(entry["id"])["itemType"] != entry["type"]):
            raise DomainError("MISSION_GROUP_DEFINITION", "任务组奖励引用、类型或数量无效", 503)
        if entry["type"] not in CANDIDATE_REWARD_TYPES:
            raise DomainError("MISSION_GROUP_REWARD_UNSUPPORTED", "此任务组奖励类型尚未接入", 501)
        if entry["type"] in {"CHAR", "CHAR_SKIN"} and entry["count"] != 1:
            raise DomainError("MISSION_GROUP_REWARD_UNSUPPORTED", "此任务组的干员或服装数量尚未适配", 501)
        seen_items.add(entry["id"])
    seen, cursor = set(), ident
    while cursor is not None:
        if cursor in seen or cursor not in table["missionGroups"]:
            raise DomainError("MISSION_GROUP_DEFINITION", "任务组前置引用或环无效", 503)
        seen.add(cursor)
        cursor = table["missionGroups"][cursor].get("preMissionGroup")
    return {"group": copy.deepcopy(group), "members": members}


def _validate(data, account_id, owner, row, claims, get):
    if (row.account_id != account_id or row.uid != owner or row.data_hash != data.manifest["hash"]
            or type(row.claimed_at) is not int or not 0 <= row.claimed_at <= MAX_TIMESTAMP
            or type(row.definition) is not dict or fingerprint(row.definition) != row.definition_hash):
        raise ValueError("任务组领奖身份、版本、时间或快照无效")
    raw = row.definition
    expected = definition(data, row.group_id)
    if (raw.get("policy") != POLICY or raw.get("uid") != owner or raw.get("data_hash") != row.data_hash
            or raw.get("claimed_at") != row.claimed_at or fingerprint(raw.get("configuration")) != fingerprint(expected)):
        raise ValueError("任务组领奖配置发生变化")
    proofs = raw.get("members")
    if type(proofs) is not dict or set(proofs) != set(expected["members"]):
        raise ValueError("任务组领奖成员来源不完整")
    for ident, member in expected["members"].items():
        proof = proofs[ident]
        saved = get(m.MissionProgress, (account_id, ident, "permanent"))
        if (type(proof) is not dict or set(proof) != {"progress", "claimed"} or proof["claimed"] is not True
                or type(proof["progress"]) is not int or not target(member) <= proof["progress"] <= 2_000_000_000
                or saved is None or saved.claimed is not True or type(saved.progress) is not int
                or not proof["progress"] <= saved.progress <= 2_000_000_000):
            raise ValueError("任务组奖励缺少已领取的成员进度")
    parent = expected["group"].get("preMissionGroup")
    if parent is not None:
        previous = claims.get(parent)
        if previous is None or previous.claimed_at > row.claimed_at or raw.get("parent_claim") != previous.definition_hash:
            raise ValueError("任务组奖励缺少前置组领取")
    elif raw.get("parent_claim") is not None:
        raise ValueError("根任务组不应具有前置领取")
    grants, refs = raw.get("items"), raw.get("acquisitions")
    entries = expected["group"]["rewards"]
    if type(grants) is not list or len(grants) != len(entries) or type(refs) is not dict:
        raise ValueError("任务组奖励结果缺失")
    char_ids = set()
    for entry, grant in zip(entries, grants, strict=True):
        if (type(grant) is not dict or any(grant.get(k) != entry[k] or type(grant.get(k)) is not type(entry[k])
                for k in ("id", "type", "count"))):
            raise ValueError("任务组奖励结果与配置不一致")
        if entry["type"] != "CHAR":
            if set(grant) != {"id", "type", "count"}:
                raise ValueError("普通任务组奖励出现未知获得字段")
            continue
        char_ids.add(entry["id"])
        result = grant.get("charGet")
        if (set(grant) != {"id", "type", "count", "charGet"} or type(result) is not dict
                or set(result) != {"charId", "charInstId", "isNew", "itemGet", "potent"}
                or result.get("charId") != entry["id"] or type(result.get("charInstId")) is not int
                or result["charInstId"] < 1 or type(result.get("isNew")) is not bool):
            raise ValueError("任务组干员获得结构无效")
        event = get(m.DomainEvent, refs.get(entry["id"]))
        count = event.payload.get("acquisition_count") if event and type(event.payload) is dict else None
        if (event is None or event.account_id != account_id or event.event_type != "OperatorAcquired"
                or event.occurred_at != row.claimed_at or event.payload.get("char_id") != entry["id"]
                or event.payload.get("stream") != "STANDARD" or event.payload.get("is_new") is not result["isNew"]
                or event.payload.get("policy_version") != "TERRALOCAL_STANDARD_ACQUISITION_V1"
                or type(count) is not int or count < 1):
            raise ValueError("任务组干员奖励缺少正常获得事件")
        character = data.character(entry["id"])
        tier = int(character["rarity"].removeprefix("TIER_"))
        certificate = "4004" if count == 1 or tier >= 5 else "4005"
        quantity = (1 if count == 1 else {1: 1, 2: 1, 3: 5, 4: 30}[tier] if tier <= 4
                    else (8 if tier == 5 else 15) if count >= 7 else (5 if tier == 5 else 10))
        expected_get = [] if result["isNew"] else [{"id": character["potentialItemId"], "count": 1, "type": "MATERIAL"}]
        expected_get.append({"id": certificate, "count": quantity, "type": "HGG_SHD" if certificate == "4004" else "LGG_SHD"})
        potent = result["potent"]
        if (fingerprint(result["itemGet"]) != fingerprint(expected_get) or type(potent) is not dict
                or set(potent) != {"delta", "now"} or type(potent["delta"]) is not int
                or potent["delta"] != int(not result["isNew"]) or type(potent["now"]) is not int
                or not potent["delta"] <= potent["now"] <= 2_000_000_000):
            raise ValueError("任务组干员凭证、信物或潜能快照不一致")
        counter = get(m.OperatorAcquisition, (account_id, entry["id"], "STANDARD"))
        operator = get(m.Operator, result["charInstId"])
        if (counter is None or counter.count < count
                or operator is not None and (operator.account_id != account_id or operator.char_id != entry["id"])):
            raise ValueError("任务组干员的获得次数或实例身份不匹配")
    if set(refs) != char_ids:
        raise ValueError("任务组干员获得来源集合不一致")
    event = get(m.DomainEvent, row.event_id)
    payload = {"value": 1, "group_id": row.group_id, "policy": POLICY, "definition_hash": row.definition_hash}
    if (event is None or event.account_id != account_id or event.event_type != EVENT
            or event.occurred_at != row.claimed_at or fingerprint(event.payload) != fingerprint(payload)):
        raise ValueError("任务组领奖事件不一致")
    if set(raw) != {"policy", "uid", "data_hash", "claimed_at", "configuration", "members", "parent_claim", "items", "acquisitions"}:
        raise ValueError("任务组来源出现未知字段")


def history(ctx):
    try:
        claims = {r.group_id: r for r in ctx.rows(m.MissionGroupClaim)}
        owner = ctx.session.get(m.Account, ctx.account_id).uid
        for row in claims.values():
            _validate(ctx.data, ctx.account_id, owner, row, claims, ctx.session.get)
        references = [ident for r in claims.values() for ident in r.definition["acquisitions"].values()]
        if len(references) != len(set(references)):
            raise ValueError("不同任务组重复引用同一干员获得事件")
        event_ids = set(ctx.session.scalars(select(m.DomainEvent.id).where(
            m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT)))
        if event_ids != {r.event_id for r in claims.values()}:
            raise ValueError("任务组领取事件与来源记录集合不一致")
        return claims
    except (ValueError, KeyError, TypeError, AttributeError, DomainError) as error:
        raise DomainError("MISSION_GROUP_STATE", "任务组领奖来源无法核实，未重新生成奖励", 503) from error


def claimed(ctx, ident):
    return ident in history(ctx)


def confirm(ctx, ident):
    from terralocal.server.domain import guide_missions
    from terralocal.server.domain.missions import _group, _prerequisites

    claims = history(ctx)
    if ident in claims:
        return {"items": []}
    configuration = definition(ctx.data, ident)
    group, table = configuration["group"], ctx.data.table("mission_table")
    parent = group.get("preMissionGroup")
    if parent is not None and (parent not in claims or claims[parent].claimed_at > ctx.now):
        raise DomainError("MISSION_GROUP_LOCKED", "前置任务组尚未在当前时间领取", 409)
    members = {}
    for key, definition_row in configuration["members"].items():
        _prerequisites(ctx, table, definition_row, _group(table, definition_row))
        row = ctx.session.get(m.MissionProgress, (ctx.account_id, key, "permanent"))
        if row is None or not row.claimed:
            raise DomainError("MISSION_GROUP_NOT_COMPLETE", "任务组成员尚未全部领取", 409)
        if type(row.progress) is not int or not target(definition_row) <= row.progress <= 2_000_000_000:
            raise DomainError("MISSION_GROUP_MEMBER_STATE", "已领取任务的进度与目标不一致", 503)
        members[key] = {"progress": row.progress, "claimed": True}
    before = {e.id for e in ctx.rows(m.DomainEvent) if e.event_type == "OperatorAcquired"}
    items = ctx.rewards(group["rewards"])
    ctx.session.flush()
    refs = {e.payload["char_id"]: e.id for e in ctx.rows(m.DomainEvent)
            if e.event_type == "OperatorAcquired" and e.id not in before}
    row = m.MissionGroupClaim(account_id=ctx.account_id, group_id=ident,
        uid=ctx.session.get(m.Account, ctx.account_id).uid, data_hash=ctx.data.manifest["hash"], claimed_at=ctx.now)
    row.definition = {"policy": POLICY, "uid": row.uid, "data_hash": row.data_hash, "claimed_at": ctx.now,
        "configuration": configuration, "members": members,
        "parent_claim": claims[parent].definition_hash if parent else None,
        "items": copy.deepcopy(items), "acquisitions": refs}
    row.definition_hash = fingerprint(row.definition)
    row.event_id = str(uuid.uuid4())
    ctx.session.add(row)
    ctx.session.add(m.DomainEvent(id=row.event_id, account_id=ctx.account_id, event_type=EVENT,
        occurred_at=ctx.now, payload={"value": 1, "group_id": ident, "policy": POLICY, "definition_hash": row.definition_hash}))
    ctx.session.flush()
    guide_missions.reconcile(ctx)
    return {"items": copy.deepcopy(items)}


def preflight(data, path):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "mission_group_claims" not in tables:
            from terralocal.server.persistence.migrations import revision_at_least

            version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
            if version and revision_at_least(version[0], "0064_mission_groups"):
                raise ValueError("任务组领奖版本缺少来源表")
            return

        def convert(model, row):
            values = dict(row)
            for column in model.__table__.columns:
                if column.name not in values:
                    continue
                if column.type.__class__.__name__ == "JSON" and values[column.name] is not None:
                    values[column.name] = json.loads(values[column.name])
                elif column.type.__class__.__name__ == "Boolean":
                    if values[column.name] not in (0, 1):
                        raise ValueError("任务组成员布尔状态无效")
                    values[column.name] = bool(values[column.name])
            return SimpleNamespace(**values)

        def get(model, ident):
            columns = list(model.__table__.primary_key.columns)
            args = ident if isinstance(ident, tuple) else (ident,)
            if len(columns) != len(args):
                raise ValueError("任务组来源主键无效")
            query = 'SELECT * FROM "' + model.__tablename__ + '" WHERE ' + ' AND '.join('"' + c.name + '"=?' for c in columns)
            row = db.execute(query, args).fetchone()
            return convert(model, row) if row is not None else None

        claims = {}
        for row in db.execute("SELECT * FROM mission_group_claims"):
            obj = convert(m.MissionGroupClaim, row)
            claims.setdefault(obj.account_id, {})[obj.group_id] = obj
        for ident, rows in claims.items():
            account = get(m.Account, ident)
            if account is None:
                raise ValueError("任务组奖励缺少账号身份")
            for row in rows.values():
                try:
                    _validate(data, ident, account.uid, row, rows, get)
                except (DomainError, KeyError, TypeError, AttributeError) as error:
                    raise ValueError("任务组领奖来源不匹配") from error
            references = [event for r in rows.values() for event in r.definition["acquisitions"].values()]
            if len(references) != len(set(references)):
                raise ValueError("不同任务组重复引用同一干员获得事件")
        expected = {r.event_id for rows in claims.values() for r in rows.values()}
        actual = {r[0] for r in db.execute("SELECT id FROM domain_events WHERE event_type=?", (EVENT,))}
        if actual != expected:
            raise ValueError("任务组领奖事件集合与来源不一致")
