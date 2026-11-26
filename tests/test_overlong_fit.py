# -*- coding: utf-8 -*-
"""overlong_fit 编排器端到端单测 + 几何指纹回归。

运行: conda run -n pdf1 python -m pytest tests/test_overlong_fit.py -q
"""
import copy
import json
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import overlong_fit as of
from drawing.dim import sheet_layout as sl

A3 = {"width": 420, "height": 297, "size": "A3"}


def _line(x1, y1, x2, y2, mm=None):
    seg = {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2}
    if mm:
        seg["meta"] = {"mm_coords": mm}
    return seg


def _placement(scale=0.9, width=200, x=40, y=40, k=0.3, source_view="left"):
    return {"x": x, "y": y, "scale": scale, "source_view": source_view,
            "segs": [_line(0, 0, width, 60, [0, 0, 1000, 60])],
            "hidden": [], "k": k, "bbox": {"scale": k}}


def _ann(idx=0):
    return {"id": "dim_1", "type": "linear", "mode": "single",
            "refs": [{"viewId": "v", "idx": idx, "type": "edges"}]}


def _rebound(p, ann):
    # 真实链路里 ann["refs"] 与 ref_map 是同一批 dict(batch_drawing 直接赋值),
    # 测试必须复现这个共享关系才能锁住 resync/remap 的顺序陷阱。
    return [{"status": "matched", "annotation": ann,
             "ref_map": ann["refs"], "ref_map_target": "refs",
             "segs": [dict(p["segs"][0])], "views": [p]}]


def _fingerprint(placements):
    fp = []
    for vid in sorted(placements):
        for seg in placements[vid]["segs"]:
            if seg.get("type") == "line":
                fp.append(("line", round(seg["x1"], 3), round(seg["y1"], 3),
                           round(seg["x2"], 3), round(seg["y2"], 3)))
            elif seg.get("type") == "polyline":
                fp.append(("polyline", tuple(round(v, 3) for pnt in seg["points"]
                                            for v in pnt)))
            elif seg.get("type") == "circle":
                fp.append(("circle", round(seg["cx"], 3), round(seg["cy"], 3),
                           round(seg["r"], 3)))
    return fp


def test_normal_model_unchanged_byte_for_byte():
    p = _placement(scale=0.5, width=200)
    placements = {"v": p}
    ann = _ann()
    before_fp = _fingerprint(placements)
    before_scale = p["scale"]
    before_xy = (p["x"], p["y"])
    rebound = _rebound(p, ann)
    report = of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "OK"})
    assert report["changed"] is False
    assert report["is_break"] is False
    assert p["scale"] == before_scale
    assert (p["x"], p["y"]) == before_xy
    assert _fingerprint(placements) == before_fp


def test_overlong_model_keeps_view_scale_fixed():
    p = _placement(scale=0.9, width=400)
    placements = {"v": p}
    ann = _ann()
    rebound = _rebound(p, ann)
    report = of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "LONG"})
    assert report["changed"] is True
    assert report["factor"] == 1.0
    assert p["scale"] == 0.9, "后端不得改动模板写入的 view.scale"


def test_extreme_overlong_uses_break_view():
    p = _placement(scale=0.5, width=4000)
    placements = {"v": p}
    ann = _ann()
    rebound = _rebound(p, ann)
    report = of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "HUGE"})
    assert report["changed"] is True
    assert report["is_break"] is True
    assert p.get("break_view") is not None
    proxy_idx = p["break_view"]["proxy_start"]
    proxy = p["segs"][proxy_idx]
    assert proxy["measure"] is True
    assert proxy["meta"]["mm_coords"] == [0, 0, 1000, 60]


def test_break_remaps_annotation_refs():
    p = _placement(scale=0.5, width=4000)
    placements = {"v": p}
    ann = _ann()
    anns = [ann]
    rebound = _rebound(p, ann)
    of.adapt(placements, rebound, anns, {"sheet": A3, "model_id": "HUGE"})
    idx = ann["refs"][0]["idx"]
    assert idx < len(p["segs"])
    assert p["segs"][idx].get("measure") is True
    # 模板 PDF 用的 rebound.segs 也必须同步成代理边(共享 refs 的顺序陷阱)
    assert rebound[0]["segs"][0].get("measure") is True
    assert rebound[0]["segs"][0]["meta"]["mm_coords"] == [0, 0, 1000, 60]


