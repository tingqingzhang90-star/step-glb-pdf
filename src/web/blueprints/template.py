# -*- coding: utf-8 -*-
"""前端实例模板存取 + 模板出图接口

挂载到 /api/drawing-template、/api/drawing-templates、
/api/template-drawing/{upload,series-models,generate,download,preview}。
"""
import hashlib
import json
import os

from flask import Blueprint, jsonify, request, send_file, redirect

from drawing import frontend_template
from drawing.dim.dim_bounds import clamp_dim_offset
from drawing.dim.sheet_layout import ANNO_PAD_MM, INNER_MARGIN_MM, frame_rect
from web import common
from web.blueprints import template_helpers as th
from core import storage

bp = Blueprint("template", __name__)

# 与 drawing_sources 蓝图一致的目录名白名单:字母数字、中文、空格、下划线、连字符、点
_SOURCE_NAME_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    "_.- " + "".join(chr(c) for c in range(0x4E00, 0x9FFF + 1))
)


def _safe_source_name(name):
    """拒绝路径穿越与非法字符(source_dir 来自前端 URL 参数)"""
    return (bool(name) and name not in (".", "..")
            and all(ch in _SOURCE_NAME_CHARS for ch in name))


def _to_out_rel(relpath):
    """relpath 相对项目根(如 output/250-X/drawing.pdf)→ 相对 output/ 的路径,
    作为对象存储的 key。"""
    relpath = relpath.replace("\\", "/").strip("/")
    if relpath.startswith("output/"):
        relpath = relpath[len("output/"):]
    return relpath


def _template_fingerprint(doc):
    from core import drawing_version

    text = json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str)
    raw = text + "|" + drawing_version.signature()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _shape_signature(path):
    st = os.stat(path)
    return "%d-%d" % (st.st_mtime_ns, st.st_size)


def _prepare_response(model, source_dir, template_id, unmatched, view_count,
                      cached=False):
    return jsonify({
        "ok": True,
        "model": model,
        "source_dir": source_dir,
        "source": f"{source_dir}/drawing_source.json",
        "template_id": template_id,
        "view_count": view_count,
        "unmatched": unmatched,
        "cached": cached,
    })


def _cached_prepare(model, template_id, template_doc, shape_path, source_dir):
    """模板与几何指纹未变且源文件仍在时返回现成响应,否则 None"""
    source_path = os.path.join(common.OUT_DIR, source_dir, "drawing_source.json")
    meta_path = os.path.join(common.OUT_DIR, source_dir, "drawing_source.prepare.json")
    if not (os.path.isfile(source_path) and os.path.isfile(meta_path)):
        return None
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if (meta.get("template_id") != template_id
            or meta.get("template_fingerprint") != _template_fingerprint(template_doc)
            or meta.get("shape_signature") != _shape_signature(shape_path)):
        return None
    return _prepare_response(model, source_dir, template_id,
                             meta.get("unmatched", []),
                             len(template_doc.get("views", [])), cached=True)


def _write_prepare_meta(model, template_id, template_doc, shape_path, unmatched):
    meta_path = os.path.join(common.OUT_DIR, model, "drawing_source.prepare.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump({"template_id": template_id,
                   "template_fingerprint": _template_fingerprint(template_doc),
                   "shape_signature": _shape_signature(shape_path),
                   "unmatched": unmatched}, f, ensure_ascii=False)


