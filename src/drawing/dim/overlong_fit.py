# -*- coding: utf-8 -*-
"""超长视图自适应编排:触发判定 → 统一缩小 → 避让 → 断裂。

只在标注模板出图链路的写盘前调用;正常型号直接 early-return,输出零改动。
"""
from __future__ import annotations

import logging
from typing import Any

from drawing.dim import break_view, sheet_layout

logger = logging.getLogger(__name__)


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


def adapt(placements: dict[str, dict], rebound: list[dict],
          annotations: list[dict], template_doc: dict[str, Any]) -> dict[str, Any]:
    """对超长视图做自适应处理,原地修改 placements/rebound/annotations。

    Returns: 结构化报告 {changed, reason, factor, is_break}。
    """
    sheet = template_doc.get("sheet") or {}
    margin = sheet_layout.INNER_MARGIN_MM
    if not sheet_layout.is_overlong(placements, annotations, sheet, margin):
        return {"changed": False, "reason": "within_frame", "factor": 1.0,
                "is_break": False}

    factor, need_break = sheet_layout.compute_fit_factor(
        placements, annotations, sheet, sheet_layout.MIN_SCALE)
    sheet_layout.apply_scale(placements, factor)

    idx_maps: dict[str, dict[int, int]] = {}
    if need_break:
        vid = break_view.pick_long_view(placements)
        if vid:
            win = break_view.cut_window(placements[vid])
            if win:
                cs, ce, shift, ymin, ymax, _w = win
                idx_maps[vid] = break_view.rebuild_view_edges(
                    placements[vid], cs, ce, shift, ymin, ymax)
                # 顺序关键:annotations 的 refs 与 rebound 的 ref_map 是同一批
                # dict(共享引用)。先用旧 idx 把代理边同步进 rebound.segs,
                # 再改 refs idx;反序会让 resync 查不到旧映射而跳过,
                # 模板 PDF 标注就仍画在断裂前的超长位置。
                _resync_rebound_segs(rebound, idx_maps)
                _remap_refs(annotations, idx_maps, placements)

    sheet_layout.relocate(placements, annotations, template_doc, sheet, margin)

    model_code = template_doc.get("model_id", "")
    logger.info("overlong_fit model=%s factor=%.3f break=%s",
                model_code, factor, bool(idx_maps))
    return {"changed": True, "reason": "overlong", "factor": round(factor, 4),
            "is_break": bool(idx_maps)}
