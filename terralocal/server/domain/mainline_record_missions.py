"""Single-battle notebook tasks from a frozen stage rule and selected exit facts."""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from types import SimpleNamespace

from terralocal.server.domain.battle_usage import MAX_ROWS, MAX_TOTAL
from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.mainline_records import identifier
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

POLICY = "mainline-record-reach-exit-v1"
CODEC = "cn-2.7.71-mainline-reach-exit-v1"
KEY = "mainline_record_mission_admission"
FACTS = "mainline_record_mission_facts"
FACTS_HASH = "mainline_record_mission_facts_hash"
TABLE = "mainline_record_missions"


@dataclass(frozen=True)
class ReachExitFacts:
    rows: tuple[tuple[str, bool, int], ...] | None

    def __post_init__(self):
        if self.rows is None:
            return
        if type(self.rows) is not tuple or len(self.rows) > MAX_ROWS:
            raise ValueError("出口事件计数池非法")
        seen, total = set(), 0
        for row in self.rows:
            if (type(row) is not tuple or len(row) != 3 or not identifier(row[0])
                    or type(row[1]) is not bool or type(row[2]) is not int or not 0 <= row[2] <= MAX_TOTAL
                    or (row[0], row[1]) in seen):
                raise ValueError("出口事件计数非法或重复")
            seen.add((row[0], row[1]))
            total += row[2]
        if total > MAX_TOTAL:
            raise ValueError("出口事件计数超出本地预算")
        object.__setattr__(self, "rows", tuple(sorted(self.rows)))

    def canonical(self):
        return {"codec": CODEC, "rows": None if self.rows is None else [list(row) for row in self.rows]}

    @property
    def count(self):
        return None if self.rows is None else sum(count for _, invalid_kill, count in self.rows if not invalid_kill)


def restore_facts(value):
    if (type(value) is not dict or set(value) != {"codec", "rows"} or value["codec"] != CODEC
            or value["rows"] is not None and (type(value["rows"]) is not list
                or any(type(row) is not list for row in value["rows"]))):
        raise ValueError("出口事件存档格式非法")
    facts = ReachExitFacts(None if value["rows"] is None else tuple(tuple(row) for row in value["rows"]))
    if not same_json_value(value, facts.canonical()):
        raise ValueError("出口事件存档未规范化")
    return facts


def _catalog(data):
    if (data is None or "zone_table" not in data.manifest["tables"]
            or not data.table("zone_table").get("zoneRecordGroupedData")):
        return None
    return data.mainline_records


def bind(ctx, source):
    catalog = _catalog(ctx.data)
    rule = catalog.missions.get(source.stage_id) if catalog else None
    if rule is not None and not source.practice and source.native_context.get("formation_mode") in {
            "PLAYER_SQUAD", "AUTO_BATTLE"}:
        source.native_context = {**source.native_context, KEY: {
            "policy": POLICY, "gamedata_hash": ctx.data.manifest["hash"], **rule.wire()}}


def _admitted(data, source):
    context = source.native_context
    if type(context) is not dict or KEY not in context:
        if type(context) is dict and (FACTS in context or FACTS_HASH in context):
            raise ValueError("出口事件记录缺少开战任务绑定")
        return None
    catalog = _catalog(data)
    rule = catalog.missions.get(source.stage_id) if catalog else None
    if (rule is None or source.practice or context.get("formation_mode") not in {"PLAYER_SQUAD", "AUTO_BATTLE"}
            or context.get("gamedata_hash") != data.manifest["hash"]
            or not same_json_value(context[KEY], {"policy": POLICY,
                "gamedata_hash": data.manifest["hash"], **rule.wire()})):
        raise ValueError("出口事件开战任务与具体关卡、模式或匹配数据不符")
    return rule


def rule_for_counters(ctx, source):
    try:
        return _admitted(ctx.data, source)
    except (ValueError, TypeError, KeyError) as error:
        raise DomainError("MAINLINE_MISSION_ADMISSION_INVALID", str(error), 503) from error


