"""Trust curves must keep native frame selection and declared units intact."""

import hashlib
import json
from dataclasses import FrozenInstanceError

import pytest
from conftest import miniature

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.favor import FavorCurve, FavorFrame
from terralocal.server.gamedata.repository import GameData, import_data, validate_tables


def curve_table():
    return {"maxFavor": 100, "favorFrames": [
        {"level": point, "data": {"favorPoint": point, "percent": percent, "battlePhase": phase}}
        for point, percent, phase in ((0, 0, 0), (10, 25, 5), (30, 50, 25), (100, 200, 100))]}


def test_import_rejects_a_nonmonotonic_trust_curve():
    tables = miniature()
    tables["favor_table"] = {"maxFavor": 30, "favorFrames": [
        {"level": point, "data": {"favorPoint": point, "percent": percent, "battlePhase": 0}}
        for point, percent in ((0, 0), (20, 100), (10, 50), (30, 200))]}
    with pytest.raises(ValueError, match="信赖"):
        validate_tables(tables)


@pytest.mark.parametrize("points,expected", [
    (-(2**31), 0), (-1, 0), (0, 0), (9, 0), (10, 25), (11, 25), (29, 25),
    (30, 50), (99, 50), (100, 200), (101, 200), (2**31 - 1, 200),
])
def test_native_frame_selection_clamps_and_does_not_interpolate(points, expected):
    assert FavorCurve(curve_table()).percent_at(points) == expected


def test_module_comparison_converts_both_point_values_not_just_the_current_value():
    curve = FavorCurve(curve_table())
    assert curve.meets_requirement(15, 19)  # Both points select 25%, although 15 < 19.
    assert curve.meets_requirement(10, 11)
    assert not curve.meets_requirement(9, 10)
    assert not curve.meets_requirement(29, 30)
    assert curve.meets_requirement(0, 0)
    assert curve.frame_at(11) == FavorFrame(10, 25, 5)


@pytest.mark.parametrize("points", [True, 1.25, "10", None, -(2**31) - 1, 2**31])
def test_non_integer_or_out_of_native_range_points_are_rejected(points):
    curve = FavorCurve(curve_table())
    with pytest.raises(ValueError, match="信赖"):
        curve.percent_at(points)
    with pytest.raises(ValueError, match="信赖"):
        curve.meets_requirement(0, points)


@pytest.mark.parametrize("case", [
    "missing_frames", "empty_frames", "too_many_frames", "non_array_frames", "null_row", "missing_data",
    "boolean_maximum", "float_level", "negative_level", "boolean_percent", "missing_percent", "bad_phase",
    "mismatched_points", "duplicate_points", "decreasing_percent", "decreasing_phase", "nonzero_first_frame",
    "wrong_maximum", "too_large_maximum",
])
def test_invalid_declared_curves_are_rejected(case):
    value = curve_table()
    rows = value["favorFrames"]
    if case == "missing_frames":
        del value["favorFrames"]
    elif case == "empty_frames":
        value["favorFrames"] = []
    elif case == "too_many_frames":
        value["favorFrames"] = [{}] * 10001
    elif case == "non_array_frames":
        value["favorFrames"] = {}
    elif case == "null_row":
        rows[1] = None
    elif case == "missing_data":
        del rows[1]["data"]
    elif case == "boolean_maximum":
        value["maxFavor"] = True
    elif case == "float_level":
        rows[1]["level"] = 10.0
    elif case == "negative_level":
        rows[1]["level"] = -1
    elif case == "boolean_percent":
        rows[1]["data"]["percent"] = True
    elif case == "missing_percent":
        del rows[1]["data"]["percent"]
    elif case == "bad_phase":
        rows[1]["data"]["battlePhase"] = -1
    elif case == "mismatched_points":
        rows[1]["data"]["favorPoint"] = 11
    elif case == "duplicate_points":
        rows[1] = rows[0]
    elif case == "decreasing_percent":
        rows[2]["data"]["percent"] = 24
    elif case == "decreasing_phase":
        rows[2]["data"]["battlePhase"] = 4
    elif case == "nonzero_first_frame":
        rows[0]["data"]["percent"] = 1
    elif case == "wrong_maximum":
        value["maxFavor"] = 99
    else:
        value["maxFavor"] = 2**31
    with pytest.raises(ValueError, match="信赖"):
        FavorCurve(value)


def test_curve_is_an_immutable_snapshot_and_single_zero_frame_is_valid():
    value = curve_table()
    curve = FavorCurve(value)
    value["favorFrames"][1]["data"]["percent"] = 99
    assert curve.percent_at(10) == 25
    with pytest.raises(FrozenInstanceError):
        curve.maximum = 200
    with pytest.raises(FrozenInstanceError):
        curve.frames[1].percent = 99
    zero = FavorCurve({"maxFavor": 0, "favorFrames": [curve_table()["favorFrames"][0]]})
    assert zero.frame_at(-1) == zero.frame_at(1000) == FavorFrame(0, 0, 0)


def write_tables(folder, tables):
    folder.mkdir(exist_ok=True)
    for name, value in tables.items():
        (folder / (name + ".json")).write_text(json.dumps(value), "utf8")


def test_failed_curve_import_preserves_existing_version_and_cold_read(tmp_path):
    source, cache = tmp_path / "source", tmp_path / "cache"
    tables = miniature()
    tables["favor_table"] = curve_table()
    write_tables(source, tables)
    manifest = import_data(source, cache)
    frozen = cache / manifest["hash"]
    before = {str(p.relative_to(cache)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in cache.rglob("*") if p.is_file()}
    data = GameData(frozen, expected_hash=manifest["hash"])
    data.verify()
    assert data.favor_curve.meets_requirement(15, 19)
    tables["favor_table"]["favorFrames"][1]["data"]["favorPoint"] = 11
    write_tables(source, tables)
    with pytest.raises(ValueError, match="信赖"):
        import_data(source, cache)
    after = {str(p.relative_to(cache)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in cache.rglob("*") if p.is_file()}
    assert before == after
    cold = GameData(frozen, expected_hash=manifest["hash"])
    cold.verify()
    assert cold.favor_curve.frame_at(29) == FavorFrame(10, 25, 5)


def test_missing_optional_favor_table_stays_explicitly_unavailable(tmp_path):
    tables = miniature()
    del tables["favor_table"]
    source, cache = tmp_path / "source", tmp_path / "cache"
    write_tables(source, tables)
    manifest = import_data(source, cache)
    data = GameData(cache / manifest["hash"])
    with pytest.raises(DomainError, match="favor_table"):
        _ = data.favor_curve
