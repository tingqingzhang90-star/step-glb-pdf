# -*- coding: utf-8 -*-
"""标注尺寸线的图纸坐标与 offset 边界约束

与前端 buildLinearSingle/Parallel/CenterGeometry 同源。引用边端点在纸内
不代表尺寸线也在纸内 —— offset 是图纸坐标下的长度,会把尺寸线推到图框外。
"""
from __future__ import annotations

import math
from typing import Any

Rect = tuple[float, float, float, float]


def _ref_segments(ann: dict[str, Any], placements: dict[str, dict]) -> list[tuple]:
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


def _sheet_points(seg: dict[str, Any], p: dict[str, dict]) -> list[tuple]:
    ends = _seg_endpoints(seg)
    if not ends:
        return []
    s, ox, oy = p["scale"], p["x"], p["y"]
    return [(ox + ends[0][0] * s, oy + ends[0][1] * s),
            (ox + ends[1][0] * s, oy + ends[1][1] * s)]


def dim_line_basis(ann: dict[str, Any],
                   placements: dict[str, dict]) -> tuple[tuple, tuple, tuple] | None:
    """尺寸线的 (起点, offset方向, 跨度向量),图纸坐标。"""
    pairs = _ref_segments(ann, placements)
    if not pairs:
        return None
    seg1, p1 = pairs[0]
    points = _sheet_points(seg1, p1)
    if len(points) < 2:
        return None
    dx, dy = points[1][0] - points[0][0], points[1][1] - points[0][1]
    n = math.hypot(dx, dy)
    if n < 0.5:
        return None
    unit = (dx / n, dy / n)
    perp = (-unit[1], unit[0])
    mode = ann.get("mode") or "single"

    if mode in ("parallel", "circle-edge") and len(pairs) >= 2:
        seg2, p2 = pairs[1]
        q = _sheet_points(seg2, p2)
        if len(q) < 2:
            return None
        m1 = ((points[0][0] + points[1][0]) / 2,
              (points[0][1] + points[1][1]) / 2)
        m2 = ((q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2)
        dist = (m2[0] - m1[0]) * perp[0] + (m2[1] - m1[1]) * perp[1]
        normal = perp if dist >= 0 else (-perp[0], -perp[1])
        dist = abs(dist)
        if dist < 0.5:
            return None
        mid = ((m1[0] + m2[0]) / 2, (m1[1] + m2[1]) / 2)
        start = (mid[0] - normal[0] * dist / 2, mid[1] - normal[1] * dist / 2)
        return start, unit, (normal[0] * dist, normal[1] * dist)

    if mode == "center" and len(pairs) >= 2:
        seg2, p2 = pairs[1]
        q = _sheet_points(seg2, p2)
        if not q:
            return None
        c1, c2 = points[0], q[0]
        vx, vy = c2[0] - c1[0], c2[1] - c1[1]
        vn = math.hypot(vx, vy)
        if vn < 0.5:
            return None
        u2 = (vx / vn, vy / vn)
        return c1, (-u2[1], u2[0]), (vx, vy)

    return points[0], perp, (points[1][0] - points[0][0],
                             points[1][1] - points[0][1])


def dim_line_points(ann: dict[str, Any], placements: dict[str, dict]) -> list[tuple]:
    """标注尺寸线两端在图纸坐标下的位置;无法确定时返回空列表。"""
    basis = dim_line_basis(ann, placements)
    if not basis:
        return []
    start, direction, span = basis
    off = float(ann.get("offset") or 0)
    base = (start[0] + direction[0] * off, start[1] + direction[1] * off)
    return [base, (base[0] + span[0], base[1] + span[1])]


def spread_vertical_dims(annotations: list[dict[str, Any]],
                         placements: dict[str, dict], frame: Rect,
                         min_gap: float | None = None) -> list[str]:
    """竖直标注断裂后按 x 错开,避免尺寸线/文字挤压重叠。

    断裂把缸体中段压缩,竖直标注(尺寸线竖直、沿水平方向排列)的 x 随
    引用边端点一起挤到一起。按尺寸线 x 排序,逐个把过近的标注沿其
    offset 方向推开,保证相邻间距不小于 min_gap,同时不超出图框。
    返回被修改的标注 id。
    """
    from drawing.dim.dim_style import dim_arrow_len_px, dim_text_font_mm, PX2MM

    if min_gap is None:
        # 竖直标注水平方向要容纳文字宽度(≈字号)+两侧箭头,再留一点间隙
        min_gap = dim_text_font_mm() + 2 * dim_arrow_len_px() * PX2MM + 2.0

    items: list[tuple[float, dict, float, tuple, tuple]] = []
    for ann in annotations:
        if ann.get("type") != "linear" or ann.get("mode") == "motor-envelope":
            continue
        basis = dim_line_basis(ann, placements)
        if not basis:
            continue
        start, direction, _span = basis
        if abs(direction[0]) < 0.9:
            continue
        off = float(ann.get("offset") or 0)
        x = start[0] + direction[0] * off
        items.append((x, ann, direction[0], start, direction))

    items.sort(key=lambda t: t[0])
    changed: list[str] = []
    prev_x = None
    for x, ann, dir_x, start, direction in items:
        target_x = x if prev_x is None else max(x, prev_x + min_gap)
        # 不越过图框右侧:给文字留半宽余量
        target_x = min(target_x, frame[2] - min_gap / 2)
        if abs(target_x - x) > 1e-6 and abs(dir_x) > 1e-9:
            ann["offset"] = float(ann.get("offset") or 0) + (target_x - x) / dir_x
            changed.append(str(ann.get("id") or ""))
        prev_x = target_x
    return changed


def clamp_dim_offset(ann: dict[str, Any], placements: dict[str, dict],
                     frame: Rect) -> bool:
    """把越出图框的线性标注 offset 拉回边界内,返回是否修改。

    尺寸线两端必须同时落在 frame 内;按两个坐标轴分别求 offset 可行区间,
    再取交集。offset 无法修正(方向分量为零且已越界)时返回 False。
    """
    if ann.get("type") != "linear" or ann.get("mode") == "motor-envelope":
        return False
    basis = dim_line_basis(ann, placements)
    if not basis:
        return False
    start, direction, span = basis
    lo, hi = -float("inf"), float("inf")
    for axis in (0, 1):
        f0, f1 = frame[axis], frame[axis + 2]
        for extra in (0.0, span[axis]):
            if abs(direction[axis]) < 1e-9:
                fixed = start[axis] + extra
                if fixed < f0 - 1e-6 or fixed > f1 + 1e-6:
                    return False
                continue
            a = (f0 - start[axis] - extra) / direction[axis]
            b = (f1 - start[axis] - extra) / direction[axis]
            lo = max(lo, min(a, b))
            hi = min(hi, max(a, b))
    if lo > hi:
        return False
    off = float(ann.get("offset") or 0)
    clamped = min(max(off, lo), hi)
    if abs(clamped - off) < 1e-6:
        return False
    ann["offset"] = clamped
    return True
