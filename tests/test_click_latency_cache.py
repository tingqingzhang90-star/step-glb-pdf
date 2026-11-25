# -*- coding: utf-8 -*-
"""看板四个操作按钮的缓存回归测试。

覆盖 view-palette 结果缓存、产物复用、continue-annotate 源复用与型号目录前缀兼容。
OCC 投影、装配和出图管线全部打桩,只验证缓存判定与请求链路。
"""
import json
import os
import sys
import time

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "src"))

from core import paths, rebuild_assembly as rb  # noqa: E402
from web import app as web_app  # noqa: E402
from web import common as web_common  # noqa: E402
from web import series_catalog as catalog  # noqa: E402
from web import task_pool as tp  # noqa: E402
from web.blueprints import sw_view as sv  # noqa: E402
from web.blueprints import template as tpl  # noqa: E402
from web.blueprints import template_helpers as th  # noqa: E402

MODEL = "250-E-H2K1-L100-D11"


class _FakePool:
    def __init__(self):
        self.calls = []

    def run(self, kind, key, payload):
        self.calls.append({"kind": kind, "key": key, "payload": dict(payload)})
        return {"views": {}, "edges": {"view_1": [[0, 0], [1, 1]]}}


def _client():
    web_app.app.config["TESTING"] = True
    return web_app.app.test_client()


def test_palette_result_cache_skips_repeated_hlr(tmp_path, monkeypatch):
    step = tmp_path / "assembly.step"
    step.write_bytes(b"step")
    fake = _FakePool()
    monkeypatch.setattr(sv, "_PALETTE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(sv, "_find_model_shape_path", lambda code: str(step))
    monkeypatch.setattr(sv, "pool", fake)
    client = _client()

    url = f"/api/drawing-view-palette/{MODEL}?algo=poly"
    assert client.get(url).get_json()["ok"] is True
    assert len(fake.calls) == 1
    assert client.get(url).get_json()["ok"] is True
    assert len(fake.calls) == 1

    future = time.time() + 5
    os.utime(step, (future, future))
    client.get(url)
    assert len(fake.calls) == 2
    assert "poly" in fake.calls[1]["key"]

    monkeypatch.setenv("DRAWING_POLY_DEFLECTION", "0.01")
    client.get(url)
    assert len(fake.calls) == 3


def test_build_reuses_fresh_artifacts(tmp_path, monkeypatch):
    out = tmp_path / "output"
    model_dir = out / MODEL
    model_dir.mkdir(parents=True)
    for name in ("assembly.step", "assembly.glb", "assembly.brep"):
        product = model_dir / name
        product.write_bytes(b"x")
        stamped = time.time() + 20
        os.utime(product, (stamped, stamped))
    (model_dir / "build_info.json").write_text(json.dumps({
        "model_code": MODEL, "motor": "11kw电机", "series": "250直连",
        "step_path": str(model_dir / "assembly.step"),
        "glb_path": str(model_dir / "assembly.glb"),
        "cylinder_path": None,
    }), encoding="utf-8")
    cfg_dir = tmp_path / "configs"
    cfg_dir.mkdir()
    cfg = cfg_dir / "250直连.json"
    cfg.write_text("{}", encoding="utf-8")
    trans_dir = tmp_path / "library" / "series" / "250直连"
    trans_dir.mkdir(parents=True)
    (trans_dir / "parts_transform.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(rb, "OUT_DIR", str(out))
    monkeypatch.setattr(paths, "CONFIG_DIR", str(cfg_dir))
    monkeypatch.setattr(paths, "SERIES_ROOT", str(tmp_path / "library" / "series"))
    monkeypatch.setattr(paths, "SHARED_PARTS_DIR", str(tmp_path / "library" / "shared"))
    builds = []
    monkeypatch.setattr(rb, "build_assembly", lambda *a, **k: builds.append(1))

    result = tp._run_build({"model_code": MODEL})
    assert result["cached"] is True
    assert builds == []

    future = time.time() + 40
    os.utime(cfg, (future, future))
    assert rb.cached_build_result(MODEL) is None


def test_prepare_source_reuses_rebound_file(tmp_path, monkeypatch):
    tpl_dir = tmp_path / "templates"
    tpl_dir.mkdir()
    doc = {
        "model_id": MODEL,
        "sheet": {"size": "A3"},
        "views": [{"id": "view_1", "source_view": "left",
                   "x": 0, "y": 0, "scale": 1}],
        "annotations": [],
    }
    tpl_path = tpl_dir / f"{MODEL}.json"
    tpl_path.write_text(json.dumps(doc), encoding="utf-8")
    out = tmp_path / "output"
    model_dir = out / MODEL
    model_dir.mkdir(parents=True)
    step = model_dir / "assembly.step"
    step.write_bytes(b"step")

    monkeypatch.setattr(th, "TEMPLATES_DIR", str(tpl_dir))
    monkeypatch.setattr(web_common, "OUT_DIR", str(out))
    monkeypatch.setattr(tpl.frontend_template, "find_model_shape",
                        lambda out_dir, model: str(step))
    monkeypatch.setattr(tpl.storage, "publish_dir", lambda path: None)
    batches = []

    def fake_batch(template_id, template_doc, models):
        batches.append(template_id)
        (model_dir / "drawing_source.json").write_text("{}", encoding="utf-8")
        return [{"ok": True, "unmatched": ["dim_1: 无几何"]}], None

    monkeypatch.setattr(th, "generate_frontend_batch", fake_batch)
    client = _client()
    payload = {"template_id": MODEL, "model": MODEL}

    first = client.post("/api/template-drawing/prepare-source", json=payload).get_json()
    assert first["ok"] is True and first["cached"] is False
    assert first["unmatched"] == ["dim_1: 无几何"]
    second = client.post("/api/template-drawing/prepare-source", json=payload).get_json()
    assert second["ok"] is True and second["cached"] is True
    assert batches == [MODEL]

    doc["views"][0]["x"] = 20
    tpl_path.write_text(json.dumps(doc), encoding="utf-8")
    third = client.post("/api/template-drawing/prepare-source", json=payload).get_json()
    assert third["cached"] is False
    assert len(batches) == 2

    monkeypatch.setenv("DRAWING_POLY_DEFLECTION", "0.01")
    fourth = client.post("/api/template-drawing/prepare-source", json=payload).get_json()
    assert fourth["cached"] is False
    assert len(batches) == 3


def test_coverage_finds_prefixed_output_dir(tmp_path, monkeypatch):
    out = tmp_path / "output"
    model_dir = out / ("YRJ" + MODEL)
    model_dir.mkdir(parents=True)
    (model_dir / "assembly.step").write_bytes(b"x")
    (model_dir / "assembly.glb").write_bytes(b"x")

    monkeypatch.setattr(web_common, "OUT_DIR", str(out))
    monkeypatch.setattr(catalog, "enumerate_template_identities", lambda: [{
        "identity": "250-E-H2K1", "series": "250", "type": "E",
        "mount": "H2", "load": "K1", "base_model": MODEL}])
    monkeypatch.setattr(catalog, "load_template_index", lambda: [])
    monkeypatch.setattr(catalog, "load_template_defaults", lambda: {})

    row = catalog.coverage()[0]
    assert row["model_built"] is True
    assert row["model_url"] == f"/download/YRJ{MODEL}/assembly.glb"
