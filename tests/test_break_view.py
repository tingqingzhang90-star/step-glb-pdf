# -*- coding: utf-8 -*-
"""break_view 单测:长视图选择、截断、代理边数值保真、波浪线。

运行: conda run -n pdf1 python -m pytest tests/test_break_view.py -q
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import break_view as bv


def _long_line():
    return {"type": "line", "x1": 0, "y1": 50, "x2": 400, "y2": 50,
            "meta": {"mm_coords": [0, 50, 1000, 50]}}


def test_pick_long_views_only_horizontal():
    placements = {
        "a": {"source_view": "front", "segs": [
            {"type": "line", "x1": 0, "y1": 0, "x2": 100, "y2": 100}]},
        "b": {"source_view": "left", "segs": [_long_line()]},
        "c": {"source_view": "right", "segs": [_long_line()]},
    }
    assert set(bv.pick_long_views(placements)) == {"b", "c"}


def test_cut_window_computes_shift_by_target_width():
    p = {"segs": [_long_line()], "hidden": [], "scale": 1.0}
    win = bv.cut_window(p, target_width=200)
    assert win is not None
    cs, ce, shift, ymin, ymax, width = win
    assert cs < ce
    assert shift == (ce - cs) - max(6.0, width * bv._BRIDGE_RATIO)
    assert abs((width - shift) - 200) < 1e-6


def test_cut_window_none_when_within_target():
    p = {"segs": [_long_line()], "hidden": [], "scale": 1.0}
    assert bv.cut_window(p, target_width=500) is None


def test_cut_window_none_for_short_view():
    p = {"segs": [{"type": "line", "x1": 0, "y1": 0, "x2": 50, "y2": 10}],
         "hidden": []}
    assert bv.cut_window(p, target_width=10) is None


def test_split_line_into_two_segments():
    seg = _long_line()
    pieces = bv.split_seg(seg, 100, 300, 180)
    assert len(pieces) == 2
    assert pieces[0]["x2"] == 100
    assert pieces[1]["x1"] == 120  # 300 - 180
    assert pieces[1]["x2"] == 220  # 400 - 180


def test_spans_cut_detects_total_length_edge():
    assert bv.spans_cut(_long_line(), 100, 300) is True
    short = {"type": "line", "x1": 0, "y1": 0, "x2": 400, "y2": 0}
    assert bv.spans_cut(short, 100, 300) is True
    inner = {"type": "line", "x1": 120, "y1": 0, "x2": 200, "y2": 0}
    assert bv.spans_cut(inner, 100, 300) is False


def test_measure_proxy_keeps_mm_coords():
    seg = _long_line()
    proxy = bv.make_measure_proxy(seg, 100, 300, 180)
    assert proxy["measure"] is True
    assert proxy["x1"] == 0
    assert proxy["x2"] == 220  # 400 - 180, 靠拢后
    assert proxy["meta"]["mm_coords"] == [0, 50, 1000, 50]


def test_rebuild_view_edges_has_break_lines_and_proxy():
    placement = {"segs": [_long_line()], "hidden": []}
    idx_map = bv.rebuild_view_edges(placement, 100, 300, 180, 0, 100)
    assert 0 in idx_map
    proxy = placement["segs"][idx_map[0]]
    assert proxy["measure"] is True
    info = placement["break_view"]
    for li in info["break_lines"]:
        bl = placement["segs"][li]
        assert bl["meta"]["break_line"] is True
        assert len(bl["points"]) == 13


def test_rebuild_view_edges_keeps_non_cut_edges():
    placement = {"segs": [
        _long_line(),
        {"type": "line", "x1": 10, "y1": 80, "x2": 40, "y2": 80},
    ], "hidden": []}
    idx_map = bv.rebuild_view_edges(placement, 100, 300, 180, 0, 100)
    assert 0 in idx_map and 1 in idx_map
    left_short = placement["segs"][idx_map[1]]
    assert left_short["x1"] == 10 and left_short["x2"] == 40


def test_rebuild_view_edges_maps_edge_inside_cut_window():
    inner = {"type": "line", "x1": 150, "y1": 20, "x2": 200, "y2": 20,
             "meta": {"mm_coords": [150, 20, 200, 20]}}
    placement = {"segs": [inner], "hidden": []}
    idx_map = bv.rebuild_view_edges(placement, 100, 300, 180, 0, 100)
    assert 0 in idx_map, "完全落在断裂窗口内的边也必须有映射,否则标注 refs 悬空"
    squeezed = placement["segs"][idx_map[0]]
    # 断口内短段压缩成可见边,保持轮廓连续;不再是不可见的 measure 代理
    assert not squeezed.get("measure")
    assert 100 <= squeezed["x1"] <= 120 and 100 <= squeezed["x2"] <= 120
