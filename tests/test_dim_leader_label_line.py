# -*- coding: utf-8 -*-
"""引线直径标注:搁置线要覆盖数值+前后伴随文字整段。

"12-ø13.5" 里 "12-" 是前置伴随文字(anchor=end 贴数值左端),搁置线若只按
数值宽度算,这段文字会落在横线外。前后端同式:线左端 = 数值左端 - labelW,
线右端 = 数值左端 + labelW+valueW+afterW+4 - labelW。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import dim_render  # noqa: E402


def _seg():
    return {"type": "circle", "cx": 0.0, "cy": 0.0, "r": 20.0,
            "meta": {"radius": 6.75}}  # ø13.5


def _view():
    return {"x": 100.0, "y": 50.0, "scale": 1.0, "k": 1.0}


def _leader_line(ann):
    prims = dim_render._diameter_leader(ann, _seg(), _view())
    return prims["dim_lines"][0]


def test_leader_line_covers_pre_label():
    label = "12-"
    ann = {"textLeft": {"x": 200.0, "y": 100.0}, "leaderAngle": -0.7,
           "textLeftLocal": False, "label": label}
    start, end = _leader_line(ann)
    value_w = dim_render._measure_text_width("ø13.5")
    label_w = dim_render._measure_text_width(label)
    # 线左端左移 label 宽,线长 >= label+数值
    assert start[0] <= 200.0 - label_w + 1e-6
    assert end[0] - start[0] >= label_w + value_w - 1e-6


def test_leader_line_covers_post_label():
    ann = {"textLeft": {"x": 200.0, "y": 100.0}, "leaderAngle": -0.7,
           "textLeftLocal": False, "labelAfter": "贯穿"}
    start, end = _leader_line(ann)
    value_w = dim_render._measure_text_width("ø13.5")
    after_w = dim_render._measure_text_width("贯穿")
    assert start[0] == 200.0
    assert end[0] - start[0] >= value_w + after_w - 1e-6


def test_leader_line_no_labels_unchanged():
    ann = {"textLeft": {"x": 200.0, "y": 100.0}, "leaderAngle": -0.7,
           "textLeftLocal": False}
    start, end = _leader_line(ann)
    value_w = dim_render._measure_text_width("ø13.5")
    assert start[0] == 200.0
    assert abs((end[0] - start[0]) - (value_w + 4.0)) < 1e-6


def test_bend_at_left_end_when_circle_left_of_text():
    """圆在文字左侧(文字摆到圆右侧):折点取文字线左端,搁置线向右铺开"""
    ann = {"textLeft": {"x": 200.0, "y": 100.0}, "leaderAngle": -0.7,
           "textLeftLocal": False, "label": "12-"}
    prims = dim_render._diameter_leader(ann, _seg(), _view())
    line_start, line_end = prims["dim_lines"][0]
    bend = prims["dim_lines"][1][0]
    assert abs(bend[0] - line_start[0]) < 1e-6   # 折点=文字线左端
    leader_tip = prims["dim_lines"][1][1]
    assert leader_tip[0] < bend[0]               # 引线向左上(圆在左)


def test_bend_at_right_end_when_circle_right_of_text():
    """圆在文字右侧(文字摆到圆左侧):折点取文字线右端,搁置线向左铺开"""
    ann = {"textLeft": {"x": 20.0, "y": 100.0}, "leaderAngle": 0.7,
           "textLeftLocal": False}
    prims = dim_render._diameter_leader(ann, _seg(), _view())
    line_start, line_end = prims["dim_lines"][0]
    bend = prims["dim_lines"][1][0]
    assert abs(bend[0] - line_end[0]) < 1e-6    # 折点=文字线右端