def test_normal_model_fingerprint_matches_serialized_edges():
    p = _placement(scale=0.5, width=200)
    placements = {"v": p}
    ann = _ann()
    before = json.dumps(_fingerprint(placements))
    rebound = _rebound(p, ann)
    of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "OK"})
    after = json.dumps(_fingerprint(placements))
    assert after == before


def test_drawing_ratio_is_bbox_scale_times_view_scale():
    p = _placement(scale=0.7, width=200, k=0.1151)
    assert abs(of.drawing_ratio({"v": p}) - 0.1151 * 0.7) < 1e-6


def test_small_ratio_no_break_when_not_overlong():
    # 比例 0.1151×0.7≈0.0806 < 0.1,但视图在框内(不超框),不应因比例小而断裂
    p = _placement(scale=0.7, width=200, k=0.1151)
    placements = {"v": p}
    ann = _ann()
    rebound = _rebound(p, ann)
    report = of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "L900"})
    assert report["is_break"] is False
    assert report["reason"] == "normal"
    assert p.get("break_view") is None


def test_normal_ratio_no_change_even_if_near_frame():
    # 比例 0.1716×0.7≈0.12 > 0.1,应在框内零改动
    p = _placement(scale=0.7, width=200, k=0.1716)
    placements = {"v": p}
    ann = _ann()
    before_fp = _fingerprint(placements)
    rebound = _rebound(p, ann)
    report = of.adapt(placements, rebound, [ann], {"sheet": A3, "model_id": "L100"})
    assert report["changed"] is False
    assert _fingerprint(placements) == before_fp


def test_two_horizontal_views_break_together_with_equal_width():
    p1 = _placement(scale=0.5, width=4000, source_view="left")
    p2 = _placement(scale=0.5, width=3200, y=120, source_view="right")
    placements = {"v1": p1, "v2": p2}
    ann = _ann()
    report = of.adapt(placements, _rebound(p1, ann), [ann],
                      {"sheet": A3, "model_id": "TWO"})
    assert report["is_break"] is True
    assert p1.get("break_view") is not None
    assert p2.get("break_view") is not None
    r1, r2 = sl.view_rect(p1), sl.view_rect(p2)
    assert abs((r1[2] - r1[0]) - (r2[2] - r2[0])) < 1e-3


def test_vertical_overflow_does_not_break():
    p = _placement(scale=1.0, width=60)
    p["segs"] = [_line(0, 0, 60, 400, [0, 0, 60, 400])]
    placements = {"v": p}
    ann = _ann()
    report = of.adapt(placements, _rebound(p, ann), [ann],
                      {"sheet": A3, "model_id": "TALL"})
    assert report["is_break"] is False
    assert p.get("break_view") is None


def test_view_scale_fixed_even_when_breaking_at_floor():
    # bbox.scale 触底后仍超框→断裂;view.scale 始终等于模板值
    p = _placement(scale=0.9, width=20000, k=0.2)
    placements = {"v": p}
    ann = _ann()
    report = of.adapt(placements, _rebound(p, ann), [ann],
                      {"sheet": A3, "model_id": "FLOOR"})
    assert report["is_break"] is True
    assert p["scale"] == 0.9
    assert p["bbox"]["scale"] == 0.2


def test_projection_floor_stops_shrinking_bbox_scale():
    from core import drawing_engine as de
    # 自然比例 0.08 低于下限 0.1 → 抬到 0.1;高于下限则原样保留
    assert abs(de.clamp_uniform_scale(0.08, 0.1) - 0.1) < 1e-9
    assert abs(de.clamp_uniform_scale(0.3, 0.1) - 0.3) < 1e-9
    assert abs(de.clamp_uniform_scale(0.08, None) - 0.08) < 1e-9
    assert sl.MIN_DRAWING_RATIO == 0.1
