"""Selected ordinary charList damage facts, with lossless decimal receipts.

M66441 emits seven items. Item 4 contains output total plus five EP kinds;
item 6 contains six DamageType totals. They are different index namespaces.
Signs are retained here; source qualification and progress rounding belong to
the mission service. Bounds and accepted collection forms are local policies.
"""

import math
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

CODEC = "cn-android-2.7.71-owned-charlist-damage-v1"
MAX_OPERATORS = 12
MAX_AMOUNT = 10**12
MAX_TOTAL = 10**14
MAX_DECIMAL_TEXT = 96
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")


def _text(value):
    if not value.is_finite() or value.copy_abs() > MAX_AMOUNT:
        raise ValueError("Invalid selected damage amount")
    if value.is_zero():
        return "0"
    # Bound formatting before expanding a hostile exponent.
    if value.as_tuple().exponent < -MAX_DECIMAL_TEXT:
        raise ValueError("Excessive damage precision")
    result = format(value, "f")
    if "." in result:
        result = result.rstrip("0").rstrip(".")
    if len(result) > MAX_DECIMAL_TEXT:
        raise ValueError("Excessive damage precision")
    return result


def number(value):
    if type(value) not in (int, float) or type(value) is float and not math.isfinite(value):
        raise ValueError("Damage must be a finite JSON number")
    return _text(Decimal(str(value)))


def _array(value):
    if value is None:
        return
    if type(value) is not tuple or len(value) != 6:
        raise ValueError("Invalid selected damage vector")
    for item in value:
        if (type(item) is not str or len(item) > MAX_DECIMAL_TEXT
                or _NUMBER.fullmatch(item) is None or _text(Decimal(item)) != item):
            raise ValueError("Noncanonical damage amount")


@dataclass(frozen=True)
class DamageRow:
    operator_id: int
    totals: tuple[str, ...] | None
    damage_types: tuple[str, ...] | None

    def __post_init__(self):
        if type(self.operator_id) is not int or not 1 <= self.operator_id <= 2**31 - 1:
            raise ValueError("Invalid owned damage instance")
        _array(self.totals)
        _array(self.damage_types)
        # M66398 adds ABS(finalDelta) to a zero-initialized DamageType list.
        # The output/EP vector above instead retains the signed delta.
        if self.damage_types is not None and any(Decimal(v) < 0 for v in self.damage_types):
            raise ValueError("Negative absolute damage-type total")

    def canonical(self):
        return {"operator_id": self.operator_id,
                "totals": None if self.totals is None else list(self.totals),
                "damage_types": None if self.damage_types is None else list(self.damage_types)}


@dataclass(frozen=True)
class BattleDamage:
    operators: tuple[int, ...]
    values: tuple[DamageRow, ...] | None

    def __post_init__(self):
        if (type(self.operators) is not tuple or not 1 <= len(self.operators) <= MAX_OPERATORS
                or any(type(v) is not int or not 1 <= v <= 2**31 - 1 for v in self.operators)
                or tuple(sorted(set(self.operators))) != self.operators):
            raise ValueError("Invalid damage selection")
        if self.values is None:
            return
        if (type(self.values) is not tuple or len(self.values) > len(self.operators)
                or any(type(row) is not DamageRow or row.operator_id not in self.operators for row in self.values)):
            raise ValueError("Invalid selected damage rows")
        ids = tuple(row.operator_id for row in self.values)
        if ids != tuple(sorted(set(ids))):
            raise ValueError("Duplicate or noncanonical damage rows")
        magnitude = sum((abs(Fraction(Decimal(value)))
                         for row in self.values for vector in (row.totals, row.damage_types)
                         for value in vector or ()), Fraction(0))
        if magnitude > MAX_TOTAL:
            raise ValueError("Excessive selected damage total")

    def canonical(self):
        return {"codec": CODEC, "operators": list(self.operators),
                "values": None if self.values is None else [row.canonical() for row in self.values]}


def restore_damage(value):
    try:
        if (type(value) is not dict or set(value) != {"codec", "operators", "values"}
                or value["codec"] != CODEC or type(value["operators"]) is not list):
            raise ValueError("Invalid damage receipt")
        source = value["values"]
        if source is not None and (type(source) is not list or len(source) > MAX_OPERATORS):
            raise ValueError("Invalid saved damage rows")
        rows = None
        if source is not None:
            rows = []
            for row in source:
                if type(row) is not dict or set(row) != {"operator_id", "totals", "damage_types"}:
                    raise ValueError("Invalid saved damage row")
                for key in ("totals", "damage_types"):
                    if row[key] is not None and type(row[key]) is not list:
                        raise ValueError("Invalid saved damage vector")
                rows.append(DamageRow(row["operator_id"],
                    None if row["totals"] is None else tuple(row["totals"]),
                    None if row["damage_types"] is None else tuple(row["damage_types"])))
        result = BattleDamage(tuple(value["operators"]), None if rows is None else tuple(rows))
        if result.canonical() != value:
            raise ValueError("Noncanonical damage receipt")
        return result
    except (InvalidOperation, OverflowError, TypeError, KeyError):
        raise ValueError("Invalid damage receipt") from None
