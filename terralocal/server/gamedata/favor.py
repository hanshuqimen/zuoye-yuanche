"""Trust points and display percentages are distinct, versioned table values.

The frozen client clamps outside the frame range. Between two frames its
FavorDataFrames.LerpData chooses the lower frame, without interpolation.
Module requirements compare the percentages looked up for both point values.
"""

from bisect import bisect_right
from dataclasses import dataclass, field


def _number(value, *, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**31 - 1:
        raise ValueError("信赖数值必须是范围内的整数")
    return value


@dataclass(frozen=True)
class FavorFrame:
    points: int
    percent: int
    battle_phase: int


@dataclass(frozen=True, init=False)
class FavorCurve:
    maximum: int
    frames: tuple[FavorFrame, ...]
    _points: tuple[int, ...] = field(repr=False)

    def __init__(self, table):
        if not isinstance(table, dict):
            raise ValueError("信赖表必须是对象")
        maximum = _number(table.get("maxFavor"))
        rows = table.get("favorFrames")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
            raise ValueError("信赖档位列表缺失或超出范围")
        frames = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("data"), dict):
                raise ValueError("信赖档位结构无效")
            points = _number(row.get("level"))
            data = row["data"]
            if _number(data.get("favorPoint")) != points:
                raise ValueError("信赖档位与声明点数不一致")
            frame = FavorFrame(points, _number(data.get("percent")), _number(data.get("battlePhase")))
            if frames and (frame.points <= frames[-1].points or frame.percent < frames[-1].percent or
                           frame.battle_phase < frames[-1].battle_phase):
                raise ValueError("信赖档位必须按点数递增，百分比和战斗阶段不能倒退")
            frames.append(frame)
        if frames[0] != FavorFrame(0, 0, 0) or frames[-1].points != maximum:
            raise ValueError("信赖档位的起点或最大点数与声明不一致")
        object.__setattr__(self, "maximum", maximum)
        object.__setattr__(self, "frames", tuple(frames))
        object.__setattr__(self, "_points", tuple(frame.points for frame in frames))

    def frame_at(self, points: int) -> FavorFrame:
        points = _number(points, minimum=-(2**31))
        return self.frames[max(0, bisect_right(self._points, points) - 1)]

    def percent_at(self, points: int) -> int:
        return self.frame_at(points).percent

    def meets_requirement(self, current_points: int, required_points: int) -> bool:
        return self.percent_at(current_points) >= self.percent_at(required_points)
