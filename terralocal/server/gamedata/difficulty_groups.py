"""Explicit base-table environment links of the pinned client/data profile."""

from terralocal.server.gamedata.battle_rules import available

# M33912 links EASY through StageDiffGroupTable.easyId and NORMAL through
# normalId. Its dictionary/mask branches use 1, 2, and 4 respectively.
BITS = {"EASY": 1, "NORMAL": 2, "TOUGH": 4}
ORDER = ("easyId", "normalId", "toughId")
GROUPS = ("EASY", "NORMAL", "TOUGH")


def resolve(data, definition):
    """Return verified sibling definitions, never aliases inferred from IDs."""
    if not available(data) or definition.get("diffGroup") not in BITS:
        return None
    stage_id = definition.get("stageId")
    table = data.table("stage_table").get("diffGroupTable")
    if type(table) is not dict:
        return None
    matches = [(key, group) for key, group in table.items()
               if type(group) is dict and stage_id in group.values()]
    if len(matches) != 1:
        return None
    normal_id, group = matches[0]
    if set(group) != set(ORDER) or group["normalId"] != normal_id:
        return None
    ids = [ident for ident in group.values() if ident is not None]
    if any(type(ident) is not str or not ident for ident in ids) or len(ids) != len(set(ids)):
        return None
    siblings = []
    for key, diff in zip(ORDER, GROUPS, strict=True):
        ident = group[key]
        if ident is None:
            continue
        selected = data.stage_catalog.stages.get(ident)
        if selected is None:
            return None
        row = selected.data
        if (row.get("stageId") != ident or row.get("diffGroup") != diff
                or row.get("difficulty") != "NORMAL" or row.get("stageType") not in {"MAIN", "SUB"}
                or row.get("stageType") != definition.get("stageType")
                or row.get("isStoryOnly") or row.get("isPredefined") or row.get("isHardPredefined")
                or row.get("isStagePatch") or not row.get("levelId")):
            return None
        siblings.append(selected)
    if not any(row.data == definition for row in siblings):
        return None
    return normal_id, tuple(siblings)


def participating(group, selected_id, states):
    """M33912: only an unfinished selected stage can add unfinished lower ones."""
    _, siblings = group
    selected = next(row for row in siblings if row.data["stageId"] == selected_id)
    rank = GROUPS.index(selected.data["diffGroup"])
    if states[selected_id] >= 3:
        return ()
    # M33912 inserts the selected environment, then NORMAL (for TOUGH), then
    # EASY. Keep the same descending order for the lower result groups.
    return tuple(row for row in reversed(siblings)
                 if GROUPS.index(row.data["diffGroup"]) < rank and states[row.data["stageId"]] < 3)


def request_mask(group, selected_id, states):
    lower = participating(group, selected_id, states)
    if not lower:
        return 0
    selected = next(row for row in group[1] if row.data["stageId"] == selected_id)
    result = BITS[selected.data["diffGroup"]]
    for row in lower:
        result |= BITS[row.data["diffGroup"]]
    return result
