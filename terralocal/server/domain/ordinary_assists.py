"""Owned support in the ordinary native battle family, separate from proxies.

M120060 -> Guide12 -> M112068 selects tr_05; M112066 requires native PASS.
M174821/M174822 do not save an ordinary borrowed formation as an auto battle.
Credit settlement and friend requests remain independent social capabilities.
"""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from terralocal.server.domain import battle_assists
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "cn-2.7.71-ordinary-assist-v1"
KEY = "ordinary_assist"
GATE = "tr_05"


def _stage_condition(data, source, captured, admission):
    from terralocal.server.gamedata.stage_start import requirements

    try:
        rule = requirements(data, source.stage_id)
    except DomainError as error:
        raise ValueError("普通助战关卡准入定义无效") from error
    if rule is None:
        if admission is not None:
            raise ValueError("普通助战混入不存在的关卡准入")
        return
    if (type(admission) is not dict or set(admission) != {"rules_hash", "passed_before"}
            or admission["rules_hash"] != fingerprint(rule) or type(admission["passed_before"]) is not bool):
        raise ValueError("普通助战缺少开战时的关卡准入")
    if rule["first_pass_only"] and admission["passed_before"]:
        return
    excluded = rule["excluded_assists"]
    if captured.selected.charId in excluded or captured.selected.currentTmpl in excluded:
        raise ValueError("当前关卡不允许借用这名助战")
    if any(not any(row["charId"] == cid and row["evolvePhase"] >= phase for row in source.squad_snapshot)
           for cid, phase in rule["operators"].items()):
        raise ValueError("助战不能替代关卡要求的自有干员")


def _parent(source):
    return {"account_id": source.account_id, "started_at": source.started_at,
            "native_context": source.native_context, "squad_snapshot": source.squad_snapshot}


def validate(data, source):
    context = source.native_context
    if not isinstance(context, dict) or not ({KEY, "assist_capture"} & context.keys()):
        return None
    if context.get("formation_mode") == "CRISIS_V2" and KEY not in context:
        return None  # The dedicated Crisis start seal remains authoritative.
    value = context.get(KEY)
    fields = {"policy", "battle_id", "stage_id", "gate_stage", "practice", "formation_hash", "capture_hash", "hash"}
    if isinstance(value, dict) and "stage_admission" in value:
        fields.add("stage_admission")
    if (data is None or type(value) is not dict or set(value) != fields
            or value["policy"] != POLICY or value["battle_id"] != source.id
            or value["stage_id"] != source.stage_id or value["gate_stage"] != GATE
            or type(value["practice"]) is not bool or value["practice"] != source.practice
            or context.get("formation_mode") != "PLAYER_SQUAD" or GATE not in data.stages
            or value["formation_hash"] != fingerprint(source.squad_snapshot)
            or value["hash"] != fingerprint({key: entry for key, entry in value.items() if key != "hash"})):
        raise ValueError("普通助战缺少匹配的开战、编队或版本记录")
    captured = battle_assists.from_battle(data, _parent(source))
    if captured is None or value["capture_hash"] != captured.hash:
        raise ValueError("普通助战借用快照与开战绑定不一致")
    if context.get("gamedata_hash") != captured.gamedata_hash:
        raise ValueError("普通助战与原战斗数据版本不一致")
    _stage_condition(data, source, captured, value.get("stage_admission"))
    return captured


def require(data, source):
    try:
        return validate(data, source)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise DomainError("BATTLE_ASSIST_STATE_INCOMPATIBLE", "普通助战历史无法验证，请保留存档", 503) from error


def bind(ctx, source, payload, slot_count):
    from terralocal.server.domain.battle import unlocked

    if GATE not in ctx.data.stages:
        raise DomainError("BATTLE_ASSIST_GATE_UNAVAILABLE", "当前数据缺少助战解锁关卡", 503)
    gate = ctx.session.get(m.StageProgress, (ctx.account_id, GATE))
    if gate is None or gate.stars < 1 or not unlocked(ctx, GATE):
        raise DomainError("BATTLE_ASSIST_LOCKED", "请先完成TR-5再使用助战", 409)
    capture = battle_assists.prepare(ctx, payload, slot_count=slot_count, owned=source.squad_snapshot)
    value = {"policy": POLICY, "battle_id": source.id, "stage_id": source.stage_id,
        "gate_stage": GATE, "practice": source.practice, "formation_hash": fingerprint(source.squad_snapshot),
        "capture_hash": capture["hash"]}
    from terralocal.server.gamedata.stage_start import requirements

    condition = requirements(ctx.data, source.stage_id)
    if condition is not None:
        progress = ctx.session.get(m.StageProgress, (ctx.account_id, source.stage_id))
        value["stage_admission"] = {"rules_hash": fingerprint(condition),
                                    "passed_before": progress is not None and progress.stars > 0}
        try:
            _stage_condition(ctx.data, source, battle_assists.Capture.model_validate(capture), value["stage_admission"])
        except ValueError as error:
            raise DomainError("BATTLE_ASSIST_STAGE_CONFLICT", str(error), 409) from error
    value["hash"] = fingerprint(value)
    source.native_context = {**source.native_context, "assist_capture": capture, KEY: value}
    validate(ctx.data, source)


def no_proxy(data, source):
    if require(data, source) is not None:
        raise DomainError("ASSIST_REPLAY_UNAVAILABLE", "使用普通助战的战斗不能保存或覆盖代理记录", 409)


def profile(data, source):
    capture = validate(data, source)
    if capture is None:
        return None
    return {"capture_hash": capture.hash, "character_id": capture.selected.charId,
        "template_id": capture.selected.currentTmpl,
        "profession": data.character_profession(capture.selected.charId, capture.selected.currentTmpl)}


def preflight(data, path):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='battle_sessions'").fetchone():
            return
        for row in db.execute("SELECT * FROM battle_sessions WHERE instr(native_context,?)>0 OR instr(native_context,?)>0",
                              (KEY, "assist_capture")):
            source = dict(row)
            source.update(native_context=json.loads(row["native_context"]),
                squad_snapshot=json.loads(row["squad_snapshot"]), practice=bool(row["practice"]))
            validate(data, SimpleNamespace(**source))
