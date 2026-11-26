# -*- coding: utf-8 -*-
"""模板引用必须以模板自身边线为准,不能重新投影基准型号

重新投影的边线数量/顺序会随管线版本漂移(实测 front 视图 3058→3059),
同一 idx 在模板与重投影里指向不同几何,标注就会绑错并跑出视图。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from batch import batch_drawing
from drawing import frontend_template
from drawing.dim import dim_rebind


def _circle(cx, cy, r):
    return {"type": "circle", "cx": 0.0, "cy": 0.0, "r": 0.0,
            "meta": {"radius": r, "center_mm": [cx, cy]}}


def _template(edges):
    return {
        "model_id": "250-X-H1K1-L100-D11",
        "views": [{"id": "view_1", "source_view": "left", "edges": edges,
                   "hidden_edges": [], "bbox": {"scale": 0.2}}],
        "annotations": [{"id": "dim_1", "type": "linear", "mode": "center",
                         "refs": [{"viewId": "view_1", "idx": 1, "type": "edges"}]}],
    }


def test_prepare_base_uses_template_edges(monkeypatch):
    wanted = _circle(-173.0, -384.0, 13.0)
    doc = _template([_circle(-173.0, 66.0, 13.0), wanted])

    def must_not_reproject(*args, **kwargs):
        raise AssertionError("基准引用不能再从重新投影里取")

    monkeypatch.setattr(frontend_template, "resolve_base_views", must_not_reproject)
    monkeypatch.setattr(batch_drawing.anchor_resolver, "resolve_anchors",
                        lambda model_id: {"anchors": []})

    base = batch_drawing.prepare_base(doc, "/nonexistent")
    assert base["refs"][0]["refs"][0]["seg"] is wanted
    assert base["views"]["view_1"]["edges"] is doc["views"][0]["edges"]


def test_rebind_survives_edge_index_drift():
    """目标视图前面多了一条边,模板边仍要按几何指纹匹配到正确下标"""
    wanted = _circle(-173.0, -384.0, 13.0)
    doc = _template([_circle(-173.0, 66.0, 13.0), wanted])
    base_views = frontend_template.template_base_views(doc)
    entry = frontend_template.resolve_base_refs(doc, base_views)[0]["refs"][0]

    target = [_circle(999.0, 999.0, 5.0), _circle(-173.0, 66.0, 13.0), wanted]
    ctx = {"back": -1e9, "front": -1e9, "scale": 1.0, "delta": 0.0}
    seg, _score, idx = dim_rebind.match_edge(entry["seg"], "left", ctx, target)
    assert seg is wanted and idx == 2


def test_group_only_annotation_refs_are_resolved_for_scale():
    """分度圆直径只有 groupRefs、refs 为空,比例缩放必须回退到 group_refs 取 viewId"""
    doc = _template([_circle(-173.0, 66.0, 13.0)])
    doc["annotations"] = [{
        "id": "pcd_1", "type": "diameter", "diameterMode": "leader",
        "groupRefs": [{"viewId": "view_1", "idx": 0, "type": "edges"}],
    }]
    base_views = frontend_template.template_base_views(doc)
    item = frontend_template.resolve_base_refs(doc, base_views)[0]
    assert item["refs"] == []
    assert len(item["group_refs"]) == 1
    assert dim_rebind.ref_view_id(item) == "view_1"

    ann = dict(item["dim"])
    dim_rebind.scale_annotation_offset(
        ann, {"bbox": {"scale": 0.15}, "scale": 0.7},
        {"bbox": {"scale": 0.12}, "scale": 0.7})
    assert abs(ann["fontScale"] - 0.8) < 1e-9

