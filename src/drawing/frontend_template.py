# -*- coding: utf-8 -*-
"""前端实例模板装载与基准边线还原

模板 refs 只记 {viewId, idx, type}(边线数组下标),必须按模板自身保存的
views[].edges 还原边线对象。不能重新投影基准型号:投影管线、算法、离散
精度任一变化都会增减边线,哪怕只多一条,后续所有下标都会错位,标注就会
绑到完全无关的几何上。
"""
import json
import os

from core import drawing_engine
from core.rebuild_assembly import normalize_model_code, model_code_candidates


def load_frontend_template(path):
    """读取前端保存的实例模板 JSON"""
    with open(path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if not doc.get("model_id"):
        raise ValueError(f"模板缺少 model_id: {path}")
    if not doc.get("views"):
        raise ValueError(f"模板无视图: {path}")
    return doc


def template_identity(model_id):
    """模板身份 = 型号前三段,同身份共用一份模板(忽略 YRJ 品牌前缀)"""
    return "-".join(normalize_model_code(model_id).split("-")[:3])


def find_model_shape(out_dir, model_code):
    """模型形状文件(优先 STEP,回退 BRep 缓存),兼容带/不带 YRJ 前缀的目录名"""
    for code in model_code_candidates(model_code):
        model_dir = os.path.join(out_dir, code)
        for name in ("assembly.step", "assembly.brep"):
            p = os.path.join(model_dir, name)
            if os.path.isfile(p):
                return p
    raise FileNotFoundError(f"未找到模型文件: {model_code}/assembly.step|brep")


def template_view_names(template_doc):
    """模板实际用到的标准视图名(去重保序)

    基准型号与目标型号必须共用这个集合:视图子集会决定 uniform_scale,
    两边用同一子集才能保证缩放基准一致(否则标注重绑会整体错位)。
    """
    names = []
    for v in template_doc.get("views", []):
        src = v.get("source_view")
        if src and src not in names:
            names.append(src)
    if not names:
        raise ValueError("模板没有任何视图,无法出图")
    return names


def template_base_views(template_doc):
    """从模板自身取出标注制作时的边线语境

    refs 的下标是相对模板 views[].edges 的,只有这些边线才是标注当时的
    真实引用。重新投影得到的边线数量/顺序会随管线版本漂移,不能替代。
    """
    views = {}
    for v in template_doc.get("views", []):
        views[v["id"]] = {
            "source_view": v.get("source_view"),
            "edges": v.get("edges") or [],
            "hidden_edges": v.get("hidden_edges") or [],
            "bbox": v.get("bbox") or {},
        }
    return views


def resolve_base_views(template_doc, out_dir, view_names=None, parallel=True):
    """重新投影 model_id 生成调色板,仅供调试比对

    不能用于还原模板标注引用 —— 重新投影的边线可能因管线变化而增删,
    与模板保存的下标不再对应。出图请使用 template_base_views。

    Args:
        view_names: 只投影这些视图,None 表示按模板视图集自动推导。
            出图时只需模板用到的那几个,不必生成全部 9+3 个。
        parallel: 视图间是否用进程池并行投影。嵌套进程池的 spawn 开销
            (~2s,各 worker 导入 pythonOCC)远小于 3 视图串行投影耗时
            (实测 13s → 6.6s),默认开启;单视图自动退化为串行。

    Returns:
        dict: view_id -> {"source_view", "edges", "hidden_edges", "bbox"}
    """
    if view_names is None:
        view_names = template_view_names(template_doc)
    shape_path = find_model_shape(out_dir, template_doc["model_id"])
    palette = drawing_engine.generate_all_standard_views(
        shape_path, view_names=view_names, parallel=parallel)
    views = {}
    for v in template_doc["views"]:
        src = v.get("source_view")
        pv = palette.get("views", {}).get(src)
        if not pv:
            raise ValueError(f"基准型号不支持视图: {src}")
        views[v["id"]] = {
            "source_view": src,
            "edges": pv.get("edges", []),
            "hidden_edges": pv.get("hidden_edges", []),
            "bbox": pv.get("bbox", {}),
        }
    return views


def _resolve_ref(ref, base_views):
    """单个引用 → {"ref", "view", "seg"} 或 {"ref", "error"}"""
    entry = {"ref": ref}
    view = base_views.get(ref.get("viewId"))
    if view is None:
        entry["error"] = f"视图不存在: {ref.get('viewId')}"
        return entry
    segs = (view["hidden_edges"] if ref.get("type") == "hiddenEdges"
            else view["edges"])
    idx = ref.get("idx")
    if not isinstance(idx, int) or not (0 <= idx < len(segs)):
        entry["error"] = f"基准边线下标越界: idx={idx}"
        return entry
    entry["view"] = view
    entry["seg"] = segs[idx]
    return entry


def resolve_base_refs(template_doc, base_views):
    """还原每条标注引用的基准边线(下标 → 边线对象)

    Returns:
        list: 每项 {"dim", "refs": [...], "group_refs": [...]}
        group_refs 是孔组引用(分度圆直径标注的 groupRefs),与 refs 同构
    """
    resolved = []
    for ann in template_doc.get("annotations", []):
        item = {"dim": ann, "refs": [], "group_refs": []}
        for ref in ann.get("refs", []):
            item["refs"].append(_resolve_ref(ref, base_views))
        for ref in ann.get("groupRefs") or []:
            item["group_refs"].append(_resolve_ref(ref, base_views))
        resolved.append(item)
    return resolved
