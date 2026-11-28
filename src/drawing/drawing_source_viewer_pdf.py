# -*- coding: utf-8 -*-
"""从成品 drawing_source.json 直接出 PDF,复刻前端 ?src= 查看器的显示流程。

前端查看器把 JSON 的 views/annotations/tables 原样灌回画布,由 core.js 按边
的 mm 真值重算标注几何。后端没有浏览器状态,这里按同一数据流程在服务端重建:

    JSON view  →  前端 view 形状(bbox.scale 为 mm 换算比例)
    JSON refs  →  按 idx 取边(resolveDimRef 语义)
    JSON ann   →  build_dim_primitives(core.js 的 Python 移植,只读调用)
    JSON table →  原样绘制

标注文字与前端 renderDimension 同源:重算值优先,customText 非空时按前端规则
覆盖,源文件 ann.text 是历史快照、不参与显示。parallel 标注走这里复刻的前端
几何(见 _parallel_prims),不用 dim_render 里那条会把界线画歪的旧实现。
motor-envelope 依赖运行时包络数据,纯 ?src= 查看时前端同样不显示,这里跳过。
本模块不改动 dim_render.py,也不触碰模板出图链路。
"""
import os

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas

from drawing.dim import dim_render
from drawing.dim.dim_geometry import (
    build_linear_arrows, extend_linear_line, format_mm, line_basis,
    offset_point, to_line_seg,
)
from drawing.dim.dim_pdf_sheet import (
    SheetMapper, _C_EDGE, _draw_primitives, _draw_table_placement, _draw_view_edges,
)
from drawing.dim.dim_render import (
    _arrow_mode, _ensure_font, _ext_line, _linear_text, _line_extension,
    _parallel_mm_distance, _sheet_point, build_dim_primitives,
)


def _parallel_prims(ann, segs, views):
    """前端 buildLinearParallelGeometry 的同源实现(core.js:246-307)。

    dim_render 的旧实现用 q1 在 line1 上的投影(closest_point_on_line 会把投影
    clamp 在线段内)作起点,又让 dim_end 被 extend_linear_line 的返回值覆盖,
    第二条界线因此连到延长后的端点,画出斜线。这里按前端做法:两中点定基线、
    start/end 严格沿 normal,dimEnd 保持原始值,延长线只用于 dim_lines。
    """
    line1, line2 = to_line_seg(segs[0]), to_line_seg(segs[1])
    v1, v2 = views[0], views[1]
    if not line1 or not line2:
        return None
    p1 = _sheet_point(v1, line1["x1"], line1["y1"])
    p2 = _sheet_point(v1, line1["x2"], line1["y2"])
    q1 = _sheet_point(v2, line2["x1"], line2["y1"])
    q2 = _sheet_point(v2, line2["x2"], line2["y2"])
    basis, basis2 = line_basis(p1, p2), line_basis(q1, q2)
    if not basis or not basis2:
        return None
    align = basis["unit"][0] * basis2["unit"][0] + basis["unit"][1] * basis2["unit"][1]
    if abs(align) < 0.996:
        return None
    m1 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    m2 = ((q1[0] + q2[0]) / 2, (q1[1] + q2[1]) / 2)
    normal = basis["perp"]
    distance = (m2[0] - m1[0]) * normal[0] + (m2[1] - m1[1]) * normal[1]
    if distance < 0:
        normal = (-normal[0], -normal[1])
        distance = -distance
    if distance < 0.5:
        return None
    mid = ((m1[0] + m2[0]) / 2, (m1[1] + m2[1]) / 2)
    start = (mid[0] - normal[0] * distance / 2, mid[1] - normal[1] * distance / 2)
    end = offset_point(start, normal, distance)
    offset = ann.get("offset") or 50
    dim_base = offset_point(start, basis["unit"], offset)
    dim_end = offset_point(dim_base, normal, distance)
    mm_val = _parallel_mm_distance(line1, line2)
    if mm_val is None:
        mm_val = distance / (v1["scale"] * (v1["k"] or 1.0))
    text = format_mm(mm_val)
    arrows = build_linear_arrows(dim_base, dim_end, normal, text, _arrow_mode(ann))
    line_start, line_end = extend_linear_line(
        dim_base, dim_end, arrows["outward"], normal, *_line_extension(ann), fs=dim_render._CUR_FS)
    tmid = ((dim_base[0] + dim_end[0]) / 2, (dim_base[1] + dim_end[1]) / 2)
    return {
        "lines": [_ext_line(start, dim_base), _ext_line(end, dim_end)],
        "dim_lines": [(line_start, line_end)],
        "arrows": [arrows["arrow1"], arrows["arrow2"]],
        "texts": [_linear_text(normal, tmid, text, ann.get("textSlide") or 0.0)],
        "center_marks": [], "text": text,
    }


