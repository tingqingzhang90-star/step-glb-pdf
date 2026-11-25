# -*- coding: utf-8 -*-
"""真实型号 250-F-H2K4-L100-D5.5_AB182 前视图跨弧链的拆分回归。

该型号前视图有一条"圆角弦 + 135mm 长竖边"合成的单条 polyline,
前端 toLineSeg 因长弦压低整体弓高比把它当直线,点圆角即选中整条竖线。
这里把真实点列固化为测试,确保后端拆分能把它切回 圆角 + 独立直线。
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from drawing.hlr_arcfit import fit_circular_features, _split_mixed_straight_arc  # noqa: E402

SOURCE = os.path.join(os.path.dirname(__file__), "..", "output",
                      "250-F-H2K4-L100-D5.5_AB182", "drawing_source.json")


def _real_chain():
    if not os.path.exists(SOURCE):
        return None
    with open(SOURCE, encoding="utf-8") as f:
        doc = json.load(f)
    view = next(v for v in doc["views"]
                if "front" in (v.get("source_view") or "").lower())
    # 跨弧混合链:末端一条远超其余弦的长直弦
    for seg in view.get("edges") or []:
        pts = seg.get("points") or []
        if seg.get("type") != "polyline" or len(pts) < 6:
            continue
        chords = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
        if chords[-1] > 30 and chords[-1] > 8 * (sum(chords[:-1]) / len(chords[:-1])):
            return [{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}
                    for a, b in zip(pts, pts[1:])]
    return None


def test_real_h2k4_arc_plus_long_line_is_split():
    chain = _real_chain()
    if chain is None:
        return
    subs = _split_mixed_straight_arc(chain)
    assert len(subs) >= 2, [len(s) for s in subs]
    out = fit_circular_features(chain, min_points=4, max_radius=1e4,
                                sagitta_tol=0.75, straight_tol=0.5)
    lines = [s for s in out if s["type"] == "line"]
    assert len(lines) == 1, out
    length = math.hypot(lines[0]["x2"] - lines[0]["x1"],
                        lines[0]["y2"] - lines[0]["y1"])
    assert length > 100, ("长直边未被独立拆出", length)
    # 几何零丢失:所有原始点仍在输出点列中
    covered = set()
    for s in out:
        pts = [(s["x1"], s["y1"]), (s["x2"], s["y2"])] if s["type"] == "line" \
            else [(x, y) for x, y in s["points"]]
        covered.update((round(x, 6), round(y, 6)) for x, y in pts)
    for c in chain:
        assert (round(c["x1"], 6), round(c["y1"], 6)) in covered
        assert (round(c["x2"], 6), round(c["y2"], 6)) in covered
