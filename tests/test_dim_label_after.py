# -*- coding: utf-8 -*-
"""伴随文字前置(label)/后置(labelAfter)在 PDF 端的位置测试

前后端同公式:先按数值文字实际宽度取基线起点/终点,再沿基线偏移 LABEL_GAP;
竖直标注必须同时偏移 x/y,只按 x 偏移会与数值重合。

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
    text_w = dim_render._measure_text_width("100")
    prims = dim_render._texts_and_final(_prims(), "100", None, "行程", "总长")
    assert len(prims["texts"]) == 3
    before, after = prims["texts"][1], prims["texts"][2]
    assert before["text"] == "行程" and after["text"] == "总长"
    assert before["pos"][0] == pytest.approx(100.0 - text_w / 2 - gap, abs=1e-6)
    assert before["anchor"] == "end"
    assert after["pos"][0] == pytest.approx(100.0 + text_w / 2 + gap, abs=1e-6)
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
    text_w = dim_render._measure_text_width("100")
    prims = dim_render._texts_and_final(_prims(angle), "100", None, "行程", "总长")
    before, after = prims["texts"][1], prims["texts"][2]
    offset = text_w / 2 + gap
    assert before["pos"][0] == pytest.approx(100.0 - math.cos(angle) * offset, abs=1e-6)
    assert after["pos"][0] == pytest.approx(100.0 + math.cos(angle) * offset, abs=1e-6)
    assert before["pos"][1] != 50.0 and after["pos"][1] != 50.0


def test_vertical_labels_do_not_overlap_value():
    gap = dim_style.dim_label_gap_mm()
    text_w = dim_render._measure_text_width("100")
    result = dim_render._texts_and_final(_prims(math.pi / 2), "100", None, "行程", "总长")
    before, after = result["texts"][1], result["texts"][2]
    assert before["pos"][0] == pytest.approx(after["pos"][0], abs=1e-6)
    assert abs((before["pos"][1] - after["pos"][1]) - (text_w + 2 * gap)) < 1e-6


def test_after_starts_after_start_anchored_value():
    """直径文字左对齐,后置标签要从文字末端起算,不能压在 ø22 上"""
    text = "ø22"
    prims = _prims()
    prims["texts"][0].update({"text": text, "anchor": "start"})
    gap = dim_style.dim_label_gap_mm()
    text_w = dim_render._measure_text_width(text)
    result = dim_render._texts_and_final(prims, text, None, "行程", "总长")
    before, after = result["texts"][1], result["texts"][2]
    assert before["pos"][0] == pytest.approx(100.0 - gap, abs=1e-6)
    assert after["pos"][0] == pytest.approx(100.0 + text_w + gap, abs=1e-6)
    assert before["pos"][1] == after["pos"][1] == 50.0
