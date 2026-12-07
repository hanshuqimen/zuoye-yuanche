"""Compile downloaded public Penguin Statistics data without network access.

Joint observed patterns retain correlations. Source sample weights are never
renormalized from an incomplete subset. Furniture identity and missing first
pass quantities use explicitly labelled local policies rather than asserting
official equivalence.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.battle_rules import available as modern_rules
from terralocal.server.gamedata.drops import DefinitionDropCatalog, DropCatalog, read_json
from terralocal.server.gamedata.ordinary_stages import ordinary_mode, protection_ranges, shared_sub_mode
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.gamedata.stage_validity import timestamp

PATTERN_URL = "https://penguin-stats.io/PenguinStats/api/v2/result/pattern?server=CN&show_all_patterns=true"
STAGE_URL = "https://penguin-stats.io/PenguinStats/api/v2/stages"
LOCAL_FIRST_PASS = "GameData ONCE display entries; local quantity=1 where the table omits counts"
FURNITURE_POLICY = "Local uniform choice from GameData furniture labelled lucky stage drops; official pool weights unknown"


def ordinary_stage(stage, protection, diff_groups=None, stages=None, *, modern=False, archive=False, data=None) -> bool:
    mode = (modern and stage.get("stageType") in {"MAIN", "SUB", "ACTIVITY"}
            and stage.get("difficulty") == "NORMAL" and stage.get("diffGroup") == "NONE") if archive else ordinary_mode(
                stage, diff_groups, stages) or modern and shared_sub_mode(data, stage)
    return (mode and not stage.get("isStoryOnly")
            and not stage.get("isPredefined") and not stage.get("isHardPredefined")
            and not stage.get("isStagePatch") and stage.get("apCost", -1) >= 0
            and (modern or stage.get("apProtectTimes", 0) == 0
                 and protection_ranges(stage, protection) is not None))


def reward(data, item_id, count):
    if type(count) is not int or not 1 <= count <= 100_000:
        raise ValueError("物品数量超出范围")
    return {"id": item_id, "count": count,
            "type": "FURN" if item_id == "furni" else data.item(item_id)["itemType"]}


def counted_rewards(data, source):
    return [reward(data, entry["id"], entry["count"]) for entry in source]


def first_rewards(data, definition):
    info = definition.get("stageDropInfo") or {}
    declared = info.get("firstPassRewards")
    if declared is not None:
        first_pass = counted_rewards(data, declared)
        basis = "Explicit GameData firstPassRewards counts"
    else:
        first_pass = [reward(data, entry["id"], 1) for entry in info.get("displayRewards") or []
                      if entry["dropType"] == "ONCE"]
        basis = LOCAL_FIRST_PASS
    declared_complete = info.get("firstCompleteRewards")
    if declared_complete is not None:
        first_complete = counted_rewards(data, declared_complete)
    else:
        first_complete = [reward(data, entry["id"], 1) for entry in info.get("displayRewards") or []
                          if entry["dropType"] == "COMPLETE" and entry["id"] != "4002"]
        if first_complete:
            basis += "; COMPLETE display quantity=1"
    # The domain's GameData diamondOnceDrop already grants first three-star OP.
    if definition.get("diamondOnceDrop", 0):
        first_complete = [entry for entry in first_complete if entry["id"] != "4002"]
    # Character awards use Context.rewards/acquire_standard, shared with the
    # predefined training path. Do not exclude an entire ordinary stage just
    # because its one-time reward includes an operator.
    for entry in first_pass + first_complete:
        if entry["type"] == "CHAR" and data.character(entry["id"]).get("isNotObtainable"):
            raise ValueError("首次奖励引用不可获取干员")
    return first_pass, first_complete, basis


def stage_patterns(data, definition, public, records):
    # Penguin labels mainline side stages SUB; the frozen client keeps their
    # stageType MAIN and distinguishes them with appearanceStyle SUB. Require
    # that explicit pair, rather than admitting every SUB/public type mismatch.
    source_types = ({"ACTIVITY"} if definition.get("stageType") == "ACTIVITY" else
                    {"SUB"} if definition.get("stageType") == "SUB" else
                    {"MAIN", "SUB"} if definition.get("appearanceStyle") == "SUB" else {"MAIN"})
    if public.get("apCost") != definition["apCost"] or public.get("stageType") not in source_types:
        raise ValueError("来源关卡类型或理智费用与 GameData 不匹配")
    if public.get("existence", {}).get("CN", {}).get("exist") is not True:
        raise ValueError("来源没有开放的国服关卡")
    active = [entry for entry in records if entry.get("end") is None]
    if not active:
        raise ValueError("没有开放时间范围的完整组合样本")
    starts = {entry.get("start") for entry in active}
    samples = {entry.get("times") for entry in active}
    if len(starts) != 1 or len(samples) != 1:
        raise ValueError("组合统计混用了不同时间范围或样本数")
    start, count = starts.pop(), samples.pop()
    if type(start) is not int or start < 0 or type(count) is not int or count < 1:
        raise ValueError("组合统计时间或样本数无效")
    displayed = {entry["id"] for entry in (definition.get("stageDropInfo") or {}).get(
        "displayDetailRewards") or [] if entry["dropType"] not in {"ONCE", "COMPLETE"}}
    bounds = defaultdict(lambda: [0, 0])
    for entry in public.get("dropInfos") or []:
        item_id = entry.get("itemId")
        if item_id is None:
            continue  # Group-size bounds are not item-quantity bounds.
        lower, upper = entry["bounds"]["lower"], entry["bounds"]["upper"]
        if type(lower) is not int or type(upper) is not int or not 0 <= lower <= upper <= 100_000:
            raise ValueError("来源数量范围无效")
        bounds[item_id][0] += lower
        bounds[item_id][1] += upper
    outcomes = []
    signatures = set()
    for entry in active:
        weight = entry["quantity"]
        if type(weight) is not int or weight < 1:
            raise ValueError("组合样本权重必须为正整数")
        amounts = {}
        for drop in entry["pattern"]["drops"]:
            item_id, quantity = drop["itemId"], drop["quantity"]
            if item_id in amounts or item_id not in bounds:
                raise ValueError("组合物品重复或不在来源目录")
            if item_id != "furni" and item_id not in displayed:
                raise ValueError("组合物品与匹配 GameData 的关卡目录不同")
            if type(quantity) is not int or not 1 <= quantity <= bounds[item_id][1]:
                raise ValueError("组合数量超出来源范围")
            amounts[item_id] = quantity
        if any(amounts.get(item_id, 0) < interval[0] for item_id, interval in bounds.items()):
            raise ValueError("组合缺少来源定义的必掉物品")
        signature = tuple(sorted(amounts.items()))
        if signature in signatures:
            raise ValueError("重复的组合样本")
        signatures.add(signature)
        outcomes.append({"weight": weight, "rewards": [reward(data, k, v) for k, v in signature]})
    if sum(row["weight"] for row in outcomes) != count:
        raise ValueError("组合统计未覆盖全部样本；请使用 show_all_patterns=true")
    # Sorting also makes reordered downloads yield the same local catalog.
    outcomes.sort(key=lambda row: fingerprint(row["rewards"]))
    all_ids = sorted({r["id"] for row in outcomes for r in row["rewards"]})
    quantities = [{r["id"]: r["count"] for r in row["rewards"]} for row in outcomes]
    minima = {k: min(row.get(k, 0) for row in quantities) for k in all_ids}
    maxima = {k: max(row.get(k, 0) for row in quantities) for k in all_ids}
    guaranteed = [reward(data, k, v) for k, v in minima.items() if v]
    debug = [reward(data, k, v) for k, v in maxima.items() if v]
    first_pass, first_complete, basis = first_rewards(data, definition)
    return {"ap_cost": definition["apCost"], "sample_count": count, "interval_start": start,
            "interval_end": None, "patterns": outcomes, "guaranteed_rewards": guaranteed,
            "custom_rewards": guaranteed, "debug_rewards": debug,
            "first_pass_rewards": first_pass, "first_complete_rewards": first_complete,
            "first_pass_basis": basis}


def compile_penguin(patterns_path: Path, stages_path: Path, data, *, mode="official-like", at=None):
    if at is not None:
        timestamp(at)
        if at <= 0:
            raise ValueError("编译完整关卡来源必须提供正数服务器时间")
    patterns, stages = read_json(patterns_path), read_json(stages_path)
    if not isinstance(patterns, dict) or not isinstance(patterns.get("pattern_matrix"), list):
        raise ValueError("组合文件必须含 pattern_matrix 列表")
    if not isinstance(stages, list):
        raise ValueError("关卡文件必须为列表")
    grouped = defaultdict(list)
    for row in patterns["pattern_matrix"]:
        if not isinstance(row, dict) or not isinstance(row.get("stageId"), str):
            raise ValueError("组合条目缺少关卡标识")
        grouped[row["stageId"]].append(row)
    by_stage = {}
    for row in stages:
        if not isinstance(row, dict) or not isinstance(row.get("stageId"), str) or row["stageId"] in by_stage:
            raise ValueError("来源关卡标识缺失或重复")
        by_stage[row["stageId"]] = row
    source_hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (patterns_path, stages_path)]
    table = data.table("stage_table")
    protection, diff_groups = table.get("apProtectZoneInfo", {}), table.get("diffGroupTable")
    by_location = defaultdict(list)
    for row in by_stage.values():
        zone, code = row.get("zoneId"), row.get("code")
        if isinstance(zone, str) and isinstance(code, str):
            by_location[(zone, code)].append(row)
    imported, excluded, stage_sources, source_ids = {}, {}, {}, {}
    modern = at is not None and modern_rules(data)
    for stage_id, base in data.stages.items():
        try:
            selected = data.select_stage(stage_id, at) if at is not None else None
            if at is not None and selected is None:
                continue
            definition = selected.data if selected else base
            archive = selected is not None and selected.source == "retro_table"
            if not ordinary_stage(definition, protection, diff_groups, data.stages, modern=modern, archive=archive, data=data):
                continue
            public = by_stage.get(stage_id)
            if archive:
                matches = by_location[(definition.get("zoneId"), definition.get("code"))]
                if len(matches) != 1:
                    raise ValueError("归档区域及关卡代号没有唯一对应的统计来源")
                public = matches[0]
            if public is None:
                raise ValueError("来源关卡目录缺失")
            row = stage_patterns(data, definition, public, grouped[public["stageId"]])
            if archive:
                window = data.retro.validity.get(stage_id)
                if window is None or window.start < 0 or window.end >= 0 or row["interval_start"] != window.start * 1000:
                    raise ValueError("归档统计时间范围与完整关卡开放定义不同")
            imported[stage_id] = row
            if selected:
                stage_sources[stage_id], source_ids[stage_id] = selected.source, public["stageId"]
        except (ValueError, KeyError, TypeError, DomainError) as exc:
            excluded[stage_id] = exc.message if isinstance(exc, DomainError) else str(exc)
    if not imported:
        raise ValueError("没有与 GameData 匹配的完整普通关卡组合")
    furniture = sorted(item_id for item_id, row in data.furnitures.items()
                       if row.get("obtainApproach") in {"家具商店购买，部分关卡幸运掉落", "部分关卡幸运掉落"})
    raw = {"schema_version": 1, "gamedata_hash": data.manifest["hash"],
           "policy_version": f"penguin-cn-joint-v1-{source_hashes[0][:12]}", "mode": mode,
           "sources": [{"name": "Penguin Statistics CN " + name, "url": url,
                        "sha256": digest, "license": "CC-BY-NC-4.0"}
                       for name, url, digest in zip(("joint patterns", "stage bounds"),
                                                    (PATTERN_URL, STAGE_URL), source_hashes, strict=True)],
           "furniture_pool": furniture, "furniture_policy": FURNITURE_POLICY, "stages": imported}
    if at is not None:
        raw.update(schema_version=2, stage_sources=stage_sources, source_stage_ids=source_ids,
                   policy_version=f"penguin-cn-selected-v2-{source_hashes[0][:12]}")
    catalog = (DefinitionDropCatalog if at is not None else DropCatalog).model_validate(raw)
    catalog.validate_data(data)
    reasons = defaultdict(int)
    for reason in excluded.values():
        reasons[reason] += 1
    return catalog, {"supported_stages": len(imported), "excluded_stages": excluded,
                     "selected_at": at, "stage_sources": stage_sources, "source_stage_ids": source_ids,
                     "excluded_reasons": dict(reasons), "policy_notes": [LOCAL_FIRST_PASS, FURNITURE_POLICY,
                         "Observed joint patterns are empirical; no claim of official probability equivalence",
                         "Guaranteed/custom defaults use observed per-item minima; debug uses maxima"]}
