# -*- coding: utf-8 -*-
"""ZIP 打包与下载命名端点测试

覆盖 POST /api/bundle/<model_code> 的幂等打包、源文件缺失、PDF 更新重打,
GET /api/resources 的 bundle 字段,以及 /download 的型号名 Content-Disposition。
用 tmp_path 作为 OUT_DIR,不碰真实产物。
"""
import os
import sys
import zipfile

import pytest

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from web import common, app as web_app  # noqa: E402

MODEL = "250-E-H3K2-L100-D75B"
_SOURCES = (("drawing.pdf", b"%PDF-1.4 fake"),
            ("assembly.step", b"ISO-10303-21; fake"))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "OUT_DIR", str(tmp_path))
    web_app.app.config["TESTING"] = True
    return web_app.app.test_client()


def _model_dir(tmp_path):
    d = tmp_path / MODEL
    d.mkdir(parents=True, exist_ok=True)
    return d


def _touch(path, content=b"x"):
    with open(path, "wb") as f:
        f.write(content)


def _add_sources(d):
    for name, content in _SOURCES:
        _touch(d / name, content)


def test_bundle_model_not_found(client):
    res = client.post(f"/api/bundle/{MODEL}")
    assert res.status_code == 404
    assert res.get_json()["ok"] is False


def test_bundle_missing_sources(client, tmp_path):
    _model_dir(tmp_path)
    res = client.post(f"/api/bundle/{MODEL}")
    assert res.status_code == 400
    body = res.get_json()
    assert body["ok"] is False
    assert "未齐备" in body["error"]


def test_bundle_creates_zip_with_model_names(client, tmp_path):
    d = _model_dir(tmp_path)
    _add_sources(d)

    res = client.post(f"/api/bundle/{MODEL}")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["reused"] is False
    assert body["filename"] == f"{MODEL}.zip"
    assert body["url"] == f"{MODEL}/bundle.zip"

    with zipfile.ZipFile(d / "bundle.zip") as zf:
        assert sorted(zf.namelist()) == sorted([f"{MODEL}.pdf", f"{MODEL}.step"])
        assert zf.read(f"{MODEL}.pdf") == b"%PDF-1.4 fake"
        assert zf.read(f"{MODEL}.step") == b"ISO-10303-21; fake"


def test_bundle_uses_branded_model_name(client, tmp_path):
    """带 YRJ 前缀请求:命中同一物理目录,ZIP 条目用带前缀型号名"""
    from core import rebuild_assembly as rb

    d = _model_dir(tmp_path)
    _add_sources(d)
    branded = rb.with_brand(MODEL)

    res = client.post(f"/api/bundle/{branded}")
    assert res.status_code == 200
    assert res.get_json()["filename"] == f"{branded}.zip"
    with zipfile.ZipFile(d / "bundle.zip") as zf:
        assert f"{branded}.pdf" in zf.namelist()
        assert f"{branded}.step" in zf.namelist()


def test_bundle_reuses_fresh_zip(client, tmp_path):
    d = _model_dir(tmp_path)
    _add_sources(d)
    client.post(f"/api/bundle/{MODEL}")

    res = client.post(f"/api/bundle/{MODEL}")
    body = res.get_json()
    assert body["ok"] is True
    assert body["reused"] is True


def test_bundle_rebuilds_after_pdf_updated(client, tmp_path):
    d = _model_dir(tmp_path)
    _add_sources(d)
    client.post(f"/api/bundle/{MODEL}")

    zip_path = d / "bundle.zip"
    future = zip_path.stat().st_mtime + 10
    _touch(d / "drawing.pdf", b"%PDF-1.4 updated")
    os.utime(d / "drawing.pdf", (future, future))

    res = client.post(f"/api/bundle/{MODEL}")
    assert res.get_json()["reused"] is False
    with zipfile.ZipFile(zip_path) as zf:
        assert zf.read(f"{MODEL}.pdf") == b"%PDF-1.4 updated"


def test_resources_reports_bundle_readonly(client, tmp_path):
    d = _model_dir(tmp_path)
    for name in ("assembly.glb", "assembly.step", "cylinder.step",
                 "drawing_source.json", "drawing.pdf"):
        _touch(d / name)

    body = client.get(f"/api/resources/{MODEL}").get_json()
    assert body["bundle"] == {"available": False, "url": None,
                              "filename": f"{MODEL}.zip"}
    assert not (d / "bundle.zip").exists()

    _add_sources(d)
    client.post(f"/api/bundle/{MODEL}")
    body = client.get(f"/api/resources/{MODEL}").get_json()
    assert body["bundle"]["available"] is True
    assert body["bundle"]["url"] == f"{MODEL}/bundle.zip"


def test_download_uses_model_name(client, tmp_path):
    d = _model_dir(tmp_path)
    _touch(d / "drawing.pdf")

    res = client.get(f"/download/{MODEL}/drawing.pdf")
    assert res.status_code == 200
    disp = res.headers.get("Content-Disposition", "")
    assert f"{MODEL}.pdf" in disp
    assert "drawing.pdf" not in disp


def test_download_bundle_uses_model_name(client, tmp_path):
    d = _model_dir(tmp_path)
    _add_sources(d)
    client.post(f"/api/bundle/{MODEL}")

    res = client.get(f"/download/{MODEL}/bundle.zip")
    assert res.status_code == 200
    assert f"{MODEL}.zip" in res.headers.get("Content-Disposition", "")


def test_download_missing_file_still_404(client, tmp_path):
    _model_dir(tmp_path)
    assert client.get(f"/download/{MODEL}/not-exist.pdf").status_code == 404
