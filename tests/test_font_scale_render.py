# -*- coding: utf-8 -*-
"""回归:标注 fontScale 传导到后端文字图元与字宽测量。"""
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
