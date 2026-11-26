# -*- coding: utf-8 -*-
"""超长视图自适应编排:冲突检测 → 断裂 → 整组避让。

只在标注模板出图链路的写盘前调用;无冲突时 early-return 零改动。
view.scale 由模板固定、前端查看时不改;图纸比例下限在投影阶段约束
bbox.scale,气缸变长带来的越框/重叠/压表格统一靠断裂与整组平移解决。
"""
from __future__ import annotations

import logging
from typing import Any

from drawing.dim import break_view, layout_groups, sheet_layout
from drawing.dim.dim_bounds import clamp_dim_offset, spread_vertical_dims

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
                      annotations: list[dict], template_doc: dict[str, Any],
                      margin: float) -> dict[str, dict[int, int]]:
    """断裂长视图回基准模板宽度,补偿 x 使中心不变,恢复模板对齐。

    气缸拉长只让视图局部 bbox 变宽,view.x 未随之调整,导致两端撑出图框。
    基准模板的 contentBBox.width 就是该视图在图纸上的正常长度,断裂到
    这个宽度即可让视图回到基准位置,同时解决越框/重叠/压表格。
    """
    sheet = template_doc.get("sheet") or {}
    inner = sheet_layout.frame_rect(sheet, margin)
    max_sheet_width = (inner[2] - inner[0]) * 0.95
    base_widths = {}
    for v in template_doc.get("views") or []:
        cb = v.get("contentBBox") or {}
        w = float(cb.get("width") or 0)
        if w > 0:
            base_widths[v.get("id")] = w

    idx_maps: dict[str, dict[int, int]] = {}
    for vid in break_view.pick_long_views(placements):
        p = placements[vid]
        scale = float(p.get("scale") or 1.0)
        base_w = base_widths.get(vid)
        target_width = base_w * scale if base_w else max_sheet_width
        win = break_view.cut_window(p, min(target_width, max_sheet_width))
        if not win:
            continue
        cs, ce, shift, ymin, ymax, _w = win
        idx_maps[vid] = break_view.rebuild_view_edges(
            p, cs, ce, shift, ymin, ymax)
        # 断裂使内容中心左移 shift/2(局部坐标),补回图纸坐标保持对齐
        p["x"] += shift * scale / 2
    if idx_maps:
        # 先用旧 idx 同步代理边进 rebound.segs,再改 refs idx;反序会查不到映射
        _resync_rebound_segs(rebound, idx_maps)
        _remap_refs(annotations, idx_maps, placements)
    return idx_maps


def _all_groups(placements: dict[str, dict], template_doc: dict[str, Any]
                ) -> list[list[str]]:
    """对齐组 + 未归组的单视图,保证每个视图都被整组逻辑覆盖。"""
    groups = layout_groups.detect_align_groups(template_doc)
    grouped = {vid for g in groups for vid in g}
    return groups + [[vid] for vid in placements if vid not in grouped]


def adapt(placements: dict[str, dict], rebound: list[dict],
          annotations: list[dict], template_doc: dict[str, Any]) -> dict[str, Any]:
    """检测越框/重叠/压表格冲突,靠断裂 + 整组平移消除,保持模板对齐关系。

    view.scale 固定不变;无冲突时 early-return 零改动。

    Returns: 报告 {changed, reason, clamped, factor, is_break, ratio, conflicts}。
    """
    sheet = template_doc.get("sheet") or {}
    margin = sheet_layout.INNER_MARGIN_MM
    # annotation_rect 会为尺寸线外扩余量,clamp 要多留一圈避免误判越框
    frame = sheet_layout.frame_rect(sheet, margin + sheet_layout.ANNO_PAD_MM)
    clamped = _clamp_dim_offsets(placements, annotations, rebound, frame)

    issues = layout_groups.conflicts(placements, annotations, template_doc, sheet, margin)
    if not issues:
        return {"changed": bool(clamped), "reason": "offset-clamped" if clamped else "normal",
                "clamped": clamped, "factor": 1.0, "is_break": False,
                "conflicts": [], "ratio": round(drawing_ratio(placements), 4)}

    idx_maps = _break_long_views(placements, rebound, annotations, template_doc, margin)
    # 断裂压缩后竖直标注的 x 挤到一起,按尺寸线间距错开;同步到 rebound 副本
    if idx_maps:
        spread = spread_vertical_dims(annotations, placements, frame)
        if spread:
            offsets = {str(a.get("id")): a.get("offset") for a in annotations
                       if a.get("id") in spread}
            for item in rebound:
                ann = item.get("annotation")
                if ann is not None and ann.get("id") in offsets:
                    ann["offset"] = offsets[ann["id"]]
    layout_groups.relocate_groups(placements, annotations, template_doc, sheet,
                                  _all_groups(placements, template_doc), margin)
    # 最终 clamp 必须最后:避让改了 offset、relocate 改了 view.x/y,两者都会
    # 改变尺寸线绝对位置,提前 clamp 的结果会失效。处理顺序锁定为:
    # 缩放(重绑时) → 断裂 → 避让 → 整组平移 → clamp。
    clamped += [c for c in _clamp_dim_offsets(placements, annotations,
                                              rebound, frame) if c not in clamped]
    remaining = layout_groups.conflicts(placements, annotations, template_doc, sheet, margin)
    if remaining:
        logger.warning("overlong_fit model=%s unresolved=%s",
                       template_doc.get("model_id", ""), remaining)

    ratio_after = drawing_ratio(placements)
    logger.info("overlong_fit model=%s break=%s ratio=%.4f",
                template_doc.get("model_id", ""), bool(idx_maps), ratio_after)
    return {"changed": True, "reason": "layout-conflicts", "clamped": clamped,
            "factor": 1.0, "is_break": bool(idx_maps),
            "conflicts": remaining, "ratio": round(ratio_after, 4)}
