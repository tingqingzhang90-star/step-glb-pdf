# -*- coding: utf-8 -*-
"""回归:气缸拉长后,断裂把长视图缩回基准模板宽度并恢复对齐位置。

真实案例 250-E-H2K3-L700-D5.5_AB182(基准 L100):
  view_2 left 基准 contentBBox.width=280,scale=0.7 → 图纸宽 196
  目标型号边线宽 515.7(局部),x=137.362 → 右边界 454 超出图框 400
  断裂回 196mm 后 view_rect 应落在 (176,372),与基准模板一致。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import overlong_fit as of
from drawing.dim import sheet_layout as sl


def _placement(x, view_scale, local_width):
    return {
        "x": x, "y": -24, "scale": view_scale, "source_view": "left",
        "segs": [{"type": "line", "x1": -62.66, "y1": 117.54,
                  "x2": -62.66 + local_width, "y2": 117.54}],
        "hidden": [], "k": 0.2143, "bbox": {"scale": 0.2143},
    }


def _base_doc(base_width):
    return {
        "sheet": {"width": 420, "height": 297, "size": "A3"},
        "model_id": "L100",
        "views": [{"id": "view_2", "source_view": "left", "x": 134, "y": -24,
                   "scale": 0.7, "contentBBox": {"x": 60, "y": 127.09,
                                                 "width": base_width, "height": 45.82}}],
        "annotations": [],
        "tables": [],
    }


def test_break_restores_base_width_and_position():
    p = _placement(x=137.362, view_scale=0.7, local_width=515.714)
    placements = {"view_2": p}
    doc = _base_doc(base_width=280)
    before = sl.view_rect(p)
    assert before[2] > 400, "断裂前应超出图框右边界"

    report = of.adapt(placements, [], [], doc)

    assert report["is_break"] is True
    r = sl.view_rect(p)
    # 断裂后应回到基准模板的图纸宽度 280*0.7=196
    assert abs((r[2] - r[0]) - 196) < 1.0, r
    # 且两端落在图框内(基准位置 176~372)
    assert r[0] >= 20 and r[2] <= 400, r


def test_two_long_views_break_to_same_base_width():
    p2 = _placement(x=137.362, view_scale=0.7, local_width=515.714)
    p3 = _placement(x=133.362, view_scale=0.7, local_width=515.714)
    p3["y"] = 71
    p3["source_view"] = "left_top"
    placements = {"view_2": p2, "view_3": p3}
    doc = _base_doc(base_width=280)
    doc["views"].append({"id": "view_3", "source_view": "left_top",
                         "x": 130, "y": 71, "scale": 0.7,
                         "contentBBox": {"x": 60, "y": 123.53,
                                         "width": 280, "height": 52.94}})
    of.adapt(placements, [], [], doc)
    r2, r3 = sl.view_rect(p2), sl.view_rect(p3)
    # 两个横向视图断后等宽
    assert abs((r2[2] - r2[0]) - (r3[2] - r3[0])) < 1.0
    # 且都在图框内
    for r in (r2, r3):
        assert r[0] >= 20 and r[2] <= 400, r