def prepare(ctx, source, facts):
    rule = rule_for_counters(ctx, source)
    if rule is None:
        if facts is not None:
            raise DomainError("MAINLINE_MISSION_FACTS_UNEXPECTED", "此战斗未绑定出口事件任务")
        return None
    facts = ReachExitFacts(None) if facts is None else facts
    if type(facts) is not ReachExitFacts or any(row[0] not in rule.enemies for row in facts.rows or ()):
        raise DomainError("MAINLINE_MISSION_FACTS_INVALID", "出口事件计数与此战斗的任务不符")
    return facts


def _saved_facts(source, rule):
    context = source.native_context
    if FACTS not in context and FACTS_HASH not in context:
        return None
    facts = restore_facts(context.get(FACTS))
    if (context.get(FACTS_HASH) != fingerprint(facts.canonical())
            or any(row[0] not in rule.enemies for row in facts.rows or ())):
        raise ValueError("出口事件事实或其任务范围不符")
    return facts


def check_retry(ctx, source, facts):
    rule = rule_for_counters(ctx, source)
    if rule is None:
        return
    try:
        saved = _saved_facts(source, rule)
        if saved is None:
            raise ValueError("已结算战斗缺少原出口事件事实，不能补造任务")
    except (ValueError, TypeError, KeyError) as error:
        raise DomainError("MAINLINE_MISSION_STATE_INVALID", str(error), 503) from error
    if not same_json_value(saved.canonical(), facts.canonical()):
        raise DomainError("SETTLEMENT_CONFLICT", "重复结算的出口事件计数不一致", 409)


def credit(ctx, source, facts, stars):
    if facts is None:
        return
    rule = rule_for_counters(ctx, source)
    value = facts.canonical()
    source.native_context = {**source.native_context, FACTS: value, FACTS_HASH: fingerprint(value)}
    if stars != 3 or facts.count is None or facts.count < rule.target:
        return
    old = ctx.session.get(m.MainlineRecordMission, (ctx.account_id, source.stage_id))
    if old is None:
        ctx.session.add(m.MainlineRecordMission(account_id=ctx.account_id, stage_id=source.stage_id,
            mission_id=rule.mission_id, gamedata_hash=ctx.data.manifest["hash"], policy=POLICY,
            battle_id=source.id, achieved_at=ctx.now))
        ctx.emit("MainlineRecordMissionCompleted", stage_id=source.stage_id, mission_id=rule.mission_id,
                 battle_id=source.id, policy=POLICY)


def _validate(data, row, source, progress):
    if source is None:
        raise ValueError("主线附加任务缺少来源战斗")
    rule = _admitted(data, source)
    facts = _saved_facts(source, rule) if rule is not None else None
    if (rule is None or row.policy != POLICY or row.gamedata_hash != data.manifest["hash"]
            or row.mission_id != rule.mission_id or row.stage_id != source.stage_id
            or row.account_id != source.account_id or source.state != "FINISHED" or source.practice
            or type(row.achieved_at) is not int or not 0 <= row.achieved_at <= MAX_TIMESTAMP
            or row.achieved_at != source.finished_at or type(source.settlement) is not dict
            or type(source.settlement.get("stars")) is not int or source.settlement["stars"] != 3
            or type(source.native_context.get("settlement_hash")) is not str
            or re.fullmatch(r"[0-9a-f]{64}", source.native_context["settlement_hash"]) is None
            or facts is None or facts.count is None or facts.count < rule.target
            or progress is None or type(progress.stars) is not int or progress.stars != 3
            or type(progress.clear_count) is not int or progress.clear_count < 1):
        raise ValueError("主线附加任务缺少同账号、同关卡三星通关及出口事件证据")
    return rule, facts


