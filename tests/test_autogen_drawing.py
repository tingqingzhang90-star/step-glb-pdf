# -*- coding: utf-8 -*-
"""装配构建后自动出图单测:模板身份、spec 派生、静默跳过、build 回调串联。

运行: conda run -n pdf1 python -m pytest tests/test_autogen_drawing.py -q
"""
import json
import os
import sys
import time

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from web import autogen_drawing as ag
from web import task_pool as tp


def test_template_identity_drops_brand_and_keeps_three_parts():
    assert ag.template_identity("YRJ250-E-H2K1-L1000-D5.5_AB182") == "250-E-H2K1"
    assert ag.template_identity("250-F-H2K4-L100") == "250-F-H2K4"


def test_build_spec_from_model_code():
    spec = ag.build_spec("250-E-H2K1-L1000-D5.5_AB182", {})
    assert spec["stroke"] == 1000
    assert "motor" not in spec


def test_build_spec_prefers_payload_values():
    spec = ag.build_spec("250-E-H2K1-L1000-D5.5_AB182", {
        "stroke": 1200, "motor": "D7.5", "motorPower": 7.5,
        "travel": 10, "ratedSpeed": 200,
    })
    assert spec["stroke"] == 1200
    assert spec["motor"] == "D7.5"
    assert spec["motorPower"] == 7.5
    assert spec["travel"] == 10
    assert spec["ratedSpeed"] == 200


def test_drawing_for_model_skips_when_no_template(monkeypatch):
    monkeypatch.setattr(ag, "find_template", lambda m: (None, None))
    r = ag.drawing_for_model("250-X-X9-L100")
    assert r["ok"] is True
    assert r["skipped"] is True
    assert r["reason"] == "no_template"


def test_find_template_empty_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(ag, "_search_dir", lambda: str(tmp_path / "templates"))
    monkeypatch.setattr(ag, "_defaults_path", lambda: str(tmp_path / "identity_defaults.json"))
    tid, doc = ag.find_template("250-E-H2K1-L100")
    assert tid is None and doc is None


def test_find_template_prefers_pinned(monkeypatch, tmp_path):
    tdir = tmp_path / "templates"
    tdir.mkdir()
    for name, ann_count in (("250-E-H2K1-L100.json", 5), ("250-E-H2K1-L200.json", 1)):
        with open(tdir / name, "w", encoding="utf-8") as f:
            json.dump({"model_id": name[:-5], "template_identity": "250-E-H2K1",
                       "views": [{}], "annotations": [{}] * ann_count}, f)
    with open(tmp_path / "identity_defaults.json", "w", encoding="utf-8") as f:
        json.dump({"250-E-H2K1": "250-E-H2K1-L200"}, f)
    monkeypatch.setattr(ag, "_search_dir", lambda: str(tdir))
    monkeypatch.setattr(ag, "_defaults_path", lambda: str(tmp_path / "identity_defaults.json"))
    tid, doc = ag.find_template("250-E-H2K1-L500")
    assert tid == "250-E-H2K1-L200"


class _FakeFuture:
    def __init__(self, out):
        self._out = out

    def result(self):
        return self._out


def test_build_done_callback_submits_autogen(monkeypatch):
    pool = tp.TaskPool(inline=True)
    submitted = []

    def fake_submit(kind, key, payload):
        submitted.append((kind, key, payload))
        return "autogen-0001", False

    monkeypatch.setattr(pool, "submit", fake_submit)
    task_id = "build-0001"
    pool._tasks[task_id] = {
        "task_id": task_id, "kind": "build", "status": "pending",
        "result": None, "error": None, "traceback": None,
        "finished_at": None, "_dedup_key": "build:250-E-H2K1-L100",
        "_fut": None,
        "_payload": {"model_code": "250-E-H2K1-L100", "motor": "D5.5", "series": "line"},
    }
    out = {"ok": True,
           "json": json.dumps({"ok": True, "model_code": "250-E-H2K1-L100"})}
    pool._on_done(task_id, _FakeFuture(out))
    assert len(submitted) == 1
    kind, key, payload = submitted[0]
    assert kind == "autogen-drawing"
    assert key == "250-E-H2K1-L100"
    assert payload["build_payload"]["motor"] == "D5.5"


def test_failed_build_does_not_submit_autogen(monkeypatch):
    pool = tp.TaskPool(inline=True)
    submitted = []

    def fake_submit(kind, key, payload):
        submitted.append((kind, key, payload))
        return "autogen-0001", False

    monkeypatch.setattr(pool, "submit", fake_submit)
    task_id = "build-0002"
    pool._tasks[task_id] = {
        "task_id": task_id, "kind": "build", "status": "pending",
        "result": None, "error": None, "traceback": None,
        "finished_at": None, "_dedup_key": "build:X",
        "_fut": None, "_payload": {"model_code": "X"},
    }
    out = {"ok": False, "error": "build failed"}
    pool._on_done(task_id, _FakeFuture(out))
    assert submitted == []
