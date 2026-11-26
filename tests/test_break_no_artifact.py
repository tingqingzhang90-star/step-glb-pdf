# -*- coding: utf-8 -*-
"""断裂不应产生重影/异常线段:切窗右侧的边只平移一次。"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import break_view as bv
from drawing.dim import sheet_layout as sl


def test_right_side_line_shifted_once():
    # 切窗 (100, 300), shift=180;右端一条长边 x=310..810
    seg = {"type": "line", "x1": 310, "y1": 10, "x2": 810, "y2": 10}
    pieces = bv.split_seg(seg, 100, 300, 180)
    assert len(pieces) == 1
    assert pieces[0]["x1"] == 130 and pieces[0]["x2"] == 630


def test_reversed_long_line_splits_at_geometry_endpoints():
    # L700 真实案例:缸体顶边倒序 x1=301(右端),x2=154(左端),跨切窗 [175,196]
    # 修复前右段误用 x2=154 当终点,生成跨越断口的异常长线
    seg = {"type": "line", "x1": 301.25, "y1": 130.57, "x2": 154.38, "y2": 130.57}
    pieces = bv.split_seg(seg, 175, 196, 21)
    assert len(pieces) == 2
    # 左段:左端 154.38 → 切口起点 175
    assert abs(pieces[0]["x2"] - 175) < 1e-6
    assert abs(pieces[0]["x1"] - 154.38) < 1e-6
    # 右段:切口终点 196-21=175 → 右端 301.25-21=280.25,都在波浪线右侧
    assert abs(pieces[1]["x1"] - 175) < 1e-6
    assert abs(pieces[1]["x2"] - 280.25) < 1e-6
    assert pieces[1]["x2"] > pieces[1]["x1"]


def test_polyline_crossing_window_keeps_only_outside_points():
    # 闭合矩形轮廓跨切窗:切口内点被丢弃,右侧点整体左移
    seg = {"type": "polyline",
           "points": [[50, 0], [200, 0], [400, 0], [500, 0], [500, 50], [50, 50]]}
    pieces = bv.split_seg(seg, 100, 300, 180)
    xs = [x for p in pieces for x, _y in p["points"]]
    assert 200 not in xs, "切窗内的点 200 应被裁掉"
    assert max(xs) == 320, "右侧点 500 应左移 180 到 320"
    assert min(xs) == 50, "左侧点不动"


def test_measure_proxy_keeps_left_and_shifts_right_once():
    # 倒序长边横跨切窗:几何左端不动、右端左移一次,代理边保持跨越断口的
    # 虚拟连续,标注尺寸线才不会在断口处断开。
    seg = {"type": "line", "x1": 294, "y1": 130, "x2": 103, "y2": 130}
    proxy = bv.make_measure_proxy(seg, 144, 200, 56)
    assert proxy["x1"] == 103 and proxy["x2"] == 294 - 56
    assert proxy["x2"] > proxy["x1"]


def test_measure_proxy_crossing_window_ends_at_cut():
    seg = {"type": "line", "x1": -50, "y1": 130, "x2": 400, "y2": 130}
    proxy = bv.make_measure_proxy(seg, 100, 300, 180)
    assert proxy["x1"] == -50 and proxy["x2"] == 220


def test_circle_right_of_window_shifted_once():
    seg = {"type": "circle", "cx": 400, "cy": 100, "r": 40}
    pieces = bv.split_seg(seg, 100, 300, 180)
    assert len(pieces) == 1
    assert pieces[0]["cx"] == 220 and pieces[0]["r"] == 40


def test_bridge_line_connects_split_outline_across_gap():
    # 轮廓线横跨切窗:左段止于 cs,右段始于 ce-shift,延续线必须精确
    # 接上这两端,否则断口处上下轮廓线看起来是断开的。
    seg = {"type": "line", "x1": 0, "y1": 50, "x2": 400, "y2": 50}
    bridge = bv.make_bridge_seg(seg, 100, 300, 180)
    assert bridge["x1"] == 100 and bridge["x2"] == 300 - 180
    assert bridge["y1"] == 50 and bridge["y2"] == 50
    assert not bridge.get("measure"), "延续线必须可见,不能被渲染端过滤"


def test_bridge_line_follows_slope_and_reversed_edge():
    seg = {"type": "line", "x1": 400, "y1": 100, "x2": 0, "y2": 0}
    bridge = bv.make_bridge_seg(seg, 100, 300, 180)
    assert abs(bridge["x1"] - 100) < 1e-9
    assert abs(bridge["x2"] - 120) < 1e-9
    assert abs(bridge["y1"] - 25) < 1e-9
    assert abs(bridge["y2"] - 75) < 1e-9


def test_rebuild_outline_has_no_gap_in_gap_range():
    # 真实断口:左右段 + 延续线覆盖整条轮廓,间隙内没有可见线空洞。
    placement = {
        "segs": [{"type": "line", "x1": 10, "y1": 20, "x2": 390, "y2": 20}],
        "hidden": [],
    }
    bv.rebuild_view_edges(placement, 100, 300, 180, 0, 40)
    visible = [s for s in placement["segs"] if not s.get("measure")]
    solid = [s for s in visible
             if not (s.get("meta") or {}).get("break_line")]
    intervals = sorted((s["x1"], s["x2"]) for s in solid if s["type"] == "line")
    # 10..100(左段)、120..210(右段)、100..120(延续线)首尾相接
    assert intervals[0][0] == 10 and intervals[-1][1] == 210
    for a, b in zip(intervals, intervals[1:]):
        assert abs(a[1] - b[0]) < 1e-6, intervals


def test_inside_short_segments_squeezed_not_deleted():
    # 真实 HLR:长轮廓由大量短段组成,没有单条边横跨切窗。切窗内的
    # 短段必须压缩到断口间隙,不能删除,否则轮廓线在断口处断开。
    seg = {"type": "line", "x1": 120, "y1": 50, "x2": 180, "y2": 50}
    squeezed = bv.compress_inside_seg(seg, 100, 300, 180)
    assert squeezed is not None
    # 60px 短段压到 20px 间隙:120→106.67, 180→126.67
    assert abs(squeezed["x1"] - (100 + 20 * 20 / 200)) < 1e-6
    assert abs(squeezed["x2"] - (100 + 80 * 20 / 200)) < 1e-6
    assert squeezed["y1"] == 50 and squeezed["y2"] == 50


def test_outside_segments_not_squeezed():
    seg = {"type": "line", "x1": 50, "y1": 50, "x2": 90, "y2": 50}
    assert bv.compress_inside_seg(seg, 100, 300, 180) is None
    seg2 = {"type": "line", "x1": 310, "y1": 50, "x2": 350, "y2": 50}
    assert bv.compress_inside_seg(seg2, 100, 300, 180) is None


def test_rebuild_squeezes_inside_segments():
    # 三条短段串成轮廓:左(50..90)、中(120..180 在切窗内)、右(320..380)。
    placement = {
        "segs": [
            {"type": "line", "x1": 50, "y1": 20, "x2": 90, "y2": 20},
            {"type": "line", "x1": 120, "y1": 20, "x2": 180, "y2": 20},
            {"type": "line", "x1": 320, "y1": 20, "x2": 380, "y2": 20},
        ],
        "hidden": [],
    }
    bv.rebuild_view_edges(placement, 100, 300, 180, 0, 40)
    solid = [s for s in placement["segs"]
             if not s.get("measure")
             and not (s.get("meta") or {}).get("break_line")]
    # 中段被压缩而非删除:断口间隙 100..120 内仍有可见线
    in_gap = [s for s in solid if s["type"] == "line"
              and s["x1"] >= 100 - 1e-6 and s["x2"] <= 120 + 1e-6]
    assert len(in_gap) == 1, solid
    assert abs(in_gap[0]["x1"] - 102) < 1e-6
    assert abs(in_gap[0]["x2"] - 108) < 1e-6
