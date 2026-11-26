# -*- coding: utf-8 -*-
"""保存模板后刷新仍看到旧效果的根因回归

编辑器带 ?source= 打开时画布来自 output/<source>/drawing_source.json,
保存动作此前只写模板文件,刷新又从旧源文件灌回,用户编辑全部丢失。
"""
import json
import os
import sys

import pytest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from web import app as web_app
from web import common as web_common
from web.blueprints import template_helpers as th


@pytest.fixture
def client():
    web_app.app.config["TESTING"] = True
    return web_app.app.test_client()


def _doc(model="250-E-H2K1-L100-D11"):
    return {"model_id": model,
            "sheet": {"size": "A3", "width": 420, "height": 297},
            "views": [{"id": "view_1", "source_view": "left",
                       "x": 10, "y": -2, "scale": 1}],
            "annotations": [{"id": "dim_1", "type": "linear", "mode": "single",
                             "refs": [{"viewId": "view_1", "idx": 0, "type": "edges"}]}]}


def test_save_with_source_dir_syncs_both_files(client, tmp_path, monkeypatch):
    monkeypatch.setattr(th, "TEMPLATES_DIR", str(tmp_path))
    src_dir = tmp_path.parent / "source_out" / "250-E-H2K1-L100-D11"
    src_dir.mkdir(parents=True)
    monkeypatch.setattr(web_common, "OUT_DIR", str(src_dir.parent))

    doc = _doc()
    doc["annotations"][0]["text"] = "已修改"
    res = client.post("/api/drawing-template?source_dir=250-E-H2K1-L100-D11",
                      json=doc)
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["source_synced"] is True

    saved = json.loads((src_dir / "drawing_source.json").read_text(encoding="utf-8"))
    assert saved["annotations"][0]["text"] == "已修改"
    assert "template_kind" not in saved
    assert "template_identity" not in saved
    assert (tmp_path / "250-E-H2K1-L100-D11.json").exists()


def test_save_without_source_dir_only_writes_template(client, tmp_path, monkeypatch):
    monkeypatch.setattr(th, "TEMPLATES_DIR", str(tmp_path))
    out = tmp_path.parent / "source_out2"
    out.mkdir(exist_ok=True)
    monkeypatch.setattr(web_common, "OUT_DIR", str(out))
    res = client.post("/api/drawing-template", json=_doc())
    assert res.get_json()["source_synced"] is False
    assert not (out / "250-E-H2K1-L100-D11").exists()


@pytest.mark.parametrize("bad", ["../../etc", "a/b", "..", "x;y"])
def test_save_rejects_unsafe_source_dir(client, tmp_path, monkeypatch, bad):
    monkeypatch.setattr(th, "TEMPLATES_DIR", str(tmp_path))
    monkeypatch.setattr(web_common, "OUT_DIR", str(tmp_path))
    res = client.post(f"/api/drawing-template?source_dir={bad}", json=_doc())
    assert res.status_code == 400
    assert res.get_json()["ok"] is False


def test_api_responses_disable_browser_cache(client):
    res = client.get("/api/drawing-sources")
    assert res.headers.get("Cache-Control") == "no-store"
