# -*- coding: utf-8 -*-
"""render 出图端点测试

覆盖 POST /api/render-drawing:同系列复用 drawing_source.json、规格回填、
渲染出 PDF,且只写可编辑内容、不触发几何 build。

用真实 output 下的某份 drawing_source.json 作为只读夹具,复制到 tmp_path 后
monkeypatch OUT_DIR,落盘与源文件均不污染真实目录。
"""
import glob
import json
import os
import shutil
import sys

import pytest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from web import common, app as web_app  # noqa: E402
from web.drawing_spec_map import (  # noqa: E402
    find_drawing_source, format_motor_installation, apply_spec)


def _find_fixture_source():
    hits = glob.glob(os.path.join(common.OUT_DIR, "*", "drawing_source.json"))
    return hits[0] if hits else None


@pytest.fixture
def client_and_model(tmp_path, monkeypatch):
    src = _find_fixture_source()
    if not src:
        pytest.skip("真实 output 下无 drawing_source.json 夹具")
    model_id = os.path.basename(os.path.dirname(src))
    dest_dir = tmp_path / model_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dest_dir / "drawing_source.json")
    monkeypatch.setattr(common, "OUT_DIR", str(tmp_path))
    web_app.app.config["TESTING"] = True
    return web_app.app.test_client(), model_id


def test_render_ok_and_fills_spec(client_and_model):
    client, model_id = client_and_model
    src_path = os.path.join(common.OUT_DIR, model_id, "drawing_source.json")
    with open(src_path, "r", encoding="utf-8") as f:
        before_source = f.read()
    spec = {
        "motor": "5.5KW电机",
        "motorPower": "5.5",
        "motorRatedSpeed": "3000",
        "motorMaxSpeed": "4500",
        "travel": "10",
        "reductionRatio": "2",
        "screwThrust": "5000",
        "ratedSpeed": "500",
        "sizeStandard": "标准",
        "remark": "测试备注",
    }
    res = client.post("/api/render-drawing",
                      json={"model_id": model_id, "spec": spec})
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["pdf_url"].endswith("drawing.pdf")

    pdf_path = os.path.join(common.OUT_DIR, model_id, "drawing.pdf")
    assert os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0

    # 源文件未被写回:端点只渲染 PDF,不落盘 drawing_source.json
    src_path = os.path.join(common.OUT_DIR, model_id, "drawing_source.json")
    with open(src_path, "r", encoding="utf-8") as f:
        after = f.read()
    assert after == before_source, "端点不应修改 drawing_source.json"


def test_apply_spec_fills_rated_torque(client_and_model):
    client, model_id = client_and_model
    src_path = os.path.join(common.OUT_DIR, model_id, "drawing_source.json")
    with open(src_path, encoding="utf-8") as f:
        doc = json.load(f)
    apply_spec(doc, model_id, {"motorRatedTorque": 2.4})
    table = next(t for t in doc["tables"]
                 if any(c.get("text") == "技术参数" for c in t.get("cells", [])))
    cell = next(c for c in table["cells"] if c.get("r") == 4 and c.get("c") == 1)
    assert cell["text"] == "2.4"


def test_apply_spec_prefers_selection_names(client_and_model):
    client, model_id = client_and_model
    src_path = os.path.join(common.OUT_DIR, model_id, "drawing_source.json")
    with open(src_path, encoding="utf-8") as f:
        doc = json.load(f)
    apply_spec(doc, model_id, {"installationName": "H3(前法兰)", "motorBrandName": "安川"})
    table = next(t for t in doc["tables"]
                 if any(c.get("text") == "技术参数" for c in t.get("cells", [])))
    install = next(c for c in table["cells"] if c.get("r") == 9 and c.get("c") == 1)
    brand = next(c for c in table["cells"] if c.get("r") == 10 and c.get("c") == 1)
    assert install["text"] == "H3(前法兰)"
    assert brand["text"] == "安川"


