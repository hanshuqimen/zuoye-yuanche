"""Room/labor projection for explicitly versioned construction saves.

Worker positions and AP are projected only from their explicit histories.
Production jobs, orders, clues and recruitment refreshes are not invented.
Native UI consumption remains a separate acceptance gate.
"""
import copy

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import building_diy as diy
from terralocal.server.domain import building_staffing as staff
from terralocal.server.domain.building_training import snapshot as training_snapshot
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_state import TRANSPORT
from terralocal.server.persistence import models as m


def _diy():
    return {"wallPaper": None, "floor": None, "carpet": [], "other": []}


def empty_node(source, kind, level, at):
    phase = source.phase(kind, level)
    if kind in TRANSPORT:
        return None  # No corresponding PlayerBuildingRoom bucket exists.
    if kind == "CONTROL":
        return {"buff": {"global": {"apCost": 0}}, "apCost": source.base_ap_cost, "presetQueue": []}
    if kind == "POWER":
        return {"buff": {"laborSpeed": 0.0}, "presetQueue": []}
    if kind == "WORKSHOP":
        return {"buff": {"rate": {"all": 1.0}, "apRate": {}, "frate": [], "goldFree": {},
            "cost": {"type": "", "limit": 0, "reduction": 0},
            "costRe": {"type": "", "from": 0, "change": 0}, "costFormula": None,
            "costForce": {"type": "", "cost": 0}, "costDevide": None}}
    if kind == "DORMITORY":
        return {"buff": {"apCost": {"all": 0, "single": {"target": None, "value": 0}}},
            "comfort": 0, "diySolution": _diy(), "lockQueue": [0] * phase["maxStationedNum"]}
    if kind == "PRIVATE":
        return {"owners": [], "comfort": 0, "diySolution": _diy()}
    if kind == "TRAINING":
        return {"buff": {"speed": 0.0, "reduceTimeBd": {"activated": False, "cnt": 0}},
            "lastUpdateTime": at, "trainer": {"state": 0, "charInstId": -1},
            "trainee": {"state": 0, "charInstId": -1, "processPoint": 0.0, "speed": 1.0, "targetSkill": -1},
            "completeWorkTime": -1}
    if kind == "HIRE":
        return {"buff": {"speed": 0.0}, "recruitSlotId": 0, "state": 0, "processPoint": 0.0,
            "speed": source.hire_speeds[level], "lastUpdateTime": at, "refreshCount": 0,
            "completeWorkTime": -1, "presetQueue": []}
    if kind == "MEETING":
        return {"visitedUser": [], "buff": {"speed": 0.0}, "state": 0, "processPoint": 0, "speed": 0.0,
            "ownStock": [], "receiveStock": [], "board": {}, "socialReward": {"daily": False, "search": False},
            "dailyReward": None, "received": 0, "infoShare": {"ts": -1, "reward": 0}, "lastUpdateTime": at,
            "presetQueue": [], "messageLeave": {"inUse": False, "lastVisitTs": -1, "lastShowTs": -1,
                "lastUpdateSpTs": -1, "sp": {"lastWeek": 0, "lastWeekSum": 0, "thisWeek": 0, "thisWeekSum": 0}},
            "diySolution": _diy()}
    shared = {"state": 0, "lastUpdateTime": at, "completeWorkTime": -1, "presetQueue": [],
              "display": {"baseBuff": source.base_ap_cost, "buff": 0}}
    if kind == "MANUFACTURE":
        return {**shared, "buff": {"speed": 0.0, "capacity": 0}, "formulaId": "", "remainSolutionCnt": 0,
            "outputSolutionCnt": 0, "processPoint": 0.0, "saveTime": 0, "capacity": source.capacities[level],
            "apCost": source.base_ap_cost}
    if kind == "TRADING":
        return {**shared, "buff": {"speed": 0.0, "limit": 0}, "strategy": "O_GOLD",
            "stockLimit": source.order_limits[level], "apCost": 0, "stock": [], "next": None}
    raise DomainError("BUILDING_PROJECTION_UNSUPPORTED", "当前房间类型的同步尚未匹配", 501)