@bp.route("/api/drawing-template", methods=["POST"])
def api_save_drawing_template():
    """保存前端编辑器当前图纸为实例模板

    query 参数 source_dir 给出「继续标注」会话正在编辑的源文件目录时,
    同一份 doc 同时写回 output/<source_dir>/drawing_source.json。
    否则刷新页面仍从旧源文件灌回画布,用户看到的还是保存前的内容。
    """
    doc = request.get_json(silent=True)
    if not isinstance(doc, dict):
        return jsonify({"ok": False, "error": "请求体必须是 JSON 对象"}), 400
    source_dir = (request.args.get("source_dir") or "").strip()
    if source_dir:
        if not _safe_source_name(source_dir):
            return jsonify({"ok": False, "error": "非法 source_dir"}), 400
        source_path = os.path.join(common.OUT_DIR, source_dir, "drawing_source.json")
        if not os.path.isdir(os.path.dirname(source_path)):
            return jsonify({"ok": False, "error": "source_dir 不存在"}), 400
    model_id = doc.get("model_id")
    views = doc.get("views")
    if not model_id or not isinstance(model_id, str):
        return jsonify({"ok": False, "error": "缺少 model_id(请先导入模型)"}), 400
    if not views:
        return jsonify({"ok": False, "error": "views 为空(请先放置视图)"}), 400
    doc = dict(doc)
    doc["template_kind"] = "frontend-instance"
    doc["template_identity"] = th.template_identity(model_id)
    doc.setdefault("schema_version", "1.0")
    # 标注落位时可在图框外拖动;保存前把尺寸线拉回图框,避免复用到别的型号后
    # 一打开就看到标注飞在纸外。
    placements = {
        v["id"]: {"x": v.get("x") or 0, "y": v.get("y") or 0,
                  "scale": float(v.get("scale") or 1.0),
                  "segs": v.get("edges") or [],
                  "hidden": v.get("hidden_edges") or []}
        for v in doc.get("views", []) if v.get("id")
    }
    frame = frame_rect(doc.get("sheet") or {}, INNER_MARGIN_MM + ANNO_PAD_MM)
    for ann in doc.get("annotations", []):
        clamp_dim_offset(ann, placements, frame)
    os.makedirs(th.TEMPLATES_DIR, exist_ok=True)
    path = os.path.join(th.TEMPLATES_DIR, f"{model_id}.json")
    source_synced = False
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)
        if source_dir:
            # 源文件本来就不带 template_kind / template_identity,写回时去掉,
            # 保持与重绑产出的 drawing_source.json 结构一致。
            source_doc = {k: v for k, v in doc.items()
                          if k not in ("template_kind", "template_identity")}
            with open(source_path, "w", encoding="utf-8") as f:
                json.dump(source_doc, f, ensure_ascii=False, indent=2)
            source_synced = True
    except OSError as e:
        return jsonify({"ok": False, "error": f"写入失败: {e}"}), 500
    return jsonify({"ok": True, "template_id": model_id,
                    "identity": doc["template_identity"], "path": path,
                    "source_synced": source_synced})


