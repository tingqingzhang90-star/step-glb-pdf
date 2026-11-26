# -*- coding: utf-8 -*-
"""回归:标注 fontScale 传导到后端文字图元与字宽测量。"""
import math
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import dim_render as dr


def test_measure_text_width_scales():
    base = dr._measure_text_width("250")
    half = dr._measure_text_width("250", 0.5)
    assert abs(half - base * 0.5) < 1e-6, (base, half)


def test_texts_carry_font_scale():
    prims = {
        "lines": [], "dim_lines": [], "arrows": [],
        "texts": [{"pos": (10, 20), "text": "250", "angle": 0, "anchor": "middle"}],
        "center_marks": [], "text": "250",
    }
    out = dr._texts_and_final(prims, "250", None, None, None, font_scale=0.8)
    for t in out["texts"]:
        assert abs(t["fontScale"] - 0.8) < 1e-9


def test_label_gap_scales_with_font():
    prims = {
        "lines": [], "dim_lines": [], "arrows": [],
        "texts": [{"pos": (10, 20), "text": "250", "angle": 0, "anchor": "middle"}],
        "center_marks": [], "text": "250",
    }
    out1 = dr._texts_and_final(dict(prims, texts=[dict(t) for t in prims["texts"]]),
                               "250", None, "A", None, font_scale=1.0)
    out2 = dr._texts_and_final(dict(prims, texts=[dict(t) for t in prims["texts"]]),
                               "250", None, "A", None, font_scale=0.5)
    gap1 = out1["texts"][1]["pos"][0] - out1["texts"][0]["pos"][0]
    gap2 = out2["texts"][1]["pos"][0] - out2["texts"][0]["pos"][0]
    assert abs(gap1 / gap2 - 2.0) < 1e-6, (gap1, gap2)


def test_arrow_scales_around_tip():
    prims = {
        "lines": [], "dim_lines": [],
        "arrows": [[(100.0, 50.0), (80.0, 48.0), (80.0, 52.0)]],
        "texts": [{"pos": (10, 20), "text": "250", "angle": 0, "anchor": "middle"}],
        "center_marks": [{"pos": (5, 5), "r": 2.0, "angle": None}],
        "text": "250",
    }
    out = dr._texts_and_final(prims, "250", None, None, None, font_scale=0.5)
    arrow = out["arrows"][0]
    # 箭尖不动,箭身到箭尖的距离减半
    assert arrow[0] == (100.0, 50.0)
    assert abs(arrow[1][0] - 90.0) < 1e-9
    assert abs(arrow[1][1] - 49.0) < 1e-9
    assert abs(out["center_marks"][0]["r"] - 1.0) < 1e-9


def test_diameter_gets_font_scale():
    from drawing.dim.dim_rebind import drawing_ratio, scale_annotation_offset
    ann = {"type": "diameter", "offset": None}
    base = {"bbox": {"scale": 0.15}, "scale": 0.7}
    target = {"bbox": {"scale": 0.12}, "scale": 0.7}
    assert scale_annotation_offset(ann, base, target) is True
    assert abs(ann["fontScale"] - 0.8) < 1e-9
    assert ann["offset"] is None


def test_angle_visual_lengths_scale_with_font_scale():
    segs = [
        {"type": "circle", "cx": 0, "cy": 0, "r": 1},
        {"type": "circle", "cx": 100, "cy": 0, "r": 1},
        {"type": "circle", "cx": 0, "cy": 100, "r": 1},
    ]
    views = [{"x": 0, "y": 0, "scale": 1}] * 3
    ann = {"type": "angle", "angleMode": "points", "radius": 200,
           "refs": [{"pointKind": "center"}] * 3}

    def render(fs):
        dr._CUR_FS = fs
        return dr._angle_points(ann, segs, views)

    try:
        base = render(1.0)
        doubled = render(2.0)
    finally:
        dr._CUR_FS = 1.0

    gap1 = math.hypot(*base["texts"][0]["pos"]) - 200
    gap2 = math.hypot(*doubled["texts"][0]["pos"]) - 200
    assert abs(gap2 / gap1 - 2.0) < 1e-6

    over1 = math.hypot(*base["lines"][0][1]) - 200
    over2 = math.hypot(*doubled["lines"][0][1]) - 200
    assert abs(over2 / over1 - 2.0) < 1e-6

    tail1 = abs(base["arcs"][0][0][1])
    tail2 = abs(doubled["arcs"][0][0][1])
    assert abs(tail2 / tail1 - 2.0) < 1e-6