def snapshot(ctx):
    state, slots, versions, current = construction.history(ctx)
    training = training_snapshot(ctx)
    if state is None:
        return training
    source = getattr(ctx.data, "room_state_catalog", None)
    if source is None:
        raise DomainError("BUILDING_PROJECTION_UNAVAILABLE", "当前数据缺少匹配的房间同步目录", 503)
    definitions = ctx.data.construction_catalog
    at = max(ctx.now, state.last_observed_at)
    capacity = definitions.capacity([row.slot_id for row in slots])
    value, progress = construction._advance(state.labor_value, state.labor_progress,
        at - state.last_observed_at, capacity, definitions.labor_recover_time)
    result = {"status": {"labor": {"buffSpeed": 0.0, "processPoint": float(progress), "value": value,
        "lastUpdateTime": at, "maxValue": capacity}, "workshop": {"bonus": {}}}, "roomSlots": {}, "rooms": {}}
    for row in sorted(slots, key=lambda r: r.slot_id):
        version = current.get(row.slot_id)
        if version is None:
            result["roomSlots"][row.slot_id] = {"level": 0, "state": 0, "roomId": "NONE",
                "charInstIds": [], "completeConstructTime": -1}
            continue
        kind, level = version.room_id, version.level
        phase = source.phase(kind, level)
        result["roomSlots"][row.slot_id] = {"level": level, "state": 2, "roomId": kind,
            "charInstIds": [-1] * phase["maxStationedNum"], "completeConstructTime": -1}
        node = empty_node(source, kind, level, version.completed_at)
        if node is not None:
            result["rooms"].setdefault(kind, {})[row.slot_id] = node
    if training:
        result["roomSlots"].update(training["roomSlots"])
        for kind, nodes in training["rooms"].items():
            result["rooms"].setdefault(kind, {}).update(nodes)
    layouts = diy.latest(ctx.read_rows(m.BuildingDiyVersion))
    if layouts:
        diy_source = ctx.data.building_diy_catalog
        for slot_id, layout in layouts.items():
            node = result["rooms"]["DORMITORY"][slot_id]
            node["diySolution"] = copy.deepcopy(layout.definition["solution"])
            node["comfort"] = min(diy_source.global_limit, diy_source.limits[current[slot_id].level],
                                  layout.definition["comfort_raw"])
        occupied = diy.in_use(layouts)
        result["furniture"] = {row.item_id: {"count": row.count, "inUse": occupied[row.item_id]}
                               for row in ctx.read_rows(m.OwnedFurniture)}
    _, _, _, _, placements = staff.history(ctx, base=(state, versions, current))
    for slot_id, positions in placements.items():
        result["roomSlots"][slot_id]["charInstIds"] = list(positions)
    from terralocal.server.protocol.building_morale import snapshot as morale_snapshot

    characters, ap_projection = morale_snapshot(ctx, with_projection=True)
    if characters is not None:
        result['chars'] = characters
    from terralocal.server.protocol.building_dorm_single import snapshot as dorm_snapshot

    dormant = dorm_snapshot(ctx, projected=ap_projection)
    if dormant is not None:
        if set(dormant) != set(result['rooms'].get('DORMITORY', {})):
            raise DomainError('BUILDING_DORM_SINGLE_PROJECTION', '宿舍目标房间与当前心情来源不匹配', 503)
        for slot, fields in dormant.items():
            result['rooms']['DORMITORY'][slot].update(fields)
    from terralocal.server.protocol.building_manufacture import snapshot as manufacture_snapshot

    manufacturing = manufacture_snapshot(ctx)
    if manufacturing:
        if set(manufacturing) != set(result['rooms'].get('MANUFACTURE', {})):
            raise DomainError('BUILDING_MANUFACTURE_SOURCE_INVALID', '制造房间与联合保存来源不匹配', 503)
        result['rooms']['MANUFACTURE'].update(manufacturing)
    from terralocal.server.protocol.building_trading import snapshot as trading_snapshot

    trading = trading_snapshot(ctx)
    if trading is not None:
        if set(trading) != set(result['rooms'].get('TRADING', {})):
            raise DomainError('BUILDING_TRADING_SOURCE_INVALID', '贸易房间与联合保存来源不匹配', 503)
        result['rooms'].setdefault('TRADING', {}).update(trading)
    from terralocal.server.protocol.building_power import snapshot as power_snapshot

    charging = power_snapshot(ctx)
    if charging is not None:
        if set(charging['rooms']) != set(result['rooms'].get('POWER', {})):
            raise DomainError('BUILDING_POWER_SOURCE_INVALID', '发电房间与充能保存来源不匹配', 503)
        result['status']['labor'] = charging['labor']
        result['rooms'].setdefault('POWER', {}).update(charging['rooms'])
    from terralocal.server.protocol.building_hire import snapshot as hire_snapshot

    hiring = hire_snapshot(ctx)
    if hiring is not None:
        if set(hiring) != set(result['rooms'].get('HIRE', {})):
            raise DomainError('BUILDING_HIRE_STATE_INVALID', '办公室房间与联络来源不匹配', 503)
        result['rooms'].setdefault('HIRE', {}).update(hiring)
    from terralocal.server.protocol.building_meeting_collection import snapshot as collection_snapshot

    collection = collection_snapshot(ctx)
    if collection is not None:
        if set(collection) != set(result['rooms'].get('MEETING', {})):
            raise DomainError('BUILDING_MEETING_STATE_INVALID', '会客室房间与采集保存来源不匹配', 503)
        for slot, fields in collection.items():
            result['rooms']['MEETING'][slot].update(fields)
    from terralocal.server.domain.building_meeting import snapshot as meeting_snapshot

    clues = meeting_snapshot(ctx)
    if clues is not None:
        if set(clues) != set(result['rooms'].get('MEETING', {})):
            raise DomainError('BUILDING_MEETING_STATE_INVALID', '会客室房间与线索来源不匹配', 503)
        for slot, fields in clues.items():
            result['rooms']['MEETING'][slot].update(fields)
    from terralocal.server.domain.building_visits import visited_users

    if result['rooms'].get('MEETING'):
        visited = visited_users(ctx)
        for node in result['rooms']['MEETING'].values():
            node['visitedUser'] = list(visited)
    from terralocal.server.protocol.workshop_projection import bonus_snapshot
    from terralocal.server.protocol.workshop_projection import snapshot as workshop_snapshot

    workshop = workshop_snapshot(ctx)
    if workshop is not None:
        if set(workshop) != set(result['rooms'].get('WORKSHOP', {})):
            raise DomainError('BUILDING_WORKSHOP_PROJECTION_INVALID', '加工站成本预览与当前房间不匹配', 503)
        for slot, formula in workshop.items():
            result['rooms']['WORKSHOP'][slot]['buff']['costFormula'] = formula
    bonus = bonus_snapshot(ctx)
    if bonus is not None:
        result['status']['workshop']['bonus'] = bonus
    return result
