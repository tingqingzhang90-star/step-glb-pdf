# -*- coding: utf-8 -*-
"""超长视图自适应编排:触发判定 → 统一缩小 → 避让 → 断裂。

只在标注模板出图链路的写盘前调用;正常型号直接 early-return,输出零改动。
断裂只由横向超框触发,与图纸比例无关。
"""
from __future__ import annotations

import logging
from typing import Any

from drawing.dim import break_view, sheet_layout
from drawing.dim.dim_bounds import clamp_dim_offset

logger = logging.getLogger(__name__)


def _bbox_scale(placement: dict[str, Any]) -> float:
    """投影归一化系数 bbox.scale,兼容 placement 里的 k 字段。"""
    return float((placement.get("bbox") or {}).get("scale")
                 or placement.get("k") or 0.0)


def drawing_ratio(placements: dict[str, dict]) -> float:
    """气缸长视图的图纸比例 = bbox.scale × view.scale;0 表示无法判定。"""
    vids = break_view.pick_long_views(placements)
    p = placements.get(vids[0]) if vids else None
    if p is None:
        return 0.0
    return _bbox_scale(p) * float(p.get("scale") or 1.0)


def _remap_refs(annotations: list[dict], idx_maps: dict[str, dict[int, int]],
                placements: dict[str, dict]) -> None:
    """断裂后把标注 refs/groupRefs 的下标映射到裁剪后边表。

    hiddenEdges 用独立下标空间,按 ref.type 选对应映射,避免串位。
    """
    for ann in annotations:
        for key in ("refs", "groupRefs"):
            for ref in ann.get(key) or []:
                vid = ref.get("viewId")
                idx = ref.get("idx")
                if not isinstance(idx, int):
                    continue
                if ref.get("type") == "hiddenEdges":
                    m = (placements.get(vid, {}).get("break_view") or {}).get(
                        "hidden_idx_map") or {}
                else:
                    m = idx_maps.get(vid) or {}
                if idx in m:
                    ref["idx"] = m[idx]


def _resync_rebound_segs(rebound: list[dict], idx_maps: dict[str, dict[int, int]]) -> None:
    """重绑结果的 segs 是独立副本,断裂后替换为靠拢后的代理边几何。"""
    for item in rebound:
        if item.get("status") == "unmatched":
            continue
        ref_map = item.get("ref_map") or []
        views = item.get("views") or []
        for j, (ref, target_seg) in enumerate(zip(ref_map, item.get("segs") or [])):
            if j >= len(views):
                break
            m = idx_maps.get(ref.get("viewId")) or {}
            new_idx = m.get(ref.get("idx"))
            if new_idx is None:
                continue
            placement = views[j]
            new_segs = placement.get("segs") or []
            if new_idx < len(new_segs):
                proxy = new_segs[new_idx]
                if proxy.get("measure"):
                    item["segs"][j] = proxy


def _clamp_dim_offsets(placements: dict[str, dict], annotations: list[dict],
                       rebound: list[dict], frame: tuple[float, float, float, float]
                       ) -> list[str]:
    """两份标注副本都拉回图框内,否则 PDF 与落盘源文件一个在纸内一个在纸外。"""
    clamped: list[str] = []
    for ann in annotations:
        if clamp_dim_offset(ann, placements, frame):
            clamped.append(ann.get("id") or "")
    for item in rebound:
        ann = item.get("annotation")
        if ann is not None:
            clamp_dim_offset(ann, placements, frame)
    return clamped


def _break_long_views(placements: dict[str, dict], rebound: list[dict],
                      annotations: list[dict], sheet: dict[str, Any],
                      margin: float) -> dict[str, dict[int, int]]:
    """对所有气缸长视图按需断裂,返回旧→新下标映射。"""
    inner = sheet_layout.frame_rect(sheet, margin)
    target_width = (inner[2] - inner[0]) * 0.95
    idx_maps: dict[str, dict[int, int]] = {}
    for vid in break_view.pick_long_views(placements):
        win = break_view.cut_window(placements[vid], target_width)
        if not win:
            continue
        cs, ce, shift, ymin, ymax, _w = win
        idx_maps[vid] = break_view.rebuild_view_edges(
            placements[vid], cs, ce, shift, ymin, ymax)
    if idx_maps:
        # 先用旧 idx 同步代理边进 rebound.segs,再改 refs idx;反序会查不到映射
        _resync_rebound_segs(rebound, idx_maps)
        _remap_refs(annotations, idx_maps, placements)
    return idx_maps


def adapt(placements: dict[str, dict], rebound: list[dict],
          annotations: list[dict], template_doc: dict[str, Any]) -> dict[str, Any]:
    """对超出图框的视图做自适应,原地修改 placements/rebound/annotations。

    断裂只由横向超框触发:先统一缩小 view.scale(只减不增),缩到下限仍
    横向超框时才对所有气缸长视图做断裂。正常型号 early-return 零改动。

    Returns: 报告 {changed, reason, clamped, factor, is_break, ratio}。
    """
    sheet = template_doc.get("sheet") or {}
    margin = sheet_layout.INNER_MARGIN_MM
    # annotation_rect 会为尺寸线外扩余量,clamp 要多留一圈避免误判越框
    frame = sheet_layout.frame_rect(sheet, margin + sheet_layout.ANNO_PAD_MM)
    clamped = _clamp_dim_offsets(placements, annotations, rebound, frame)

    if not sheet_layout.is_overlong(placements, annotations, sheet, margin):
        return {"changed": bool(clamped), "reason": "offset-clamped" if clamped else "normal",
                "clamped": clamped, "factor": 1.0,
                "is_break": False, "ratio": round(drawing_ratio(placements), 4)}

    factor, frame_exhausted = sheet_layout.compute_fit_factor(
        placements, annotations, sheet, sheet_layout.MIN_SCALE)
    sheet_layout.apply_scale(placements, factor)

    # 竖向超框继续靠缩放/避让处理,只有横向仍超框才断裂
    need_break = frame_exhausted and sheet_layout.any_horizontal_outside(
        placements, annotations, sheet, margin)
    idx_maps = _break_long_views(placements, rebound, annotations, sheet, margin) \
        if need_break else {}

    sheet_layout.relocate(placements, annotations, template_doc, sheet, margin)

    ratio_after = drawing_ratio(placements)
    logger.info("overlong_fit model=%s factor=%.3f break=%s ratio=%.4f",
                template_doc.get("model_id", ""), factor, bool(idx_maps), ratio_after)
    return {"changed": True, "reason": "overlong", "clamped": clamped,
            "factor": round(factor, 4), "is_break": bool(idx_maps),
            "ratio": round(ratio_after, 4)}
