# -*- coding: utf-8 -*-
"""超长视图自适应编排:触发判定 → 统一缩小 → 避让 → 断裂。

只在标注模板出图链路的写盘前调用;正常型号直接 early-return,输出零改动。
"""
from __future__ import annotations

import logging
from typing import Any

from drawing.dim import break_view, sheet_layout
from drawing.dim.dim_bounds import clamp_dim_offset

logger = logging.getLogger(__name__)

# 图纸比例下限 = bbox.scale(mm→px) × view.scale(px→mm)。低于此值说明零件
# 相对图纸被压得太小、细节看不清,对气缸长视图做断裂缩略。CAD 整机图常用 1:10。
BREAK_RATIO = 0.1


def _bbox_scale(placement: dict[str, Any]) -> float:
    """投影归一化系数 bbox.scale,兼容 placement 里的 k 字段。"""
    return float((placement.get("bbox") or {}).get("scale")
                 or placement.get("k") or 0.0)


def drawing_ratio(placements: dict[str, dict]) -> float:
    """气缸长视图的图纸比例 = bbox.scale × view.scale;0 表示无法判定。"""
    vid = break_view.pick_long_view(placements)
    p = placements.get(vid) if vid else None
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


def adapt(placements: dict[str, dict], rebound: list[dict],
          annotations: list[dict], template_doc: dict[str, Any],
          break_ratio: float = BREAK_RATIO) -> dict[str, Any]:
    """对超长/过小比例视图做自适应,原地修改 placements/rebound/annotations。

    两道判据:①视图+标注超出图框 → 统一缩小 view.scale(只减不增);
    ②图纸比例 bbox.scale × view.scale 低于 break_ratio(默认 0.1,即 1:10)
    → 对气缸长视图做断裂缩略。正常型号直接 early-return 零改动。

    Returns: 报告 {changed, reason, factor, is_break, ratio}。
    """
    sheet = template_doc.get("sheet") or {}
    margin = sheet_layout.INNER_MARGIN_MM
    # annotation_rect 还会给尺寸线外扩文字余量,clamp 要多留这一圈,
    # 否则夹到图框边的标注立刻被判越框,把整张图误触发缩放/断裂。
    frame = sheet_layout.frame_rect(sheet, margin + sheet_layout.ANNO_PAD_MM)
    # offset 是图纸长度,缩放视图救不回跑出图框的尺寸线;先就地约束。
    # rebound.annotation 与 annotations 是两份浅拷贝,都要改,否则 PDF 与落盘
    # 源文件一个在纸内一个在纸外。
    clamped: list[str] = []
    for ann in annotations:
        if clamp_dim_offset(ann, placements, frame):
            clamped.append(ann.get("id") or "")
    for item in rebound:
        ann = item.get("annotation")
        if ann is not None:
            clamp_dim_offset(ann, placements, frame)

    ratio_before = drawing_ratio(placements)
    overlong = sheet_layout.is_overlong(placements, annotations, sheet, margin)
    small_ratio = 0.0 < ratio_before < break_ratio
    if not overlong and not small_ratio:
        return {"changed": bool(clamped), "reason": "offset-clamped" if clamped else "normal",
                "clamped": clamped, "factor": 1.0,
                "is_break": False, "ratio": round(ratio_before, 4)}

    factor, frame_exhausted = sheet_layout.compute_fit_factor(
        placements, annotations, sheet, sheet_layout.MIN_SCALE)
    sheet_layout.apply_scale(placements, factor)

    # 缩小后 view.scale 变小会连带拉低图纸比例,必须重算再判是否断裂
    ratio_after = drawing_ratio(placements)
    need_break = frame_exhausted or (0.0 < ratio_after < break_ratio)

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
    logger.info("overlong_fit model=%s factor=%.3f break=%s ratio=%.4f",
                model_code, factor, bool(idx_maps), ratio_after)
    return {"changed": True, "reason": "overlong" if overlong else "small_ratio",
            "clamped": clamped, "factor": round(factor, 4), "is_break": bool(idx_maps),
            "ratio": round(ratio_after, 4)}
