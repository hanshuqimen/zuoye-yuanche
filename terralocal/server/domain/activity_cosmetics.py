"""Reward-backed display ownership and native name-card preferences."""

import sqlite3
from contextlib import closing

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.gamedata.activity_cosmetics import KINDS, POLICY, available_at, binding, definition
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

TABLES = {"activity_reward_cosmetics", "name_card_preferences"}


def rules(data):
    if data is None:
        from terralocal.server.gamedata.activity_cosmetics import catalog

        return catalog(None)
    return data.activity_cosmetics


def invalid():
    raise DomainError("ACTIVITY_COSMETIC_STATE", "外观拥有、来源或名片偏好不一致，请保留存档", 503)


def owned(ctx, kind):
    catalog = rules(ctx.data)
    default = catalog["default_background" if kind == "HOME_BACKGROUND" else "default_card"]
    result = {default: None} if default is not None else {}
    result.update({r.item_id: r for r in ctx.rows(m.ActivityRewardCosmetic) if r.kind == kind})
    return result


def validate(ctx, claims=None):
    claims = {(r.activity_id, r.claim_key): r for r in ctx.rows(m.ActivityRewardClaim)} if claims is None else claims
    for row in ctx.rows(m.ActivityRewardCosmetic):
        if row.kind not in KINDS:
            invalid()
        claim = claims.get((row.source_activity_id, row.source_claim_key))
        expected = binding(ctx.data, row.kind, row.item_id)
        if (claim is None or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
                or not same_json_value(row.definition, expected) or row.rules_hash != fingerprint(expected)
                or row.obtained_at != claim.claimed_at or not available_at(expected["definition"], row.kind, row.obtained_at)
                or sum(i["count"] for i in claim.rewards if i["id"] == row.item_id and i["type"] == row.kind) != 1):
            invalid()
    for claim in claims.values():
        for item in claim.rewards:
            if item["type"] in KINDS:
                row = definition(rules(ctx.data), item["type"], item["id"])
                if item["id"] not in owned(ctx, item["type"]) or not available_at(row, item["type"], claim.claimed_at):
                    invalid()
    backgrounds_owned = owned(ctx, "HOME_BACKGROUND")
    if any(p.background not in backgrounds_owned for p in ctx.rows(m.HomePreset)):
        invalid()
    validate_preferences(ctx)


def validate_preferences(ctx):
    row = ctx.session.get(m.NameCardPreference, ctx.account_id)
    if row is None:
        return None
    catalog = rules(ctx.data)
    cards = owned(ctx, "NAME_CARD_SKIN")
    if (catalog["namecard"] is None or row.gamedata_hash != ctx.data.manifest["hash"] or row.policy != POLICY
            or row.catalog_hash != catalog["card_hash"] or row.selected not in cards
            or type(row.component_order) is not list or len(row.component_order) > catalog["namecard"]["consts"]["removableModuleMaxCount"]
            or any(type(k) is not str or k not in catalog["namecard"]["removableModuleData"] for k in row.component_order)
            or len(set(row.component_order)) != len(row.component_order)
            or type(row.misc) is not dict or set(row.misc) != {"showDetail", "showBirthday"}
            or any(type(v) is not bool for v in row.misc.values()) or type(row.templates) is not dict
            or type(row.edited_at) is not int or not 0 <= row.edited_at <= MAX_TIMESTAMP):
        invalid()
    for key, index in row.templates.items():
        if key not in cards:
            invalid()
        skin = definition(catalog, "NAME_CARD_SKIN", key)
        if type(index) is not int or not 0 <= index < skin["skinTmplCnt"] or not skin["canChangeTmpl"] and index != 0:
            invalid()
    return row


def grant(ctx, claim, item):
    raw = definition(rules(ctx.data), item["type"], item["id"])
    if not available_at(raw, item["type"], ctx.now):
        raise DomainError("ACTIVITY_COSMETIC_NOT_OPEN", "外观尚未达到具体获取开放时间", 409)
    if item["id"] not in owned(ctx, item["type"]):
        source = binding(ctx.data, item["type"], item["id"])
        ctx.session.add(m.ActivityRewardCosmetic(account_id=ctx.account_id, kind=item["type"], item_id=item["id"],
            source_activity_id=claim.activity_id, source_claim_key=claim.claim_key, obtained_at=ctx.now,
            gamedata_hash=ctx.data.manifest["hash"], policy=POLICY, rules_hash=fingerprint(source), definition=source))
        ctx.session.flush()
    return dict(item)


def backgrounds(ctx):
    validate(ctx)
    return {key: {"unlock": row.obtained_at if row else ctx.profile.registered_at}
            for key,row in owned(ctx, "HOME_BACKGROUND").items()}


