# -*- coding: utf-8 -*-
"""标准断裂视图:沿气缸轴向截去中段、两端靠拢、画波浪断裂线。

被截断的长标注边额外保留一条 measure 代理边:几何端点为靠拢后的两端,
meta.mm_coords 保持 CAD 真值,使标注显示真实总长 D1/行程。渲染端统一
跳过 measure 边(它只供标注取端点),视图里看不到这条跨越断裂的直线。
"""
from __future__ import annotations

from typing import Any

_BRIDGE_RATIO = 0.06
_MAX_CUT_RATIO = 0.9

Seg = dict[str, Any]
IdxMap = dict[str, dict[int, int]]


def pick_long_views(placements: dict[str, dict]) -> list[str]:
    """选所有气缸长视图:缸轴(+Z)水平投影、宽度不小于高度的视图,按宽度降序。"""
    from drawing.dim.sheet_layout import seg_bbox
    from drawing.view_axes import axial_projection

    scored: list[tuple[float, str]] = []
    for vid, p in placements.items():
        src = p.get("source_view")
        try:
            ap = axial_projection(src) if src else None
        except ValueError:
            ap = None
        if ap is None or ap[0] != "x":
            continue
        b = seg_bbox((p.get("segs") or []) + (p.get("hidden") or []))
        if not b:
            continue
        w, h = b[2] - b[0], b[3] - b[1]
        if w > 0 and w >= h:
            scored.append((w, vid))
    return [vid for _, vid in sorted(scored, reverse=True)]


def cut_window(placement: dict, target_width: float | None = None
               ) -> tuple[float, float, float, float, float, float] | None:
    """按需计算断裂窗口,返回 (cs, ce, shift, ymin, ymax, width)。

    target_width 是图纸坐标下的目标横向宽度。只切掉超出它的部分,
    同一 target_width 作用于所有横向视图,断后彼此横向长度一致。
    """
    from drawing.dim.sheet_layout import seg_bbox

    b = seg_bbox((placement.get("segs") or []) + (placement.get("hidden") or []))
    if not b:
        return None
    xmin, ymin, xmax, ymax = b
    width = xmax - xmin
    if width < 80 or target_width is None:
        return None
    scale = float(placement.get("scale") or 1.0)
    if scale <= 0:
        return None
    local_target = target_width / scale
    if width <= local_target + 1e-6:
        return None
    bridge = max(6.0, width * _BRIDGE_RATIO)
    cut_len = min(width - local_target + bridge, width * _MAX_CUT_RATIO)
    shift = cut_len - bridge
    local_result = width - shift
    if shift <= 0 or local_result < local_target - 1e-6:
        return None
    center = (xmin + xmax) / 2
    cs, ce = center - cut_len / 2, center + cut_len / 2
    if cs <= xmin or ce >= xmax:
        return None
    return cs, ce, shift, ymin, ymax, width


def _shift_seg(seg: Seg, dx: float) -> Seg:
    out = dict(seg)
    st = seg.get("type")
    if st == "line":
        out["x1"] = seg["x1"] - dx
        out["x2"] = seg["x2"] - dx
    elif st == "polyline":
        out["points"] = [[p[0] - dx, p[1]] for p in seg.get("points") or []]
    elif st == "circle":
        out["cx"] = seg["cx"] - dx
    return out


def _lerp_y(seg: Seg, x: float) -> float:
    x1, y1, x2, y2 = seg["x1"], seg["y1"], seg["x2"], seg["y2"]
    if abs(x2 - x1) < 1e-9:
        return y1
    return y1 + (x - x1) / (x2 - x1) * (y2 - y1)


def _split_line(seg: Seg, cs: float, ce: float, shift: float) -> list[Seg]:
    lo, hi = sorted((seg["x1"], seg["x2"]))
    if hi <= cs:
        return [seg]
    if lo >= ce:
        return [_shift_seg(seg, shift)]
    meta = seg.get("meta")
    out: list[Seg] = []
    if lo < cs:
        out.append({"type": "line", "x1": seg["x1"], "y1": seg["y1"],
                    "x2": cs, "y2": _lerp_y(seg, cs), "meta": meta})
    if hi > ce:
        right = {"type": "line", "x1": ce, "y1": _lerp_y(seg, ce),
                 "x2": seg["x2"], "y2": seg["y2"], "meta": meta}
        out.append(_shift_seg(right, shift))
    return out


def _split_polyline(seg: Seg, cs: float, ce: float, shift: float) -> list[Seg]:
    pts = seg.get("points") or []
    left = [p for p in pts if p[0] <= cs]
    right = [[p[0] - shift, p[1]] for p in pts if p[0] >= ce]
    out: list[Seg] = []
    for group in (left, right):
        if len(group) >= 2:
            out.append({"type": "polyline", "points": group, "meta": seg.get("meta")})
    if not out:
        return [seg] if all(p[0] <= cs for p in pts) else []
    return out


