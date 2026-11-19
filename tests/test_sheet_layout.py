# -*- coding: utf-8 -*-
"""sheet_layout 单测:触发判定、统一缩小、避让重排。

运行: conda run -n pdf1 python -m pytest tests/test_sheet_layout.py -q
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import sheet_layout as sl

A3 = {"width": 420, "height": 297, "size": "A3"}


def _placement(x, y, scale, segs=None):
    return {
        "x": x, "y": y, "scale": scale,
        "segs": segs if segs is not None else [
            {"type": "line", "x1": 0, "y1": 0, "x2": 400, "y2": 100}],
        "hidden": [],
    }


def test_seg_bbox_ignores_measure_proxy():
    segs = [
        {"type": "line", "x1": 0, "y1": 0, "x2": 400, "y2": 100},
        {"type": "line", "x1": -50, "y1": -50, "x2": -50, "y2": 50,
         "measure": True},
    ]
    assert sl.seg_bbox(segs) == (0, 0, 400, 100)


def test_view_rect_uses_scale_and_offset():
    p = _placement(20, 30, 0.5)
    assert sl.view_rect(p) == (20, 30, 220, 80)


def test_is_overlong_only_when_outside_frame():
    inside = {"v": _placement(20, 20, 0.9)}
    assert sl.is_overlong(inside, [], A3) is False
    outside = {"v": _placement(20, 20, 1.0)}
    assert sl.is_overlong(outside, [], A3) is True


def test_apply_scale_keeps_center_and_only_shrinks():
    p = _placement(20, 20, 1.0)
    before = sl.view_rect(p)
    cx = (before[0] + before[2]) / 2
    sl.apply_scale({"v": p}, 0.5)
    assert p["scale"] == 0.5
    after = sl.view_rect(p)
    assert abs((after[0] + after[2]) / 2 - cx) < 1e-6


def test_compute_fit_factor_never_exceeds_one():
    p = _placement(20, 20, 0.5)
    inside = {"v": p}
    factor, need_break = sl.compute_fit_factor(inside, [], A3)
    assert factor <= 1.0
    assert need_break is False


def test_compute_fit_factor_respects_min_scale():
    p = _placement(20, 20, 1.0)
    placements = {"v": p}
    factor, need_break = sl.compute_fit_factor(
        placements, [], A3, min_scale=sl.MIN_SCALE)
    assert factor >= sl.MIN_SCALE
    assert p["scale"] * factor >= sl.MIN_SCALE - 1e-9


def test_compute_fit_factor_needs_break_when_impossible():
    huge = _placement(20, 20, 1.0, segs=[
        {"type": "line", "x1": 0, "y1": 0, "x2": 5000, "y2": 100}])
    factor, need_break = sl.compute_fit_factor({"v": huge}, [], A3)
    assert need_break is True


def test_relocate_moves_view_outside_frame():
    p = _placement(-30, 20, 1.0, segs=[
        {"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 50}])
    placements = {"v": p}
    sl.relocate(placements, [], {}, A3)
    r = sl.view_rect(p)
    frame = sl.frame_rect(A3)
    assert r[0] >= frame[0] - 1e-6


def test_relocate_avoids_table():
    p = _placement(20, 20, 1.0, segs=[
        {"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 50}])
    table = {"x": 20, "y": 20, "col_widths": [100], "row_heights": [50]}
    placements = {"v": p}
    sl.relocate(placements, [], {"tables": [table]}, A3)
    r = sl.view_rect(p)
    tray = (20, 20, 120, 70)
    assert not sl._overlap(r, tray)
