"""Ordinary stage classification and the frozen client's protection calendar.

Legacy base/standard admission and the pinned shared SUB subset are separate.
Preparing a drop catalog does not authorize entry or implement other modes.
"""

from terralocal.server.gamedata.battle_rules import available as modern_rules

MAX_PROTECTION_RANGES = 64


def shared_sub_mode(data, stage):
    """The pinned shared SUB rows keep their own identities and paid costs."""
    return (modern_rules(data) and stage.get("stageType") == "SUB"
            and stage.get("difficulty") == "NORMAL" and stage.get("diffGroup") == "ALL"
            and stage.get("appearanceStyle") == "SUB" and not stage.get("isStoryOnly")
            and stage.get("isPredefined") is False)


def ordinary_mode(stage, diff_groups=None, stages=None):
    if stage.get("difficulty") != "NORMAL":
        return False
    kind, group = stage.get("stageType"), stage.get("diffGroup")
    if type(kind) is not str or type(group) is not str:
        return False
    if kind in {"MAIN", "SUB"} and group == "NONE":
        return True
    if kind != "MAIN" or group != "NORMAL" or type(diff_groups) is not dict:
        return False
    ident = stage.get("stageId")
    if type(ident) is not str or stage.get("mainStageId") != ident:
        return False
    related = diff_groups.get(ident)
    if (type(related) is not dict or set(related) != {"normalId", "easyId", "toughId"}
            or related["normalId"] != ident or type(stages) is not dict):
        return False
    selected = [value for value in related.values() if value is not None]
    if any(type(value) is not str or not value for value in selected) or len(set(selected)) != len(selected):
        return False
    for key, expected in (("normalId", "NORMAL"), ("easyId", "EASY"), ("toughId", "TOUGH")):
        # The actual chapter-nine groups have no toughId. A missing sibling
        # does not remove the explicitly declared standard stage.
        target = related[key]
        if target is None:
            continue
        entry = stages.get(target)
        if (type(entry) is not dict or entry.get("stageId") != target or entry.get("stageType") != "MAIN"
                or entry.get("difficulty") != "NORMAL" or entry.get("diffGroup") != expected):
            return False
    return True


def protection_ranges(stage, protection):
    """Return known nonnegative calendars, or None for an unverified shape."""
    if type(protection) is not dict:
        return None
    zone = stage.get("zoneId")
    if type(zone) is not str or zone not in protection:
        return ()
    row = protection[zone]
    if (type(row) is not dict or set(row) != {"zoneId", "timeRanges"} or row["zoneId"] != zone
            or type(row["timeRanges"]) is not list or len(row["timeRanges"]) > MAX_PROTECTION_RANGES):
        return None
    result = []
    for value in row["timeRanges"]:
        if type(value) is not dict or set(value) != {"startTs", "endTs"}:
            return None
        start, end = value["startTs"], value["endTs"]
        if type(start) is not int or type(end) is not int or not 0 <= start <= end < 2**63:
            return None
        result.append((start, end))
    return tuple(result)


def protection_active(ranges, at):
    # M34003 uses DateTimeUtil.timeStampNow and M30771. Interface slots were
    # independently resolved as GetStartTs/GetEndTs; the end is exclusive.
    # Its nonpositive-clock fallback is true for each configured time range.
    return bool(ranges) and (at <= 0 or any(start <= at < end for start, end in ranges))
