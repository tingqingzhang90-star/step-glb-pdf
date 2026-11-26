# -*- coding: utf-8 -*-
"""对齐组识别 + 冲突检测 + 整组重排回归测试。

运行: conda run -n pdf1 python -m pytest tests/test_layout_groups.py -q
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing.dim import layout_groups as lg
from drawing.dim import overlong_fit as of
from drawing.dim import sheet_layout as sl

A3 = {"width": 420, "height": 297, "size": "A3"}


def _view(x, y, w=100, h=40, s=1.0):
    return {"x": x, "y": y, "scale": s,
            "contentBBox": {"x": 0, "y": 0, "width": w, "height": h}}


def _placement(x, y, w=100, h=40, s=1.0, source="left"):
    return {"x": x, "y": y, "scale": s, "source_view": source,
            "segs": [{"type": "line", "x1": 0, "y1": 0, "x2": w, "y2": h}],
            "hidden": [], "k": 0.3, "bbox": {"scale": 0.3}}


def _template(views, tables=None):
    doc = {"sheet": A3, "model_id": "TEST"}
    doc["views"] = [dict(v, id=f"v{i}") for i, v in enumerate(views)]
    if tables:
        doc["tables"] = tables
    return doc


def test_detect_align_groups_by_source_and_center():
    # left/left_top X 中心相同 → 同组;front 与 left Y 中心相同 → 连通为一组
    tpl = _template([
        dict(_view(100, 50), source_view="left"),
        dict(_view(100, 150), source_view="left_top"),
        dict(_view(20, 50), source_view="front"),
    ])
    groups = lg.detect_align_groups(tpl)
    assert groups == [["v0", "v1", "v2"]]


def test_detect_align_groups_rejects_different_center():
    tpl = _template([
        dict(_view(100, 50), source_view="left"),
        dict(_view(200, 150), source_view="left_top"),
    ])
    assert lg.detect_align_groups(tpl) == []


def test_conflicts_detect_view_overlap_and_table_overlap():
    tpl = _template([_view(100, 60), _view(180, 60)],
                    tables=[{"x": 50, "y": 90, "col_widths": [100], "row_heights": [50]}])
    placements = {"v0": _placement(100, 60), "v1": _placement(180, 60)}
    issues = lg.conflicts(placements, [], tpl, A3)
    assert any(i.startswith("view-overlap") for i in issues)
    assert any(i.startswith("table-overlap") for i in issues)


def test_relocate_groups_moves_whole_group_without_breaking_alignment():
    tpl = _template([
        dict(_view(100, 50), source_view="left"),
        dict(_view(100, 150), source_view="left_top"),
    ], tables=[{"x": 60, "y": 180, "col_widths": [200], "row_heights": [60]}])
    placements = {"v0": _placement(100, 50), "v1": _placement(100, 150)}
    before_dx = placements["v1"]["x"] - placements["v0"]["x"]
    lg.relocate_groups(placements, [], tpl, A3,
                       lg.detect_align_groups(tpl))
    assert placements["v1"]["x"] - placements["v0"]["x"] == before_dx
    assert (placements["v0"]["x"], placements["v0"]["y"]) != (100, 50), \
        "组应整体位移以避开表格"


def test_break_keeps_content_center_for_two_aligned_views():
    tpl = _template([
        dict(_view(40, 50, w=1400), source_view="left"),
        dict(_view(40, 150, w=1400), source_view="left_top"),
    ])
    placements = {
        "v0": _placement(40, 50, w=1400),
        "v1": _placement(40, 150, w=1400),
    }
    centers_before = [lg.content_center(v) for v in tpl["views"]]
    of.adapt(placements, [], [], tpl)
    for i, vid in enumerate(("v0", "v1")):
        p = placements[vid]
        cb = sl.seg_bbox(p["segs"])
        cx = p["x"] + (cb[0] + cb[2]) / 2 * p["scale"]
        cy = p["y"] + (cb[1] + cb[3]) / 2 * p["scale"]
        assert abs(cx - centers_before[i][0]) < 1e-3, "断裂后 X 中心应保持不变"
        assert abs(cy - centers_before[i][1]) < 1e-3