def namecard_snapshot(ctx):
    catalog = rules(ctx.data)
    if catalog["namecard"] is None:
        return {}
    validate(ctx)
    row = validate_preferences(ctx)
    states = {}
    for key, source in owned(ctx, "NAME_CARD_SKIN").items():
        skin = definition(catalog, "NAME_CARD_SKIN", key)
        # One completed binary acquisition condition per declared event condition.
        # This is this server's bounded progress marker; it does not invent other themes' progress.
        states[key] = {"unlock": True, "progress": [[1,1] for _ in range(skin["unlockConditionCnt"])],
            "unlockTs": source.obtained_at if source else 0}
    templates = row.templates if row else {}
    return {"nameCardStyle": {"componentOrder": row.component_order if row else [],
        "skin": {"selected": row.selected if row else catalog["default_card"], "state": states,
                 "tmpl": {key: templates.get(key,0) for key in states}},
        "misc": row.misc if row else {"showDetail": True, "showBirthday": False}}}


def edit(ctx, flag, content):
    catalog = rules(ctx.data)
    if catalog["namecard"] is None:
        raise NotImplementedFeature("此版本未导入名片显示目录")
    if type(flag) is not int or not 1 <= flag <= 15:
        raise DomainError("INVALID_NAME_CARD_FLAG", "名片编辑标记非法")
    validate(ctx)
    row = validate_preferences(ctx)
    selected = row.selected if row else catalog["default_card"]
    components = row.component_order if row else []
    misc = row.misc if row else {"showDetail": True, "showBirthday": False}
    templates = dict(row.templates) if row else {}
    if flag & (2 | 8):
        key = content.get("skinId")
        if key not in owned(ctx, "NAME_CARD_SKIN"):
            raise DomainError("NAME_CARD_NOT_OWNED", "此账号尚未获得该名片主题")
        skin = definition(catalog, "NAME_CARD_SKIN", key)
        if flag & 2:
            selected = key
        if flag & 8:
            index = content.get("skinTmpl")
            if (type(index) is not int or not 0 <= index < skin["skinTmplCnt"]
                    or not skin["canChangeTmpl"] and index != 0):
                raise DomainError("INVALID_NAME_CARD_TEMPLATE", "此名片模板不可选")
            templates[key] = index
    if flag & 1:
        components = content.get("component")
        if (type(components) is not list or len(components) > catalog["namecard"]["consts"]["removableModuleMaxCount"]
                or any(type(k) is not str or k not in catalog["namecard"]["removableModuleData"] for k in components)
                or len(set(components)) != len(components)):
            raise DomainError("INVALID_NAME_CARD_COMPONENTS", "名片模块超出范围或重复")
    if flag & 4:
        misc = content.get("misc")
        if type(misc) is not dict or set(misc) != {"showDetail", "showBirthday"} or any(type(v) is not bool for v in misc.values()):
            raise DomainError("INVALID_NAME_CARD_MISC", "名片展示偏好缺失或非法")
    if row is None:
        row = m.NameCardPreference(account_id=ctx.account_id, gamedata_hash=ctx.data.manifest["hash"],
            policy=POLICY, catalog_hash=catalog["card_hash"])
        ctx.session.add(row)
    row.selected, row.component_order, row.misc, row.templates = selected, components, misc, templates
    row.edited_at = ctx.now
    ctx.session.flush()
    ctx.emit("NameCardEdited", flag=flag, policy=POLICY)
    return {}


def preflight(data, path):
    if data is not None:
        rules(data)
    if not path.exists():
        return
    from terralocal.server.persistence.migrations import ACTIVITY_COSMETIC_REVISION, revision_at_least

    url = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if "alembic_version" in tables else None
        saved = any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in TABLES & tables)
        if data is None and saved:
            raise ValueError("活动外观必须提供匹配的数据目录")
        if TABLES - tables:
            if saved or version and revision_at_least(version[0], ACTIVITY_COSMETIC_REVISION):
                raise ValueError("活动外观存档缺少来源或偏好表，不能补空")
            return
        if not saved:
            return
        for name in TABLES:
            if db.execute(f"PRAGMA foreign_key_check({name})").fetchone():
                raise ValueError("活动外观的领取来源引用不完整")
    from terralocal.server.domain.activity_rewards import validate as validate_rewards
    from terralocal.server.domain.context import Context

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for owner in session.scalars(select(m.Account.id)):
                validate_rewards(Context(session, data, owner))
    except (DomainError, ValueError, KeyError, TypeError) as error:
        raise ValueError("活动外观存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
