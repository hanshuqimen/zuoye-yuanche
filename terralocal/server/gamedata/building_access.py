"""Version-bound clearing access over the clear layout's global rectangles.

Horizontal room edges connect; vertical travel requires adjoining elevator
segments. Private-area clearing remains gated until its separate opening rules
are matched. This catalog never creates an account or clears a slot.
"""
from collections import deque

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint


class ClearingAccessCatalog:
    def __init__(self, source):
        self.source = source
        slots = {ident: source.slot(ident) for ident in source.slot_ids}
        self.neighbors = {ident: set() for ident in slots}
        for index, (ident, slot) in enumerate(slots.items()):
            x, y = slot["offset"]["col"], slot["offset"]["row"]
            right, top = x + slot["size"]["col"], y + slot["size"]["row"]
            for other, candidate in list(slots.items())[index + 1:]:
                a, b = candidate["offset"]["col"], candidate["offset"]["row"]
                end, high = a + candidate["size"]["col"], b + candidate["size"]["row"]
                horizontal = (right == a or end == x) and max(y, b) < min(top, high)
                vertical = (top == b or high == y) and max(x, a) < min(right, end)
                if max(x, a) < min(right, end) and max(y, b) < min(top, high):
                    raise ValueError("基建清理布局存在重叠舱位")
                if horizontal or vertical and slot["category"] == candidate["category"] == "ELEVATOR":
                    self.neighbors[ident].add(other)
                    self.neighbors[other].add(ident)
        self.hash = fingerprint({"schema": "building-clearing-access-v1", "catalog_hash": source.hash,
            "horizontal": "positive-side-overlap", "vertical": "elevator-only",
            "private_clearing": "unverified", "neighbors": {k: sorted(v) for k, v in self.neighbors.items()}})

    def automatic_kind(self, slot_id):
        slot = self.source.slot(slot_id)
        if slot["cleanCostId"] in {"CUSTOM_P", "CORRIDOR_P", "ELEVATOR_P"}:
            raise DomainError("BUILDING_PRIVATE_CLEARING_UNVERIFIED", "活动室区域独立清理前置尚未核实", 501)
        kind = slot["category"]
        if kind in {"CORRIDOR", "ELEVATOR"}:
            if self.source.compatible_rooms(slot_id) != (kind,):
                raise DomainError("BUILDING_CLEARING_DEFINITION", "交通舱位没有唯一匹配房间", 503)
            return kind
        return None

    def authorize(self, slot_id, cleared, control_level):
        self.automatic_kind(slot_id)
        cleaned = self.source._cleaned(cleared)
        if slot_id in cleaned:
            raise DomainError("BUILDING_SLOT_ALREADY_CLEAN", "舱位已经清理", 409)

        def unlocked(ident):
            floor = self.source.storey(ident)
            return floor is None or control_level >= floor["unlockControlLevel"]

        if not unlocked(slot_id):
            raise DomainError("BUILDING_FLOOR_LOCKED", "控制中枢未达到此楼层的清理条件", 409)
        root = self.source.control_slot_id
        if root not in cleaned:
            raise DomainError("BUILDING_CLEARING_ROOT_REQUIRED", "清理路径缺少已建立的控制中枢", 409)
        reached, queue = {root}, deque([root])
        while queue:
            current = queue.popleft()
            for adjacent in self.neighbors[current] - reached:
                if adjacent in cleaned and unlocked(adjacent):
                    reached.add(adjacent)
                    queue.append(adjacent)
        if not self.neighbors[slot_id] & reached:
            raise DomainError("BUILDING_SLOT_DISCONNECTED", "舱位尚未通过已清理区域连通控制中枢", 409)


def catalog(data):
    source = getattr(data, "construction_catalog", None) if data is not None else None
    return ClearingAccessCatalog(source) if source is not None else None