def require(ctx, stage_id):
    catalog = _catalog(ctx.data)
    if catalog is None or stage_id not in catalog.missions:
        raise DomainError("MAINLINE_RECORD_MISSION_UNSUPPORTED", "此奖励的附加任务规则尚未适配", 501)
    row = ctx.session.get(m.MainlineRecordMission, (ctx.account_id, stage_id))
    if row is None:
        raise DomainError("MAINLINE_RECORD_MISSION_NOT_COMPLETE", "尚未在对应关卡三星通关并完成出口事件任务", 409)
    try:
        _validate(ctx.data, row, ctx.session.get(m.BattleSession, row.battle_id),
                  ctx.session.get(m.StageProgress, (ctx.account_id, stage_id)))
    except (ValueError, TypeError, KeyError) as error:
        raise DomainError("MAINLINE_MISSION_STATE_INVALID", str(error), 503) from error
    return row


def snapshot(ctx):
    result = {}
    for row in ctx.rows(m.MainlineRecordMission):
        require(ctx, row.stage_id)
        rule = ctx.data.mainline_records.missions[row.stage_id]
        # The consumer requires state > 0. Value 1 and capped progress are the
        # documented local projection of a completed single-battle condition.
        result[row.stage_id] = {"state": 1, "process": {"target": rule.target, "value": rule.target}}
    return result


def preflight(data, path):
    """Validate before any migration; never infer tasks from historical stars."""
    if not path.exists():
        return set()
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = db.execute("SELECT version_num FROM alembic_version").fetchone() if 'alembic_version' in tables else None
        from terralocal.server.persistence.migrations import MAINLINE_MISSION_REVISION, revision_at_least

        if version and revision_at_least(version[0], MAINLINE_MISSION_REVISION) and TABLE not in tables:
            raise ValueError("主线附加任务数据库版本缺少必要任务表")
        rows = list(db.execute(f'SELECT * FROM "{TABLE}"')) if TABLE in tables else []
        sources = {}
        if 'battle_sessions' in tables and any(r[1] == 'native_context' for r in db.execute('PRAGMA table_info(battle_sessions)')):
            for raw in db.execute('SELECT id,account_id,stage_id,practice,state,native_context,settlement,finished_at '
                                  'FROM battle_sessions WHERE native_context IS NOT NULL'):
                context = json.loads(raw['native_context'])
                if type(context) is not dict or not any(key in context for key in (KEY, FACTS, FACTS_HASH)):
                    continue
                source = SimpleNamespace(**{**dict(raw), 'native_context':context,
                    'settlement': json.loads(raw['settlement']) if raw['settlement'] is not None else None})
                if source.practice not in (0, 1):
                    raise ValueError("主线附加任务的来源战斗模式非法")
                rule = _admitted(data, source)
                if rule is not None:
                    facts = _saved_facts(source, rule)
                    if facts is not None and source.state not in {"FINISHED", "ABORTED"}:
                        raise ValueError("未结算战斗不能保存最终出口事件事实")
                sources[source.id] = source
        if TABLE not in tables and sources:
            raise ValueError("主线附加任务表缺失，不能重建为空任务")
        owners = {r[0] for r in db.execute('SELECT id FROM accounts')} if rows or sources else set()
        if any(s.account_id not in owners for s in sources.values()):
            raise ValueError("主线附加任务的战斗缺少所属账号")
        completed = set()
        for raw in rows:
            row = SimpleNamespace(**dict(raw))
            progress_raw = db.execute('SELECT stars,clear_count FROM stage_progress WHERE account_id=? AND stage_id=?',
                (row.account_id,row.stage_id)).fetchone()
            progress = SimpleNamespace(**dict(progress_raw)) if progress_raw else None
            _validate(data, row, sources.get(row.battle_id), progress)
            completed.add((row.account_id,row.stage_id))
        for source in sources.values():
            rule = _admitted(data, source)
            facts = _saved_facts(source, rule)
            if (facts is not None and facts.count is not None and facts.count >= rule.target
                    and source.state == "FINISHED" and type(source.settlement) is dict
                    and type(source.settlement.get("stars")) is int and source.settlement["stars"] == 3
                    and (source.account_id,source.stage_id) not in completed):
                raise ValueError("出口事件已证明任务完成，但对应的持久化任务记录缺失")
        return completed
