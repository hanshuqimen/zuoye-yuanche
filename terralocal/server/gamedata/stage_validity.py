"""Frozen M30771 time predicate, shared by explicit stage selection.

Negative starts bypass both bounds. Negative ends have no upper bound only
after a nonnegative start has been reached. These are client semantics, not
permission to unlock a player's content.
"""

from dataclasses import dataclass


def timestamp(value):
    if type(value) is not int or not -(2**63) <= value < 2**63:
        raise ValueError("关卡时间必须为有符号64位整数")
    return value


@dataclass(frozen=True)
class StageValidity:
    start: int
    end: int

    def __post_init__(self):
        timestamp(self.start)
        timestamp(self.end)

    @classmethod
    def parse(cls, value):
        if value is None:
            return None
        if type(value) is not dict or set(value) != {"startTs", "endTs"}:
            raise ValueError("关卡有效期字段未适配")
        return cls(value["startTs"], value["endTs"])


def valid_at(window: StageValidity | None, at: int) -> bool:
    timestamp(at)
    if at <= 0 or window is None:
        return True
    if window.start < 0:
        return True
    return at >= window.start and (window.end < 0 or at < window.end)
