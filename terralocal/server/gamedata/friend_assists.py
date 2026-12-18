"""Frozen support-slot restrictions, without inventing missing table defaults."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Rules:
    rarity_limits: tuple[int, ...]
    display_limit: int
    refresh_minutes: tuple[int, ...]

    def period(self, now):
        # CN wall clock; the game's table contains daily hour/minute pairs.
        day, seconds = divmod(now + 8 * 3600, 86400)
        candidates = [(day + offset) * 86400 + minute * 60 - 8 * 3600
                      for offset in (-1, 0) for minute in self.refresh_minutes]
        return max(0, max(value for value in candidates if value <= now))


def rules(data):
    constants = data.constants
    keys = {"friendAssistRarityLimit", "maxSquadAssistDisplayNum", "charAssistRefreshTime"}
    if not keys & constants.keys():
        return None
    limits = constants.get("friendAssistRarityLimit")
    maximum = constants.get("maxSquadAssistDisplayNum")
    refresh = constants.get("charAssistRefreshTime")
    if (type(limits) is not list or not 1 <= len(limits) <= 12
            or any(type(value) is not int or not -1 <= value <= 5 for value in limits)
            or type(maximum) is not int or not 1 <= maximum <= 100
            or type(refresh) is not list or not 1 <= len(refresh) <= 24):
        raise ValueError("助战槽位、稀有度、列表或刷新规则不完整")
    minutes = []
    for row in refresh:
        if (type(row) is not dict or set(row) != {"Hour", "Minute"}
                or type(row["Hour"]) is not int or not 0 <= row["Hour"] < 24
                or type(row["Minute"]) is not int or not 0 <= row["Minute"] < 60):
            raise ValueError("助战自然刷新时间无效")
        minutes.append(row["Hour"] * 60 + row["Minute"])
    if len(set(minutes)) != len(minutes):
        raise ValueError("助战自然刷新时间重复")
    return Rules(tuple(limits), maximum, tuple(sorted(minutes)))
