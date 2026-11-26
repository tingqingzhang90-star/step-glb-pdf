# -*- coding: utf-8 -*-
"""回归:图纸比例变化时按 r_target/r_base 缩放标注 offset。"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim.dim_rebind import drawing_ratio, scale_annotation_offset


def _view(k, s):
    return {"bbox": {"scale": k}, "scale": s}


def test_drawing_ratio_is_k_times_s():
    assert abs(drawing_ratio(_view(0.1512, 0.7)) - 0.1512 * 0.7) < 1e-9
    assert abs(drawing_ratio({"k": 0.2, "scale": 0.5}) - 0.1) < 1e-9


def test_linear_offset_and_font_scaled_by_ratio():
    ann = {"type": "linear", "mode": "single", "offset": 20.0}
    base = _view(0.15, 0.7)   # r0 = 0.105
    target = _view(0.12, 0.7)  # r1 = 0.084, ratio = 0.8
    assert scale_annotation_offset(ann, base, target) is True
    assert abs(ann["offset"] - 16.0) < 1e-9
    assert abs(ann["fontScale"] - 0.8) < 1e-9


def test_font_scale_accumulates_across_rebinds():
    ann = {"type": "linear", "offset": 20.0, "fontScale": 1.2}
    scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.12, 0.7))
    assert abs(ann["fontScale"] - 1.2 * 0.8) < 1e-9


def test_negative_offset_keeps_sign():
    ann = {"type": "linear", "mode": "parallel", "offset": -15.0}
    scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.12, 0.7))
    assert abs(ann["offset"] - (-12.0)) < 1e-9
    assert abs(ann["fontScale"] - 0.8) < 1e-9


def test_all_types_get_font_scale():
    d = {"type": "diameter", "offset": 30.0}
    assert scale_annotation_offset(d, _view(0.15, 0.7), _view(0.12, 0.7)) is True
    assert abs(d["offset"] - 24.0) < 1e-9 and abs(d["fontScale"] - 0.8) < 1e-9
    n = {"type": "center-mark"}
    assert scale_annotation_offset(n, _view(0.15, 0.7), _view(0.12, 0.7)) is True
    assert abs(n["fontScale"] - 0.8) < 1e-9


def test_same_ratio_no_change():
    ann = {"type": "linear", "offset": 10.0}
    assert scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.15, 0.7)) is False
    assert ann["offset"] == 10.0


def test_zero_ratio_no_change():
    ann = {"type": "linear", "offset": 10.0}
    assert scale_annotation_offset(ann, _view(0, 0.7), _view(0.12, 0.7)) is False
    assert ann["offset"] == 10.0


def test_sheet_lengths_scaled_by_ratio():
    ann = {
        "type": "diameter",
        "leaderLength": 30.0,
        "radius": 200.0,
        "textSlide": 10.0,
        "extensionStartPx": 5.0,
        "extensionEndPx": 7.0,
    }
    scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.12, 0.7))
    for key, before in (("leaderLength", 30.0), ("radius", 200.0),
                        ("textSlide", 10.0), ("extensionStartPx", 5.0),
                        ("extensionEndPx", 7.0)):
        assert abs(ann[key] - before * 0.8) < 1e-9, (key, ann[key])


def test_leader_text_left_local_scaled_by_bbox_only():
    ann = {
        "type": "diameter",
        "diameterMode": "leader",
        "textLeft": {"x": 100.0, "y": -50.0},
        "textLeftLocal": True,
    }
    # bbox 0.15→0.12 (×0.8), scale 0.7→0.5 (×0.714):局部坐标只随 bbox 缩放
    scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.12, 0.5))
    assert abs(ann["textLeft"]["x"] - 80.0) < 1e-9
    assert abs(ann["textLeft"]["y"] - (-40.0)) < 1e-9
    assert abs(ann["fontScale"] - (0.12 * 0.5) / (0.15 * 0.7)) < 1e-9


def test_leader_text_left_absolute_scaled_by_ratio():
    ann = {"type": "diameter", "textLeft": {"x": 100.0, "y": -50.0}}
    scale_annotation_offset(ann, _view(0.15, 0.7), _view(0.12, 0.7))
    assert abs(ann["textLeft"]["x"] - 80.0) < 1e-9
    assert abs(ann["textLeft"]["y"] - (-40.0)) < 1e-9
