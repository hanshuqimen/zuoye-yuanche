"""Durable LOCAL training attempts, independent of unverified native codecs.

The protocol adapter must supply an already validated outcome. This module
does not decode a client result, grant rewards, unlock strategies, or assert
the native meaning of trainingModeFin. It keeps the required owned provenance.
"""

import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "autochess-local-training-session-v1"
EVENT = "AutoChessLocalTraining"
OUTCOMES = frozenset({"CLEAR", "FAILED", "ABANDONED"})


def bad():
    return DomainError("AUTOCHESS_TRAINING_SAVE", "卫戍训练来源、账号或完整事件不匹配", 503)


def _key(value):
    if type(value) is not str or not 1 <= len(value) <= 128 or any(c.isspace() for c in value):
        raise ValueError("训练标识无效")
    return value


def _uuid(value):
    if type(value) is not str or str(uuid.UUID(value)) != value:
        raise ValueError("训练事件标识无效")
    return value


def _at(value):
    if type(value) is not int or not 0 <= value <= MAX_TIMESTAMP:
        raise ValueError("训练时刻无效")
    return value


def _catalog(data):
    result = getattr(data, "autochess_catalog", None)
    if result is None:
        raise DomainError("AUTOCHESS_SOURCE_REQUIRED", "卫戍训练需要明确匹配的赛季来源", 503)
    return result


def _start_payload(row):
    result = {
        "schema": row.policy,
        "operation": "START",
        "session_id": row.id,
        "uid": row.uid,
        "sequence": row.sequence,
        "request_id": row.request_id,
        "activity_id": row.activity_id,
        "stage_id": row.stage_id,
        "mode_id": row.mode_id,
        "started_at": row.started_at,
        "source": row.source,
    }
    if row.native_context is not None:
        result["native_context"] = row.native_context
    return result


def _finish_payload(row, end):
    result = {
        "schema": POLICY,
        "operation": "FINISH",
        "session_id": row.id,
        "uid": row.uid,
        "activity_id": row.activity_id,
        "stage_id": row.stage_id,
        "mode_id": row.mode_id,
        "ended_at": end.ended_at,
        "outcome": end.outcome,
        "start_event_id": row.start_event_id,
        "currency_rewards": False,
        "band_unlock": False,
    }
    if end.native_result is not None:
        from terralocal.server.domain.autochess_training_result import EVENT_SCHEMA

        result["schema"] = EVENT_SCHEMA
        result["native_result"] = end.native_result
    return result


