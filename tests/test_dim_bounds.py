# -*- coding: utf-8 -*-
"""线性标注尺寸线越出图纸的边界约束测试

标注 offset 是图纸长度,用户可在图框外拖动,保存后打开源文件就看到尺寸线
飞在纸外。约束必须在 offset 来源处生效,缩放视图救不回来。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import dim_bounds, sheet_layout


def _line(x1, y1, x2, y2):
    return {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2}


def _placement(edges):
    return {"x": 0, "y": 0, "scale": 1.0, "segs": edges, "hidden": []}


def _parallel_ann(offset):
    return {"id": "d1", "type": "linear", "mode": "parallel", "offset": offset,
            "refs": [{"viewId": "view_1", "idx": 0, "type": "edges"},
                     {"viewId": "view_1", "idx": 1, "type": "edges"}]}


def test_clamp_pulls_parallel_dim_line_back_into_frame():
    placements = {"view_1": _placement([_line(10, 100, 10, 0),
                                        _line(50, 100, 50, 0)])}
    ann = _parallel_ann(-200.0)
    assert dim_bounds.clamp_dim_offset(ann, placements, (0, 0, 200, 200))
    for x, y in dim_bounds.dim_line_points(ann, placements):
        assert 0 <= x <= 200 and 0 <= y <= 200


def test_clamp_keeps_inside_offset_unchanged():
    placements = {"view_1": _placement([_line(10, 100, 10, 0),
                                        _line(50, 100, 50, 0)])}
    ann = _parallel_ann(-20.0)
    assert not dim_bounds.clamp_dim_offset(ann, placements, (0, 0, 200, 200))
    assert ann["offset"] == -20.0


def test_annotation_rect_covers_dim_line():
    """越框判定必须把尺寸线算进去,不能只看引用边端点。"""
    placements = {"view_1": _placement([_line(10, 100, 10, 0),
                                        _line(50, 100, 50, 0)])}
    ann = _parallel_ann(-20.0)
    rect = sheet_layout.annotation_rect(ann, placements)
    assert rect is not None
    assert rect[1] <= 70 - sheet_layout.ANNO_PAD_MM