def _split_circle(seg: Seg, cs: float, ce: float, shift: float) -> list[Seg]:
    cx = seg["cx"]
    if cx >= ce:
        return [_shift_seg(seg, shift)]
    if cx <= cs:
        return [seg]
    return [_shift_seg(seg, cs - cx)]


def split_seg(seg: Seg, cs: float, ce: float, shift: float) -> list[Seg]:
    st = seg.get("type")
    if st == "line":
        return _split_line(seg, cs, ce, shift)
    if st == "polyline":
        return _split_polyline(seg, cs, ce, shift)
    if st == "circle":
        return _split_circle(seg, cs, ce, shift)
    return [seg]


def spans_cut(seg: Seg, cs: float, ce: float) -> bool:
    """边是否横跨整个断裂窗口(总长边的特征),用于生成测量代理边。"""
    st = seg.get("type")
    if st == "line":
        lo, hi = sorted((seg["x1"], seg["x2"]))
    elif st == "polyline":
        xs = [p[0] for p in seg.get("points") or []]
        if not xs:
            return False
        lo, hi = min(xs), max(xs)
    else:
        return False
    return lo <= cs and hi >= ce and (hi - lo) > (ce - cs)


def make_measure_proxy(seg: Seg, cs: float, ce: float, shift: float) -> Seg:
    """几何为靠拢后两端连线,meta 保留 CAD 真值,供标注取真实长度。"""
    out = dict(seg)
    out["measure"] = True
    if seg.get("type") == "line":
        out["x1"] = seg["x1"]
        out["x2"] = seg["x2"] - shift
    elif seg.get("type") == "polyline":
        pts = seg.get("points") or []
        if pts:
            out["points"] = [[pts[0][0], pts[0][1]], [pts[-1][0] - shift, pts[-1][1]]]
    return out


def make_break_lines(cs: float, ce: float, shift: float,
                     ymin: float, ymax: float) -> list[Seg]:
    """两条波浪折线,画在靠拢后的断裂间隙内。"""
    gap = ce - cs - shift
    left_x = cs + gap * 0.3
    right_x = cs + gap * 0.7
    amp = max(1.0, min((ymax - ymin) * 0.03, 4.0))
    out: list[Seg] = []
    for base_x in (left_x, right_x):
        pts = []
        for i in range(13):
            y = ymin + (ymax - ymin) * i / 12
            x = base_x + (amp if i % 2 else -amp)
            pts.append([round(x, 3), round(y, 3)])
        out.append({"type": "polyline", "points": pts, "meta": {"break_line": True}})
    return out


def rebuild_view_edges(placement: dict[str, Seg], cs: float, ce: float,
                       shift: float, ymin: float, ymax: float
                       ) -> IdxMap:
    """截断可见边、靠拢右段、追加波浪线与代理边;返回旧→新下标映射。"""
    old = placement.get("segs") or []
    new: list[Seg] = []
    idx_map: dict[int, int] = {}
    proxies: dict[int, Seg] = {}
    for i, seg in enumerate(old):
        if spans_cut(seg, cs, ce):
            proxies[i] = make_measure_proxy(seg, cs, ce, shift)
        pieces = split_seg(seg, cs, ce, shift)
        kept = [p for p in pieces if p]
        if kept:
            idx_map[i] = len(new)
            new.extend(kept)
        else:
            # 完全落在断裂窗口内的边被裁掉。为引用它的标注保留一条
            # measure 代理边,既不渲染成乱线,也不会让 refs 越界悬空。
            proxies[i] = make_measure_proxy(seg, cs, ce, shift)
    break_start = len(new)
    new.extend(make_break_lines(cs, ce, shift, ymin, ymax))
    proxy_start = len(new)
    for i in sorted(proxies):
        idx_map[i] = len(new)
        new.append(proxies[i])
    placement["segs"] = new
    # 隐藏边同样要截断靠拢,否则右段隐藏线留在原位置会越框/错位。
    # 隐藏边不参与标注真值,不建 refs 映射。
    hidden_map: dict[int, int] = {}
    hidden_new: list[Seg] = []
    for i, seg in enumerate(placement.get("hidden") or []):
        pieces = [p for p in split_seg(seg, cs, ce, shift) if p]
        if pieces:
            hidden_map[i] = len(hidden_new)
            hidden_new.extend(pieces)
    placement["hidden"] = hidden_new
    placement["break_view"] = {"cut_start": cs, "cut_end": ce, "shift": shift,
                               "break_lines": [break_start, break_start + 1],
                               "proxy_start": proxy_start,
                               "hidden_idx_map": hidden_map}
    return idx_map