def _normalize_view(v):
    """成品 JSON 的 view → 前端 placedView / 后端 placement 共用形状。

    前端 getViewMmScale 取 bbox.scale,getSheetPoint 取 view.scale;两者都保留。
    k 供 dim_render 的 mm 回退换算使用,优先 px_per_mm 再 bbox.scale。
    """
    bbox = v.get("bbox") or {}
    return {
        **v,
        "segs": v.get("edges") or [],
        "hidden": v.get("hidden_edges") or [],
        "k": v.get("px_per_mm") or bbox.get("scale") or 1.0,
    }


def _view_map(doc):
    return {v["id"]: _normalize_view(v) for v in doc.get("views", [])}


def _resolve_ref(ref, views):
    """前端 resolveDimRef 语义:按 viewId + idx 直接取边,不做几何匹配。"""
    view = views.get(ref.get("viewId"))
    if view is None:
        return None
    bucket = view["hidden"] if ref.get("type") == "hiddenEdges" else view["segs"]
    idx = ref.get("idx")
    if not isinstance(idx, int) or not (0 <= idx < len(bucket)):
        return None
    return bucket[idx], view


def _build_dimension_items(doc, views):
    """把 JSON annotations 还原成可渲染的标注项,跳过前端也不显示的项。"""
    items = []
    for ann in doc.get("annotations", []):
        if ann.get("mode") == "motor-envelope":
            continue
        segs, vlist = [], []
        refs = list(ann.get("refs") or []) + list(ann.get("groupRefs") or [])
        for ref in refs:
            resolved = _resolve_ref(ref, views)
            if resolved is None:
                break
            segs.append(resolved[0])
            vlist.append(resolved[1])
        else:
            if segs:
                items.append({"annotation": ann, "segs": segs, "views": vlist})
    return items


def _draw_frame(c, sheet_w, sheet_h):
    m = 20
    c.setStrokeColorRGB(*_C_EDGE)
    c.setLineWidth(0.8)
    c.rect(m, m, sheet_w - 2 * m, sheet_h - 2 * m, stroke=1, fill=0)


def _build_prims(ann, segs, views):
    """标注构建分派:parallel 用前端同源实现,其余沿用 dim_render。"""
    if ann.get("type") == "linear" and ann.get("mode") == "parallel":
        return _parallel_prims(ann, segs, views)
    return build_dim_primitives(ann, segs, views)


def _draw_dimensions(c, items, mapper):
    for item in items:
        ann = item["annotation"]
        prims = _build_prims(ann, item["segs"], item["views"])
        if prims:
            _draw_primitives(c, prims, ann.get("color"), mapper)


def render_source_pdf(doc, out_pdf):
    """把 drawing_source.json 渲染成矢量 PDF,返回绝对路径。"""
    _ensure_font()
    sheet = doc.get("sheet", {})
    sheet_w = sheet.get("width", 420)
    sheet_h = sheet.get("height", 297)
    mapper = SheetMapper(sheet_w, sheet_h)

    views = _view_map(doc)
    items = _build_dimension_items(doc, views)

    out_dir = os.path.dirname(os.path.abspath(out_pdf))
    os.makedirs(out_dir, exist_ok=True)
    c = pdf_canvas.Canvas(out_pdf, pagesize=(sheet_w * mm, sheet_h * mm))
    c.setTitle(f"{doc.get('model_id') or ''} ({sheet.get('size', 'A3')})")
    c.scale(mm, mm)

    _draw_frame(c, sheet_w, sheet_h)
    for placement in views.values():
        _draw_view_edges(c, placement, mapper)
    for table in doc.get("tables", []):
        _draw_table_placement(c, table, mapper)
    _draw_dimensions(c, items, mapper)

    c.showPage()
    c.save()
    return os.path.abspath(out_pdf)
