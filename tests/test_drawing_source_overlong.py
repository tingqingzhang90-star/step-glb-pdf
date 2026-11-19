# -*- coding: utf-8 -*-
"""源文件直出 PDF 自适应一致性:view.scale 口径 + measure 边跳过。

运行: conda run -n pdf1 python -m pytest tests/test_drawing_source_overlong.py -q
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from drawing import drawing_source_render as dsr
from drawing.dim import break_view as bv


def test_view_scale_prefers_view_scale_over_bbox():
    view = {"scale": 0.93, "bbox": {"scale": 0.1545}}
    assert dsr._view_scale(view) == 0.93
    assert dsr._view_scale({"bbox": {"scale": 0.2}}) == 0.2


def test_render_break_view_source_pdf(tmp_path):
    placement = {"segs": [
        {"type": "line", "x1": 0, "y1": 50, "x2": 400, "y2": 50,
         "meta": {"mm_coords": [0, 50, 1000, 50]}},
    ], "hidden": []}
    bv.rebuild_view_edges(placement, 100, 300, 180, 0, 100)
    doc = {
        "schema_version": "1.0",
        "sheet": {"width": 420, "height": 297},
        "model_id": "BREAK",
        "views": [{
            "id": "v", "x": 20, "y": 20, "scale": 0.5,
            "edges": placement["segs"], "hidden_edges": [],
        }],
        "annotations": [],
    }
    out = tmp_path / "break.pdf"
    dsr.render_drawing_source_pdf(doc, str(out))
    assert out.exists() and out.stat().st_size > 0
