# -*- coding: utf-8 -*-
"""超长气缸视图的图纸布局:超框判定、统一缩小与避让重排。

坐标口径:视图边线为调色板局部坐标,图纸坐标 =(x + px*scale, y + py*scale),
与前端 SVG transform 和模板 PDF 的 SheetMapper 一致;单位 mm,y 向下。
"""
from __future__ import annotations

from typing import Any

from drawing.dim.dim_bounds import dim_line_points

INNER_MARGIN_MM = 20.0
MIN_SCALE = 0.35
# 图纸比例 = bbox.scale × view.scale;下限在投影阶段约束 bbox.scale,
# view.scale 来自模板、前端查看时保持不变。低于 1:10 细节看不清。
MIN_DRAWING_RATIO = 0.1
_ANNO_PAD_MM = 10.0
ANNO_PAD_MM = _ANNO_PAD_MM
_AVOID_GAP_MM = 3.0

Rect = tuple[float, float, float, float]


def seg_bbox(segs: list[dict[str, Any]] | None) -> Rect | None:
    """局部坐标下非代理边线的包围盒 (xmin, ymin, xmax, ymax)。"""
    xs: list[float] = []
    ys: list[float] = []
    for s in segs or []:
        if not s or s.get("measure"):
            continue
        st = s.get("type")
        if st == "line":
            xs.extend((s["x1"], s["x2"]))
            ys.extend((s["y1"], s["y2"]))
        elif st == "polyline":
            for p in s.get("points") or []:
                xs.append(p[0])
                ys.append(p[1])
        elif st == "circle":
            xs.extend((s["cx"] - s["r"], s["cx"] + s["r"]))
            ys.extend((s["cy"] - s["r"], s["cy"] + s["r"]))
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def view_rect(placement: dict[str, Any]) -> Rect | None:
    """视图在图纸坐标下的矩形。"""
    b = seg_bbox((placement.get("segs") or []) + (placement.get("hidden") or []))
    if not b:
        return None
    s, ox, oy = placement["scale"], placement["x"], placement["y"]
    return ox + b[0] * s, oy + b[1] * s, ox + b[2] * s, oy + b[3] * s


def _ref_segments(ann: dict[str, Any], placements: dict[str, dict]) -> list[tuple]:
    """标注引用边及其 placement;idx=-1(电机合成边)或越界则跳过。"""
    out: list[tuple] = []
    refs = list(ann.get("refs") or []) + list(ann.get("groupRefs") or [])
    for r in refs:
        p = placements.get(r.get("viewId"))
        idx = r.get("idx")
        if not p or not isinstance(idx, int) or idx < 0:
            continue
        segs = p.get("hidden") if r.get("type") == "hiddenEdges" else p.get("segs")
        if segs and idx < len(segs):
            out.append((segs[idx], p))
    return out


def _seg_endpoints(seg: dict[str, Any]) -> tuple[tuple, tuple] | None:
    st = seg.get("type")
    if st == "line":
        return (seg["x1"], seg["y1"]), (seg["x2"], seg["y2"])
    pts = seg.get("points") or []
    if len(pts) >= 2:
        return tuple(pts[0]), tuple(pts[-1])
    if st == "circle":
        return (seg["cx"], seg["cy"]), (seg["cx"], seg["cy"])
    return None


def annotation_rect(ann: dict[str, Any], placements: dict[str, dict]) -> Rect | None:
    """标注在图纸坐标下的矩形:引用端点与尺寸线一起参与越框判定。"""
    pts: list[tuple] = []
    for seg, p in _ref_segments(ann, placements):
        ends = _seg_endpoints(seg)
        if not ends:
            continue
        s, ox, oy = p["scale"], p["x"], p["y"]
        pts.extend((ox + lx * s, oy + ly * s) for lx, ly in ends)
    pts.extend(dim_line_points(ann, placements))
    if not pts:
        return None
    pad = _ANNO_PAD_MM
    return (min(q[0] for q in pts) - pad, min(q[1] for q in pts) - pad,
            max(q[0] for q in pts) + pad, max(q[1] for q in pts) + pad)


def frame_rect(sheet: dict[str, Any], margin: float = INNER_MARGIN_MM) -> Rect:
    sw = sheet.get("width", 420)
    sh = sheet.get("height", 297)
    return margin, margin, sw - margin, sh - margin


def _inside(r: Rect, frame: Rect) -> bool:
    return r[0] >= frame[0] and r[1] >= frame[1] and r[2] <= frame[2] and r[3] <= frame[3]


def any_outside(placements: dict[str, dict], annotations: list[dict],
                sheet: dict[str, Any], margin: float = INNER_MARGIN_MM) -> bool:
    """视图或标注是否超出图框内边界。"""
    frame = frame_rect(sheet, margin)
    for p in placements.values():
        r = view_rect(p)
        if r and not _inside(r, frame):
            return True
    for ann in annotations:
        r = annotation_rect(ann, placements)
        if r and not _inside(r, frame):
            return True
    return False


