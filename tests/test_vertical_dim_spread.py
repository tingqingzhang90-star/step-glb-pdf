# -*- coding: utf-8 -*-
"""回归:断裂压缩后竖直标注按 x 错开,避免文字重叠。"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim.dim_bounds import dim_line_basis, spread_vertical_dims


def _v_ann(id_, offset, x1, x2, y):
    # parallel 模式:两条水平边,尺寸线竖直(direction 水平)
    return {
        "id": id_, "type": "linear", "mode": "parallel", "offset": offset,
        "refs": [
            {"viewId": "v", "idx": x1, "type": "edges"},
            {"viewId": "v", "idx": x2, "type": "edges"},
        ],
        "_y": y,
    }


def _placements():
    segs = []
    # 每对水平边:idx 0/1 → x=100;2/3 → x=105;4/5 → x=115
    for i, x in enumerate((100, 100, 105, 105, 115, 115)):
        segs.append({"type": "line", "x1": x - 10, "y1": 20 + i,
                     "x2": x + 10, "y2": 20 + i})
    return {"v": {"segs": segs, "hidden": [], "x": 0, "y": 0, "scale": 1.0}}


def _dim_x(ann, placements):
    basis = dim_line_basis(ann, placements)
    assert basis
    return basis[0][0] + basis[1][0] * float(ann.get("offset") or 0)


def test_spread_vertical_dims_creates_min_gap():
    placements = _placements()
    anns = [_v_ann("a", 0, 0, 1, 20), _v_ann("b", 0, 2, 3, 22),
            _v_ann("c", 0, 4, 5, 24)]
    frame = (0, 0, 400, 300)
    changed = spread_vertical_dims(anns, placements, frame, min_gap=11.0)
    assert len(changed) == 2, changed  # a 不动,b/c 被推开
    xs = sorted(_dim_x(a, placements) for a in anns)
    assert abs((xs[1] - xs[0]) - 11.0) < 1e-6, xs
    assert abs((xs[2] - xs[1]) - 11.0) < 1e-6, xs


def test_spread_ignores_horizontal_dims():
    placements = _placements()
    # mode single + 竖直边 → 水平尺寸线,不应被避让
    ann = {"id": "h", "type": "linear", "mode": "single", "offset": 0,
           "refs": [{"viewId": "v", "idx": 0, "type": "edges"}]}
    assert spread_vertical_dims([ann], placements, (0, 0, 400, 300)) == []


def test_spread_respects_frame_right_edge():
    placements = _placements()
    anns = [_v_ann("a", 0, 0, 1, 20), _v_ann("b", 0, 2, 3, 22)]
    frame = (0, 0, 108, 300)  # 右边框很窄,推到 111 会越框
    spread_vertical_dims(anns, placements, frame, min_gap=11.0)
    xs = sorted(_dim_x(a, placements) for a in anns)
    assert xs[1] <= frame[2] - 5.0 + 1e-6, xs