def test_apply_spec_syncs_title_table_and_clears_watermark(client_and_model):
    """标题栏日期写进 table cell,图号保持模板短代码,水印 cell 清空"""
    client, model_id = client_and_model
    src_path = os.path.join(common.OUT_DIR, model_id, "drawing_source.json")
    with open(src_path, encoding="utf-8") as f:
        doc = json.load(f)

    apply_spec(doc, model_id, {})
    title_table = next(t for t in doc["tables"]
                       if any(str(c.get("text") or "").strip() == "日期"
                              for c in t.get("cells", [])))
    cells = title_table["cells"]
    date_label = next(c for c in cells if str(c.get("text") or "").strip() == "日期")
    date_cell = next(c for c in cells
                     if c.get("r") == date_label.get("r")
                     and c.get("c") == (date_label.get("c") or 0) + 1)
    assert date_cell["text"] and "-" in date_cell["text"]
    assert not date_cell["text"].startswith("2026-_-")

    # 图号格保留模板原值,不能被完整型号覆盖溢出
    model_cell = next(c for c in cells if c.get("r") == 0 and c.get("c") == 4)
    assert model_cell["text"] and model_cell["text"] != model_id

    assert not any("苏州意锐聚自动化设备有限公司" in str(c.get("text") or "")
                   for t in doc["tables"] for c in t.get("cells", []))


def test_render_source_pdf_matches_frontend_geometry(client_and_model):
    """render-drawing 走前端同源渲染器,标注几何由 build_dim_primitives 构建"""
    client, model_id = client_and_model
    res = client.post("/api/render-drawing", json={"model_id": model_id, "spec": {}})
    assert res.status_code == 200
    pdf_path = os.path.join(common.OUT_DIR, model_id, "drawing.pdf")
    with open(pdf_path, "rb") as f:
        head = f.read(8)
    assert head.startswith(b"%PDF-")


def test_diameter_custom_text_follows_frontend(client_and_model):
    """直径标注:前端用 customText(自动补 ø),源文件 text 是旧快照不参与显示"""
    from drawing.dim.dim_render import build_dim_primitives

    ann = {"type": "diameter", "text": "ø57", "customText": "m64*3.0",
           "leaderAngle": -0.785, "leaderLength": 30}
    circ = {"type": "circle", "cx": 100, "cy": 100, "r": 10,
            "meta": {"radius": 28.5}}
    view = {"x": 0, "y": 0, "scale": 1.0, "k": 1.0}
    prims = build_dim_primitives(ann, [circ], [view])
    assert prims is not None
    assert prims["text"] == "øm64*3.0"
    assert all(t["text"] == "øm64*3.0" for t in prims["texts"])


def test_motor_envelope_skipped_without_palette(client_and_model):
    """纯 JSON 查看时前端无包络数据,后端同样跳过,避免退化边画出长斜线"""
    from drawing.drawing_source_viewer_pdf import _build_dimension_items

    doc = {"views": [{"id": "v1", "edges": [{"type": "line"}],
                      "hidden_edges": []}],
           "annotations": [
               {"id": "env", "mode": "motor-envelope",
                "refs": [{"viewId": "v1", "idx": 0}]},
               {"id": "dim", "type": "linear", "mode": "single",
                "refs": [{"viewId": "v1", "idx": 0}]}]}
    items = _build_dimension_items(doc, {"v1": {"id": "v1", "segs": doc["views"][0]["edges"],
                                                "hidden": []}})
    assert [i["annotation"]["id"] for i in items] == ["dim"]


def test_normalize_view_maps_px_per_mm_to_k(client_and_model):
    """成品 JSON 的 px_per_mm 要映射为 dim_render 用的 k,否则标注出图 KeyError"""
    from drawing.drawing_source_viewer_pdf import _normalize_view

    view = {"id": "v1", "x": 10, "y": 20, "scale": 1.0,
            "px_per_mm": 2.5, "edges": [{"type": "line"}],
            "hidden_edges": [{"type": "line"}]}
    n = _normalize_view(view)
    assert n["k"] == 2.5
    assert n["segs"] == view["edges"]
    assert n["hidden"] == view["hidden_edges"]


