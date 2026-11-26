# -*- coding: utf-8 -*-
"""对齐组识别、布局冲突检测与整组重排。

模板 JSON 不保存"对齐关系"字段:前端编辑器按 source_view 分组、把视图
内容中心吸附到同一坐标,落盘只留绝对 x/y/scale/contentBBox。本模块把
这份关系恢复出来,让重排以组为单位,避免逐视图避让破坏对齐。
"""
from __future__ import annotations

from itertools import combinations
from typing import Any

from drawing.dim import sheet_layout as sl

# 与前端 viewGeometry.js:4-11 的吸附分组一致
_X_CENTER_SOURCES = frozenset({"front", "back", "top", "bottom", "left", "right", "left_top"})
_Y_CENTER_SOURCES = frozenset({"front", "back", "left", "right"})
_CENTER_TOL_MM = 2.0

Rect = tuple[float, float, float, float]


def content_center(view: dict[str, Any]) -> tuple[float, float]:
    """模板视图的内容中心(图纸 mm),与前端 getViewCenterInSheet 同口径。"""
    cb = view.get("contentBBox") or {}
    s = float(view.get("scale") or 1.0)
    return (float(view.get("x") or 0)
            + (float(cb.get("x") or 0) + float(cb.get("width") or 0) / 2) * s,
            float(view.get("y") or 0)
            + (float(cb.get("y") or 0) + float(cb.get("height") or 0) / 2) * s)


def detect_align_groups(template_doc: dict[str, Any]) -> list[list[str]]:
    """按 source_view 分组 + 中心坐标双重确认,返回互相连通的对齐组。"""
    views = [v for v in template_doc.get("views") or [] if v.get("id")]
    centers = {v["id"]: content_center(v) for v in views}
    sources = {v["id"]: v.get("source_view") for v in views}
    parent = {v["id"]: v["id"] for v in views}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in combinations(parent, 2):
        na, nb = sources[a], sources[b]
        if not na or not nb:
            continue
        ca, cb = centers[a], centers[b]
        x_aligned = (na in _X_CENTER_SOURCES and nb in _X_CENTER_SOURCES
                     and abs(ca[0] - cb[0]) <= _CENTER_TOL_MM)
        y_aligned = (na in _Y_CENTER_SOURCES and nb in _Y_CENTER_SOURCES
                     and abs(ca[1] - cb[1]) <= _CENTER_TOL_MM)
        if x_aligned or y_aligned:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

    groups: dict[str, list[str]] = {}
    for vid in parent:
        groups.setdefault(find(vid), []).append(vid)
    return [sorted(v) for v in groups.values() if len(v) > 1]


def unit_rect(vid: str, placements: dict[str, dict],
              annotations: list[dict]) -> Rect | None:
    """视图矩形与其全部标注(含 groupRefs)的并集。"""
    p = placements.get(vid)
    if not p:
        return None
    r = sl.view_rect(p)
    if not r:
        return None
    mine = [a for a in annotations
            if any(q.get("viewId") == vid
                   for q in list(a.get("refs") or []) + list(a.get("groupRefs") or []))]
    return sl._union(r, *(sl.annotation_rect(a, {vid: p}) for a in mine)) or r


def all_units(placements: dict[str, dict], annotations: list[dict]
              ) -> dict[str, Rect | None]:
    return {vid: unit_rect(vid, placements, annotations) for vid in placements}


def conflicts(placements: dict[str, dict], annotations: list[dict],
              template_doc: dict[str, Any], sheet: dict[str, Any],
              margin: float = sl.INNER_MARGIN_MM) -> list[str]:
    """一次列出越框、压表格、视图间重叠三类冲突。"""
    frame = sl.frame_rect(sheet, margin)
    tables = sl._table_obstacles(template_doc)
    units = all_units(placements, annotations)
    issues: list[str] = []
    for vid, r in units.items():
        if not r:
            continue
        if not sl._inside(r, frame):
            issues.append(f"out-of-frame:{vid}")
        if any(sl._overlap(r, t) for t in tables):
            issues.append(f"table-overlap:{vid}")
    for a, b in combinations(units, 2):
        ra, rb = units[a], units[b]
        if ra and rb and sl._overlap(ra, rb):
            issues.append(f"view-overlap:{a}:{b}")
    return issues


def _group_rect(group: list[str], units: dict[str, Rect | None]) -> Rect | None:
    return sl._union(*(units.get(vid) for vid in group))


def _find_group_spot(unit: Rect, frame: Rect, obstacles: list[Rect]) -> tuple[float, float] | None:
    """整组位移搜索:先小步上下、再左右,范围比逐视图避让更大。"""
    for step in (6, 12, 18, 24, 32, 40, 50, 60, 80, 100, 140, 180, 240):
        for dx, dy in ((0, -step), (0, step), (-step, 0), (step, 0),
                       (-step, -step), (step, -step), (-step, step), (step, step)):
            cand = (unit[0] + dx, unit[1] + dy, unit[2] + dx, unit[3] + dy)
            if sl._inside(cand, frame) and not any(sl._overlap(cand, o) for o in obstacles):
                return dx, dy
    return None


def relocate_groups(placements: dict[str, dict], annotations: list[dict],
                    template_doc: dict[str, Any], sheet: dict[str, Any],
                    groups: list[list[str]], margin: float = sl.INNER_MARGIN_MM
                    ) -> dict[str, tuple[float, float]]:
    """整组平移避让,返回每个视图的实际位移;保持组内对齐关系不变。"""
    frame = sl.frame_rect(sheet, margin)
    obstacles = sl._table_obstacles(template_doc)
    units = all_units(placements, annotations)
    covered: set[str] = set()
    moves: dict[str, tuple[float, float]] = {}
    ordered = sorted(groups, key=lambda g: -sl._area(_group_rect(g, units)) or 0)
    for group in ordered:
        gu = _group_rect(group, units)
        if not gu:
            continue
        placed = [u for vid, u in units.items()
                  if vid not in group and vid not in covered and u]
        if sl._inside(gu, frame) and not any(sl._overlap(gu, o) for o in obstacles + placed):
            covered.update(group)
            continue
        spot = _find_group_spot(gu, frame, obstacles + placed)
        if spot:
            dx, dy = spot
            for vid in group:
                p = placements.get(vid)
                if not p:
                    continue
                p["x"] += dx
                p["y"] += dy
                moves[vid] = (dx, dy)
            gu = (gu[0] + dx, gu[1] + dy, gu[2] + dx, gu[3] + dy)
        covered.update(group)
    return moves