def validate(data, account, starts, finishes, get_event):
    """Validate complete history, including every typed source and event field."""
    try:
        if not starts and not finishes:
            return set()
        if account is None:
            raise ValueError("训练账号缺失")
        catalog = _catalog(data)
        ordered = sorted(starts, key=lambda row: row.sequence)
        if [row.sequence for row in ordered] != list(range(1, len(ordered) + 1)):
            raise ValueError("训练序列不连续")
        ends = {row.session_id: row for row in finishes}
        if len(ends) != len(finishes) or set(ends) - {row.id for row in ordered}:
            raise ValueError("结算没有所属训练")
        references, requests, last_end = set(), set(), None
        for index, row in enumerate(ordered):
            _uuid(row.id)
            _uuid(row.start_event_id)
            _key(row.request_id)
            if type(row.sequence) is not int or row.request_id in requests:
                raise ValueError("训练序列或重试标识重复")
            requests.add(row.request_id)
            _at(row.started_at)
            if (
                row.account_id != account.id
                or row.uid != account.uid
                or row.data_hash != catalog.data_hash
                or row.state not in {"OPEN", "FINISHED"}
            ):
                raise ValueError("训练账号或策略不同")
            from terralocal.server.domain.autochess_native_context import POLICY as NATIVE_POLICY
            from terralocal.server.domain.autochess_native_context import validate as validate_native

            if row.policy == POLICY:
                if row.native_context is not None:
                    raise ValueError("旧训练不能添加未绑定原版上下文")
            elif row.policy == NATIVE_POLICY:
                validate_native(row.native_context, row.activity_id, row.stage_id)
            else:
                raise ValueError("训练策略版本不同")
            plan = catalog.load_training_plan(row.source)
            admitted = catalog.training_at(row.activity_id, row.stage_id, row.started_at)
            if not same_json_value(plan, admitted) or row.mode_id != plan["mode_id"]:
                raise ValueError("训练来源、地形或模式不同")
            if last_end is not None and row.started_at < last_end:
                raise ValueError("两次训练时段重叠")
            begin = get_event(row.start_event_id)
            if begin is not None:
                _at(begin.occurred_at)
            if (
                begin is None
                or begin.account_id != account.id
                or begin.event_type != EVENT
                or begin.occurred_at != row.started_at
                or not same_json_value(begin.payload, _start_payload(row))
            ):
                raise ValueError("训练开始事件不匹配")
            references.add(row.start_event_id)
            end = ends.get(row.id)
            if end is None:
                if row.state != "OPEN" or index != len(ordered) - 1:
                    raise ValueError("未结算训练只能是最后一次")
                continue
            _uuid(end.finish_event_id)
            _at(end.ended_at)
            if (
                row.state != "FINISHED"
                or end.account_id != account.id
                or end.uid != account.uid
                or type(end.outcome) is not str
                or end.outcome not in OUTCOMES
                or end.ended_at < row.started_at
            ):
                raise ValueError("训练完成身份、结果或时刻不同")
            if end.native_result is not None:
                from terralocal.server.domain.autochess_training_result import validate as validate_result

                if row.policy != NATIVE_POLICY or validate_result(end.native_result, row) != end.outcome:
                    raise ValueError("原族训练结果与版本或布尔胜负不符")
            finish = get_event(end.finish_event_id)
            if finish is not None:
                _at(finish.occurred_at)
            if (
                finish is None
                or finish.account_id != account.id
                or finish.event_type != EVENT
                or finish.occurred_at != end.ended_at
                or not same_json_value(finish.payload, _finish_payload(row, end))
            ):
                raise ValueError("训练完成事件不匹配")
            references.add(end.finish_event_id)
            last_end = end.ended_at
        if len(references) != len(ordered) + len(finishes):
            raise ValueError("训练事件被重复引用")
        return references
    except (DomainError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise bad() from error


def history(ctx):
    starts, finishes = ctx.rows(m.AutoChessTrainingSession), ctx.rows(m.AutoChessTrainingFinish)
    references = validate(
        ctx.data,
        ctx.session.get(m.Account, ctx.account_id),
        starts,
        finishes,
        lambda ident: ctx.session.get(m.DomainEvent, ident),
    )
    actual = set(
        ctx.session.scalars(
            select(m.DomainEvent.id).where(
                m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == EVENT
            )
        )
    )
    if actual != references:
        raise bad()
    return starts, finishes


def start(ctx, activity_id, stage_id, request_id, *, native_context=None):
    """Record one owned attempt; the caller's transaction supplies serialization."""
    try:
        _key(request_id)
        _key(activity_id)
        _key(stage_id)
        _at(ctx.now)
    except ValueError as error:
        raise DomainError("AUTOCHESS_TRAINING_REQUEST", "训练重试标识或时刻无效", 409) from error
    starts, ends = history(ctx)
    for row in starts:
        if row.request_id == request_id:
            if (row.activity_id, row.stage_id) != (activity_id, stage_id):
                raise DomainError("AUTOCHESS_TRAINING_RETRY", "同一训练请求不能更换赛季或地形", 409)
            if not same_json_value(row.native_context, native_context):
                raise DomainError("AUTOCHESS_TRAINING_RETRY", "训练重试不能替换登录来源", 409)
            return {"session_id": row.id, "activity_id": row.activity_id, "stage_id": row.stage_id}
    plan = _catalog(ctx.data).training_at(activity_id, stage_id, ctx.now)
    if any(row.state == "OPEN" for row in starts):
        raise DomainError("AUTOCHESS_TRAINING_PENDING", "此账号仍有未结算的入门训练", 409)
    if ends and ctx.now < max(row.ended_at for row in ends):
        raise DomainError("AUTOCHESS_TRAINING_CLOCK", "训练时间不能回到已保存历史之前", 409)
    account = ctx.session.get(m.Account, ctx.account_id)
    if account is None:
        raise DomainError("UNKNOWN_ACCOUNT", "本地账号不存在", 404)
    from terralocal.server.domain.autochess_native_context import POLICY as NATIVE_POLICY
    from terralocal.server.domain.autochess_native_context import validate as validate_native

    if native_context is not None:
        validate_native(native_context, activity_id, stage_id)
    row = m.AutoChessTrainingSession(
        id=str(uuid.uuid4()),
        account_id=account.id,
        uid=account.uid,
        sequence=len(starts) + 1,
        request_id=request_id,
        policy=NATIVE_POLICY if native_context is not None else POLICY,
        data_hash=plan["data_hash"],
        activity_id=activity_id,
        stage_id=stage_id,
        mode_id=plan["mode_id"],
        started_at=ctx.now,
        state="OPEN",
        source=plan,
        start_event_id=str(uuid.uuid4()),
        native_context=native_context,
    )
    ctx.session.add(
        m.DomainEvent(
            id=row.start_event_id,
            account_id=account.id,
            event_type=EVENT,
            occurred_at=ctx.now,
            payload=_start_payload(row),
        )
    )
    ctx.session.flush()
    ctx.session.add(row)
    ctx.session.flush()
    history(ctx)
    return {"session_id": row.id, "activity_id": row.activity_id, "stage_id": row.stage_id}


def finish(ctx, session_id, activity_id, outcome, *, native_result=None):
    """Persist a validated internal outcome; native wire mapping is still external."""
    if type(outcome) is not str or outcome not in OUTCOMES:
        raise DomainError("AUTOCHESS_TRAINING_OUTCOME", "训练结果尚未匹配", 409)
    starts, ends = history(ctx)
    row = next((row for row in starts if row.id == session_id), None)
    if row is None:
        raise DomainError("AUTOCHESS_TRAINING_UNKNOWN", "此账号没有这次入门训练", 404)
    if type(activity_id) is not str or row.activity_id != activity_id:
        raise DomainError("AUTOCHESS_TRAINING_ACTIVITY", "训练完成赛季与开始不同", 409)
    if native_result is not None:
        from terralocal.server.domain.autochess_native_context import POLICY as NATIVE_POLICY
        from terralocal.server.domain.autochess_training_result import validate as validate_result

        try:
            if row.policy != NATIVE_POLICY or validate_result(native_result, row) != outcome:
                raise ValueError("结果与训练来源不同")
        except ValueError as error:
            raise DomainError("AUTOCHESS_TRAINING_OUTCOME", "训练完成事实尚未匹配", 409) from error
    end = next((value for value in ends if value.session_id == row.id), None)
    if end is not None:
        if end.outcome != outcome or not same_json_value(end.native_result, native_result):
            raise DomainError("AUTOCHESS_TRAINING_RETRY", "已保存训练不能更换结算结果", 409)
        return _finish_payload(row, end)
    try:
        _at(ctx.now)
        if ctx.now < row.started_at:
            raise ValueError("训练完成早于开始")
    except ValueError as error:
        raise DomainError("AUTOCHESS_TRAINING_CLOCK", "训练完成时刻无效或早于开始", 409) from error
    end = m.AutoChessTrainingFinish(
        session_id=row.id,
        account_id=row.account_id,
        uid=row.uid,
        ended_at=ctx.now,
        outcome=outcome,
        finish_event_id=str(uuid.uuid4()),
        native_result=native_result,
    )
    payload = _finish_payload(row, end)
    ctx.session.add(
        m.DomainEvent(
            id=end.finish_event_id,
            account_id=row.account_id,
            event_type=EVENT,
            occurred_at=ctx.now,
            payload=payload,
        )
    )
    ctx.session.flush()
    ctx.session.add(end)
    row.state = "FINISHED"
    ctx.session.flush()
    history(ctx)
    return payload


def records(ctx):
    starts, ends = history(ctx)
    by_id = {row.id: row for row in starts}
    return [
        {
            "session_id": end.session_id,
            "activity_id": by_id[end.session_id].activity_id,
            "mode_id": by_id[end.session_id].mode_id,
            "ended_at": end.ended_at,
            "outcome": end.outcome,
        }
        for end in sorted(ends, key=lambda value: by_id[value.session_id].sequence)
    ]


def ensure_no_native_pending(ctx):
    from terralocal.server.domain.autochess_native_context import POLICY as NATIVE_POLICY

    if ctx.rows(m.AutoChessTrainingSession):
        starts, _ends = history(ctx)
        if any(row.state == "OPEN" and row.policy == NATIVE_POLICY for row in starts):
            raise DomainError("AUTOCHESS_TRAINING_PENDING", "当前卫戍训练尚未结束", 409)


def preflight(data, path):
    """Read-only startup admission before an additive schema migration."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        managed = {m.AutoChessTrainingSession.__tablename__, m.AutoChessTrainingFinish.__tablename__}
        if not managed <= tables:
            from terralocal.server.persistence.migrations import (
                AUTOCHESS_TRAINING_REVISION,
                revision_at_least,
            )

            stamp = (
                db.execute("SELECT version_num FROM alembic_version").fetchone()
                if "alembic_version" in tables
                else None
            )
            orphan = (
                db.execute("SELECT 1 FROM domain_events WHERE event_type=? LIMIT 1", (EVENT,)).fetchone()
                if "domain_events" in tables
                else None
            )
            if (
                managed & tables
                or orphan
                or stamp
                and revision_at_least(stamp[0], AUTOCHESS_TRAINING_REVISION)
            ):
                raise ValueError("卫戍训练保存缺少版本或结算表")
            return
        try:

            def load(model, where="", parameters=()):
                name = model.__tablename__
                columns = {row[1] for row in db.execute('PRAGMA table_info("' + name + '")')}
                missing = set(model.__table__.columns.keys()) - columns
                if missing == {"native_context"} and model is m.AutoChessTrainingSession:
                    from terralocal.server.persistence.migrations import (
                        AUTOCHESS_NATIVE_REVISION,
                        revision_at_least,
                    )

                    stamp = db.execute("SELECT version_num FROM alembic_version").fetchone()
                    if stamp and revision_at_least(stamp[0], AUTOCHESS_NATIVE_REVISION):
                        raise ValueError("原版训练保存缺少登录上下文列")
                elif missing == {"native_result"} and model is m.AutoChessTrainingFinish:
                    from terralocal.server.persistence.migrations import (
                        AUTOCHESS_RESULT_REVISION,
                        revision_at_least,
                    )

                    stamp = db.execute("SELECT version_num FROM alembic_version").fetchone()
                    if stamp and revision_at_least(stamp[0], AUTOCHESS_RESULT_REVISION):
                        raise ValueError("原版训练保存缺少完成事实列")
                elif missing:
                    raise ValueError("卫戍训练保存缺少字段")
                result = []
                for raw in db.execute('SELECT * FROM "' + name + '"' + where, parameters):
                    value = dict(raw)
                    if model is m.AutoChessTrainingSession:
                        value.setdefault("native_context", None)
                    if model is m.AutoChessTrainingFinish:
                        value.setdefault("native_result", None)
                    for column in model.__table__.columns:
                        if column.type.__class__.__name__ == "JSON" and value[column.name] is not None:
                            value[column.name] = json.loads(value[column.name])
                    result.append(SimpleNamespace(**value))
                return result

            starts, ends = load(m.AutoChessTrainingSession), load(m.AutoChessTrainingFinish)
            events = {row.id: row for row in load(m.DomainEvent, " WHERE event_type=?", (EVENT,))}
            accounts = {
                row["id"]: SimpleNamespace(id=row["id"], uid=row["uid"])
                for row in db.execute("SELECT id,uid FROM accounts")
            }
            refs = set()
            for account_id in {row.account_id for row in [*starts, *ends]}:
                refs |= validate(
                    data,
                    accounts.get(account_id),
                    [r for r in starts if r.account_id == account_id],
                    [r for r in ends if r.account_id == account_id],
                    events.get,
                )
            if refs != set(events):
                raise ValueError("卫戍训练事件没有完整保存来源")
        except (DomainError, ValueError, KeyError, TypeError, AttributeError, sqlite3.DatabaseError) as error:
            raise ValueError("卫戍训练保存与完整来源或事件不匹配") from error
