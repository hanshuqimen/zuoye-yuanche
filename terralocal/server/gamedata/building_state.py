"""Matched room-state inputs, separate from active production and worker buffs."""
import copy

from terralocal.server.domain.errors import DomainError

TRANSPORT = {"CORRIDOR", "ELEVATOR"}
ROOMS = TRANSPORT | {"CONTROL", "POWER", "MANUFACTURE", "TRADING", "WORKSHOP", "HIRE",
                     "MEETING", "DORMITORY", "PRIVATE", "TRAINING"}


def _int(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("基建房间同步参数应为范围内的整数")
    return value


class RoomStateCatalog:
    def __init__(self, table):
        try:
            self.rooms = copy.deepcopy(table["rooms"])
            if not self.rooms or not self.rooms.keys() <= ROOMS:
                raise ValueError("存在未匹配的基建房间同步类型")
            factor = _int(table["manpowerDisplayFactor"], 1)
            if factor % 3600:
                raise ValueError("基建心情显示单位无法精确换算为秒")
            self.base_ap_cost = -(factor // 3600)
            self.capacities, self.order_limits, self.hire_speeds = {}, {}, {}
            for kind, room in self.rooms.items():
                for phase in room["phases"]:
                    _int(phase["maxStationedNum"], 0, 128)
                if kind in {"MANUFACTURE", "TRADING", "HIRE"}:
                    key = {"MANUFACTURE": "manufactData", "TRADING": "tradingData", "HIRE": "hireData"}[kind]
                    phases = table[key]["phases"]
                    if type(phases) is not list or len(phases) != len(room["phases"]):
                        raise ValueError("房间业务阶段与建造等级数不一致")
                    if kind == "MANUFACTURE":
                        self.capacities = {n: _int(p["outputCapacity"], 1) for n, p in enumerate(phases, 1)}
                    elif kind == "TRADING":
                        self.order_limits = {n: _int(p["orderLimit"], 1) for n, p in enumerate(phases, 1)}
                    else:
                        self.hire_speeds = {n: _int(p["resSpeed"], 1) for n, p in enumerate(phases, 1)}
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("基建房间同步缺少匹配的阶段、容量或单位定义") from error

    def phase(self, kind, level):
        if kind not in self.rooms or type(level) is not int or not 1 <= level <= len(self.rooms[kind]["phases"]):
            raise DomainError("BUILDING_PROJECTION_DEFINITION", "房间同步类型或等级不在匹配数据中", 503)
        return copy.deepcopy(self.rooms[kind]["phases"][level - 1])


def catalog(data):
    if data is None or getattr(data, "construction_catalog", None) is None:
        return None
    return RoomStateCatalog(data.table("building_data"))