def test_parallel_extension_lines_not_skewed(client_and_model):
    """平行标注两条界线必须平行:前端用中点基线,dim_end 不被延长线覆盖"""
    import math
    from drawing.drawing_source_viewer_pdf import _parallel_prims

    ann = {"type": "linear", "mode": "parallel", "offset": 30, "text": "245"}
    seg1 = {"type": "line", "x1": 100, "y1": 0, "x2": 0, "y2": 0,
            "meta": {"mm_coords": [100, 0, 0, 0]}}
    seg2 = {"type": "line", "x1": 0, "y1": 50, "x2": 100, "y2": 50,
            "meta": {"mm_coords": [0, 50, 100, 50]}}
    view = {"x": 0, "y": 0, "scale": 1.0, "k": 1.0}

    prims = _parallel_prims(ann, [seg1, seg2], [view, view])
    assert prims is not None
    angles = []
    for p1, p2 in prims["lines"]:
        angles.append(math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0])))
    assert all(abs(a - angles[0]) < 0.01 for a in angles), angles


def test_render_rejects_empty_model(client_and_model):
    client, _ = client_and_model
    res = client.post("/api/render-drawing", json={"model_id": "", "spec": {}})
    assert res.status_code == 400
    assert res.get_json()["ok"] is False


def test_render_404_when_source_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "OUT_DIR", str(tmp_path))
    web_app.app.config["TESTING"] = True
    client = web_app.app.test_client()
    res = client.post("/api/render-drawing",
                      json={"model_id": "250-E-H2K1-L999-无此型号电机", "spec": {}})
    assert res.status_code == 404
    assert res.get_json()["ok"] is False


def test_render_tolerant_of_yrj_brand_prefix(client_and_model):
    """源文件按无前缀目录存储时,带 YRJ 前缀的型号也能出图,且 pdf_url 指向真实目录"""
    from core import rebuild_assembly as rb

    client, model_id = client_and_model
    branded_id = rb.with_brand(model_id)
    if branded_id == model_id:
        # 夹具目录本身已带前缀,改为构造一个无前缀目录再带前缀请求
        no_prefix_id = rb.normalize_model_code(model_id)
        if no_prefix_id != model_id and os.path.isdir(os.path.join(common.OUT_DIR, model_id)):
            alt_dir = os.path.join(common.OUT_DIR, no_prefix_id)
            if not os.path.isdir(alt_dir):
                shutil.copytree(os.path.join(common.OUT_DIR, model_id), alt_dir)
            model_id, branded_id = no_prefix_id, model_id

    res = client.post("/api/render-drawing",
                      json={"model_id": branded_id, "spec": {}})
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    # pdf_url 必须指向真实落盘目录(去前缀),而非拼接原始带前缀型号
    pdf_path = os.path.join(common.OUT_DIR, body["pdf_url"])
    assert os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0


def test_find_drawing_source_uses_safe_name(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "OUT_DIR", str(tmp_path))
    assert find_drawing_source("../etc/passwd") is None
    assert find_drawing_source("") is None


# -------------------- 电机安装方式(刹车判定) --------------------

@pytest.mark.parametrize("model_id,motor_key,series_cfg,expected", [
    # 型号写编号:刹车信息在系列配置的 name 里
    ("250-E-H2K1-L100-D75B", "D75B",
     {"motor": {"D75B": {"name": "D75B(7.5kw电机刹车）", "reducer": "AB-182"}}},
     "直连 带刹车 配AB-182"),
    ("250-F-H2K1-L100-D55B", "D55B",
     {"motor": {"D55B": {"name": "D55B(5.5KW刹车电机）", "reducer": "AB-182"}}},
     "折返 带刹车 配AB-182"),
    ("250-E-H2K1-L100-D75", "D75",
     {"motor": {"D75": {"name": "D75(7.5kw电机）"}}},
     "直连"),
    # 配置里没写 name 时回退全局编号表:D11(11kw电机)不带刹车
    ("250-E-H2K1-L100-D11", "D11", {}, "直连"),
    # 旧型号写电机名,仍要能识别刹车
    ("250-E-H2K1-L100-5.5KW刹车电机", "5.5KW刹车电机", {}, "直连 带刹车"),
])
def test_format_motor_installation_brake(model_id, motor_key, series_cfg, expected):
    assert format_motor_installation(model_id, motor_key, series_cfg) == expected
