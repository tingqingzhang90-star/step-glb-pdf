# -*- coding: utf-8 -*-
"""伴随文字前置(label)/后置(labelAfter)在 PDF 端的位置测试

前后端同公式:前置 x = 数值x - cos(angle)*LABEL_GAP、anchor=end;
后置 x = 数值x + cos(angle)*LABEL_GAP、anchor=start;两者共用数值基线 y。

运行:
    C:\\Users\\<user>\\.conda\\envs\\pdf1\\python.exe -m pytest tests/test_dim_label_after.py -v
"""
import math
import os
import sys

import pytest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import dim_render, dim_style  # noqa: E402


def _prims(angle=0.0):
    return {
        "texts": [{"pos": (100.0, 50.0), "text": "100", "angle": angle, "anchor": "middle"}]
    }


def test_before_and_after_are_mirrored():
    gap = dim_style.dim_label_gap_mm()
    prims = dim_render._texts_and_final(_prims(), "100", None, "行程", "总长")
    assert len(prims["texts"]) == 3
    before, after = prims["texts"][1], prims["texts"][2]
    assert before["text"] == "行程" and after["text"] == "总长"
    assert before["pos"][0] == pytest.approx(100.0 - gap, abs=1e-6)
    assert before["anchor"] == "end"
    assert after["pos"][0] == pytest.approx(100.0 + gap, abs=1e-6)
    assert after["anchor"] == "start"
    assert before["pos"][1] == after["pos"][1] == 50.0


def test_after_only():
    prims = dim_render._texts_and_final(_prims(), "100", None, None, "总长")
    assert len(prims["texts"]) == 2
    assert prims["texts"][1]["text"] == "总长"
    assert prims["texts"][1]["anchor"] == "start"


def test_labels_follow_text_angle():
    angle = math.pi / 4
    gap = dim_style.dim_label_gap_mm()
    prims = dim_render._texts_and_final(_prims(angle), "100", None, "行程", "总长")
    before, after = prims["texts"][1], prims["texts"][2]
    assert before["pos"][0] == pytest.approx(100.0 - math.cos(angle) * gap, abs=1e-6)
    assert after["pos"][0] == pytest.approx(100.0 + math.cos(angle) * gap, abs=1e-6)
