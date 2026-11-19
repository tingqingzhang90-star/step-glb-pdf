# -*- coding: utf-8 -*-
"""装配构建完成后自动出图(若该系列有已保存模板)。

由 task_pool 的 autogen-drawing 任务在独立 worker 中调用。纯 filesystem
逻辑:模板判定 + spec 派生 + 模板重绑,不依赖 Flask 请求上下文,不嵌套任务池。

判定口径与小程序 /api/render-drawing 完全一致:模板身份 = 型号前三段,
find_template 优先人工指定、否则标注最多的一份;无模板静默跳过。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from core import rebuild_assembly as rb
from web import common

SOURCE_NAME = "drawing_source.json"
DEFAULTS_FILENAME = "identity_defaults.json"


def template_identity(model_id: str) -> str:
    return "-".join(rb.normalize_model_code(model_id).split("-")[:3])


def _search_dir() -> str:
    return common.TEMPLATES_DIR


def _defaults_path() -> str:
    return os.path.join(os.path.dirname(_search_dir()), DEFAULTS_FILENAME)


def find_template(model_id: str) -> tuple[str | None, dict | None]:
    """按型号身份找模板:(template_id, doc);无匹配返回 (None, None)。"""
    identity = template_identity(model_id)
    if not identity:
        return None, None
    items: list[dict] = []
    tdir = _search_dir()
    if os.path.isdir(tdir):
        for name in sorted(os.listdir(tdir)):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(tdir, name), "r", encoding="utf-8") as f:
                    doc = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            items.append({
                "template_id": doc.get("model_id") or name[:-5],
                "identity": doc.get("template_identity") or template_identity(
                    doc.get("model_id", "")),
                "view_count": len(doc.get("views") or []),
                "annotation_count": len(doc.get("annotations") or []),
                "doc": doc,
            })
    try:
        with open(_defaults_path(), "r", encoding="utf-8") as f:
            defaults = json.load(f)
    except (OSError, json.JSONDecodeError):
        defaults = {}
    chosen = defaults.get(identity) if isinstance(defaults, dict) else None
    if chosen:
        for item in items:
            if item["template_id"] == chosen:
                return item["template_id"], item["doc"]
    best = None
    for item in items:
        if item["identity"] != identity:
            continue
        score = item["annotation_count"] * 100 + item["view_count"]
        if best is None or score > best[0]:
            best = (score, item["template_id"], item["doc"])
    return (best[1], best[2]) if best else (None, None)


def build_spec(model_id: str, payload: dict | None) -> dict:
    """从构建参数派生最小 spec,交给 apply_spec 回填标题栏/参数表。

    几何必填项(型号/行程/D1/安装方式/电机品牌)由 apply_spec 自己从
    model_id + 系列配置派生;这里补上 it 需要的 motor 与 stroke,以及构建
    请求里若有带上的电机功率/导程等增强字段。
    """
    payload = payload or {}
    spec: dict[str, Any] = {}
    stroke_payload = payload.get("stroke")
    if stroke_payload not in (None, ""):
        spec["stroke"] = stroke_payload
    else:
        m = re.search(r"L(\d+)", rb.normalize_model_code(model_id))
        if m:
            spec["stroke"] = int(m.group(1))
    motor = payload.get("motor")
    if motor:
        spec["motor"] = motor
    for key in ("motorPower", "motorRatedSpeed", "motorMaxSpeed",
                "motorRatedTorque", "travel", "screwModel", "bore",
                "reductionRatio", "screwThrust", "ratedSpeed",
                "installationName", "motorBrandName"):
        if payload.get(key) not in (None, ""):
            spec[key] = payload[key]
    return spec


def drawing_for_model(model_id: str, payload: dict | None = None) -> dict:
    """若该系列有模板则重绑出图,返回结构化结果。

    Returns:
        {"ok": True, "skipped": bool, "reason": str, ...}
        skipped=True 表示无模板/无几何,静默跳过,不算失败。
    """
    template_id, template_doc = find_template(model_id)
    if not template_doc:
        return {"ok": True, "skipped": True, "reason": "no_template",
                "model_code": model_id}

    model_dir = None
    for cand in rb.model_code_candidates(model_id):
        d = os.path.join(common.OUT_DIR, cand)
        if os.path.isdir(d):
            model_dir = d
            break
    if not model_dir:
        return {"ok": True, "skipped": True, "reason": "no_model_dir",
                "model_code": model_id}
    if not (os.path.isfile(os.path.join(model_dir, "assembly.step")) or
            os.path.isfile(os.path.join(model_dir, "assembly.brep"))):
        return {"ok": True, "skipped": True, "reason": "no_shape",
                "model_code": model_id}

    try:
        from batch import batch_drawing as bd
        from web.drawing_spec_map import apply_spec

        spec = build_spec(model_id, payload)
        source_path = os.path.join(model_dir, SOURCE_NAME)
        if os.path.isfile(source_path):
            with open(source_path, "r", encoding="utf-8") as f:
                doc = json.load(f)
        else:
            base = bd.prepare_base(template_doc, common.OUT_DIR)
            result = bd.generate_one_frontend(
                model_id, template_doc, base["views"], base["refs"],
                base["profile"], common.OUT_DIR, base["view_names"])
            if not result.get("ok"):
                return {"ok": False, "error": result.get("error") or "出图失败",
                        "model_code": model_id}
            with open(source_path, "r", encoding="utf-8") as f:
                doc = json.load(f)
        apply_spec(doc, model_id, spec)
        with open(source_path, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
        pdf_path = os.path.join(model_dir, "drawing.pdf")
        from drawing.drawing_source_render import render_drawing_source_pdf
        render_drawing_source_pdf(doc, pdf_path)
        return {"ok": True, "skipped": False, "reason": "generated",
                "model_code": model_id, "source": source_path,
                "pdf": pdf_path, "template_id": template_id}
    except Exception as e:
        import traceback
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                "traceback": traceback.format_exc(), "model_code": model_id}