def is_overlong(placements: dict[str, dict], annotations: list[dict],
                sheet: dict[str, Any], margin: float = INNER_MARGIN_MM) -> bool:
    """触发判定:仅当视图/标注按原比例超出图框内边界时为 True。"""
    return any_outside(placements, annotations, sheet, margin)


def any_horizontal_outside(placements: dict[str, dict], annotations: list[dict],
                           sheet: dict[str, Any], margin: float = INNER_MARGIN_MM) -> bool:
    """视图或标注是否在 x 方向超出图框左右边界。"""
    frame = frame_rect(sheet, margin)
    for p in placements.values():
        r = view_rect(p)
        if r and (r[0] < frame[0] or r[2] > frame[2]):
            return True
    for ann in annotations:
        r = annotation_rect(ann, placements)
        if r and (r[0] < frame[0] or r[2] > frame[2]):
            return True
    return False


def apply_scale(placements: dict[str, dict], factor: float) -> None:
    """原地缩小所有视图,绕各自内容中心补偿位置(对齐前端 zoomViewAroundCenter)。

    原地修改使重绑结果里持有 placement 引用的 views 自动跟随,避免标注
    与视图 x/y/scale 不一致。
    """
    for p in placements.values():
        b = seg_bbox((p.get("segs") or []) + (p.get("hidden") or []))
        if not b:
            continue
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        old, new = p["scale"], p["scale"] * factor
        p["x"] = p["x"] + cx * (old - new)
        p["y"] = p["y"] + cy * (old - new)
        p["scale"] = new


def compute_fit_factor(placements: dict[str, dict], annotations: list[dict],
                       sheet: dict[str, Any], min_scale: float = MIN_SCALE
                       ) -> tuple[float, bool]:
    """返回 (最大可行缩小系数, 是否需要断裂)。

    系数只减不增且保证所有视图缩放后 scale >= min_scale。
    """
    scales = [p["scale"] for p in placements.values() if p.get("scale")]
    if not scales:
        return 1.0, False
    lo = min(1.0, min_scale / min(scales))
    hi = 1.0

    def feasible(f: float) -> bool:
        trial = {vid: dict(p) for vid, p in placements.items()}
        apply_scale(trial, f)
        return not any_outside(trial, annotations, sheet)

    if feasible(hi):
        return 1.0, False
    if not feasible(lo):
        return lo, True
    for _ in range(28):
        mid = (lo + hi) / 2
        if feasible(mid):
            lo = mid
        else:
            hi = mid
    return lo, False


def _table_obstacles(template_doc: dict[str, Any]) -> list[Rect]:
    out: list[Rect] = []
    for t in template_doc.get("tables") or []:
        x, y = t.get("x", 0), t.get("y", 0)
        out.append((x, y, x + sum(t.get("col_widths") or []),
                    y + sum(t.get("row_heights") or [])))
    return out


def _overlap(a: Rect, b: Rect, gap: float = _AVOID_GAP_MM) -> bool:
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0]
                or a[3] + gap <= b[1] or b[3] <= a[1] + gap)


def _union(*rects: Rect | None) -> Rect | None:
    rs = [r for r in rects if r]
    if not rs:
        return None
    return (min(r[0] for r in rs), min(r[1] for r in rs),
            max(r[2] for r in rs), max(r[3] for r in rs))


def _area(r: Rect | None) -> float:
    return 0.0 if not r else (r[2] - r[0]) * (r[3] - r[1])


def _find_free_spot(unit: Rect, frame: Rect, obstacles: list[Rect]) -> tuple | None:
    for step in (6, 12, 18, 24, 32, 40, 50, 60, 80, 100):
        for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step),
                       (step, step), (-step, -step), (step, -step), (-step, step)):
            cand = (unit[0] + dx, unit[1] + dy, unit[2] + dx, unit[3] + dy)
            if _inside(cand, frame) and not any(_overlap(cand, o) for o in obstacles):
                return dx, dy
    return None


def relocate(placements: dict[str, dict], annotations: list[dict],
             template_doc: dict[str, Any], sheet: dict[str, Any],
             margin: float = INNER_MARGIN_MM) -> None:
    """原地对缩放后仍越框或与其他元素重叠的视图做最小位移避让。"""
    frame = frame_rect(sheet, margin)
    obstacles = _table_obstacles(template_doc)
    placed: list[Rect] = []
    order = sorted(placements, key=lambda v: -_area(view_rect(placements[v])))
    for vid in order:
        p = placements[vid]
        r = view_rect(p)
        if not r:
            continue
        mine = [a for a in annotations
                if any(q.get("viewId") == vid for q in a.get("refs") or [])]
        unit = _union(r, *(annotation_rect(a, {vid: p}) for a in mine)) or r
        if not _inside(unit, frame) or any(_overlap(unit, o) for o in obstacles + placed):
            spot = _find_free_spot(unit, frame, obstacles + placed)
            if spot:
                dx, dy = spot
                p["x"] = p["x"] + dx
                p["y"] = p["y"] + dy
                unit = (unit[0] + dx, unit[1] + dy, unit[2] + dx, unit[3] + dy)
        placed.append(unit)