@bp.route("/api/drawing-templates", methods=["GET"])
def api_list_drawing_templates():
    if not os.path.isdir(th.TEMPLATES_DIR):
        return jsonify({"ok": True, "templates": []})
    templates = []
    for name in sorted(os.listdir(th.TEMPLATES_DIR)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(th.TEMPLATES_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        templates.append({
            "template_id": doc.get("model_id"),
            "identity": doc.get("template_identity"),
            "view_count": len(doc.get("views", [])),
            "annotation_count": len(doc.get("annotations", [])),
            "file": name,
        })
    return jsonify({"ok": True, "templates": templates})


@bp.route("/api/template-drawing/upload", methods=["POST"])
def api_upload_drawing_template():
    """上传前端导出的实例模板 JSON(multipart 或 application/json)"""
    doc, err = th.parse_uploaded_template()
    if err:
        return err
    model_id, views = doc["model_id"], doc["views"]
    doc = dict(doc)
    doc["template_kind"] = "frontend-instance"
    doc["template_identity"] = th.template_identity(model_id)
    doc.setdefault("schema_version", "1.0")
    try:
        th.save_template_doc(model_id, doc)
    except OSError as e:
        return jsonify({"ok": False, "error": f"写入失败: {e}"}), 500
    return jsonify({
        "ok": True, "template_id": model_id, "identity": doc["template_identity"],
        "view_count": len(views), "annotation_count": len(doc.get("annotations", []))})


@bp.route("/api/template-drawing/series-models")
def api_series_models():
    """列出与指定模板身份同系列、且已生成过模型的全部型号"""
    identity = request.args.get("identity", "").strip()
    template_id = request.args.get("template_id", "").strip()
    if not identity and template_id:
        identity = th.template_identity(template_id)
    if not identity:
        return jsonify({"ok": False, "error": "缺少 identity 或 template_id"}), 400
    if not os.path.isdir(common.OUT_DIR):
        return jsonify({"ok": True, "identity": identity, "models": []})
    models = []
    for name in sorted(os.listdir(common.OUT_DIR)):
        model_dir = os.path.join(common.OUT_DIR, name)
        if not os.path.isdir(model_dir):
            continue
        if th.template_identity(name) != identity:
            continue
        has_step = os.path.isfile(os.path.join(model_dir, "assembly.step"))
        has_brep = os.path.isfile(os.path.join(model_dir, "assembly.brep"))
        if not (has_step or has_brep):
            continue
        models.append({
            "model_code": name,
            "has_pdf": os.path.isfile(os.path.join(model_dir, "drawing_frontend.pdf")),
        })
    return jsonify({"ok": True, "identity": identity, "models": models})


@bp.route("/api/template-drawing/generate", methods=["POST"])
def api_generate_from_template():
    """用实例模板对选定型号批量生成工程图 PDF"""
    body = request.get_json(silent=True) or {}
    template_id = body.get("template_id")
    models = body.get("models") or []
    if not template_id:
        return jsonify({"ok": False, "error": "缺少 template_id"}), 400
    if not isinstance(models, list) or not models:
        return jsonify({"ok": False, "error": "models 必须是非空数组"}), 400
    template_doc, err = th.load_template_doc(template_id)
    if err:
        return err
    tmpl_identity = template_doc.get("template_identity") or \
        th.template_identity(template_doc.get("model_id", ""))
    err = th.reject_cross_series(models, tmpl_identity)
    if err:
        return err
    results, err = th.generate_frontend_batch(template_id, template_doc, models)
    if err:
        return err
    return jsonify({
        "ok": True, "identity": tmpl_identity, "template_id": template_id,
        "results": th.to_client_results(results)})


@bp.route("/api/template-drawing/prepare-source", methods=["POST"])
def api_prepare_source_from_template():
    """重绑模板到目标型号并落盘 drawing_source.json,供编辑器继续标注"""
    body = request.get_json(silent=True) or {}
    template_id = (body.get("template_id") or "").strip()
    model = (body.get("model") or "").strip()
    if not template_id or not model:
        return jsonify({"ok": False, "error": "缺少 template_id 或 model"}), 400

    template_doc, err = th.load_template_doc(template_id)
    if err:
        return err
    tmpl_identity = template_doc.get("template_identity") or \
        th.template_identity(template_doc.get("model_id", ""))
    err = th.reject_cross_series([model], tmpl_identity)
    if err:
        return err

    try:
        shape_path = frontend_template.find_model_shape(common.OUT_DIR, model)
    except FileNotFoundError as e:
        return jsonify({"ok": False, "error": str(e)}), 400

    # 生成侧写在 output/<model>/,前端按同一目录名取回源文件
    source_dir = model
    cached = _cached_prepare(model, template_id, template_doc, shape_path, source_dir)
    if cached is not None:
        return cached

    results, err = th.generate_frontend_batch(template_id, template_doc, [model])
    if err:
        return err
    r = (results or [{}])[0]
    if not r.get("ok"):
        return jsonify({"ok": False, "error": r.get("error") or "重绑生成失败"}), 500

    _write_prepare_meta(model, template_id, template_doc, shape_path,
                        r.get("unmatched", []))
    try:
        storage.publish_dir(os.path.join(common.OUT_DIR, source_dir))
    except Exception:
        pass
    return _prepare_response(model, source_dir, template_id,
                             r.get("unmatched", []),
                             len(template_doc.get("views", [])))


@bp.route("/api/template-drawing/download/<path:relpath>")
def api_download_template_pdf(relpath):
    """下载生成的工程图 PDF(relpath 为相对项目根的路径)"""
    abs_path = os.path.abspath(os.path.join(common.PROJECT_ROOT, relpath))
    if not abs_path.startswith(os.path.abspath(common.PROJECT_ROOT) + os.sep):
        return jsonify({"ok": False, "error": "非法路径"}), 400
    if not os.path.isfile(abs_path):
        return jsonify({"ok": False, "error": "文件不存在"}), 404
    u = storage.url(_to_out_rel(relpath))
    if u:
        return redirect(u)
    return send_file(abs_path, mimetype="application/pdf", as_attachment=True,
                     download_name=os.path.basename(abs_path))


@bp.route("/api/template-drawing/preview/<path:relpath>")
def api_preview_template_pdf(relpath):
    """在线预览生成的工程图 PDF(浏览器内嵌打开,非下载)"""
    abs_path = os.path.abspath(os.path.join(common.PROJECT_ROOT, relpath))
    if not abs_path.startswith(os.path.abspath(common.PROJECT_ROOT) + os.sep):
        return jsonify({"ok": False, "error": "非法路径"}), 400
    if not os.path.isfile(abs_path):
        return jsonify({"ok": False, "error": "文件不存在"}), 404
    u = storage.url(_to_out_rel(relpath))
    if u:
        return redirect(u)
    return send_file(abs_path, mimetype="application/pdf")
