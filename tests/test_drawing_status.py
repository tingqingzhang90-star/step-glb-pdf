# -*- coding: utf-8 -*-
"""回归:装配面板查询工程图状态时,按产物文件判定就绪并给出未就绪原因。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from web.blueprints import assembly


def test_drawing_status_ready(tmp_path, monkeypatch):
    model_dir = tmp_path / "MODEL"
    model_dir.mkdir()
    (model_dir / "drawing_source.json").write_text("{}", encoding="utf-8")
    (model_dir / "drawing.pdf").write_bytes(b"pdf")
    monkeypatch.setattr(assembly.common, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(assembly.rb, "model_code_candidates", lambda code: ["MODEL"])

    d = assembly.drawing_status("MODEL")
    assert d["ready"] is True
    assert d["source_available"] is True and d["pdf_available"] is True
    assert d["reason"] is None


def test_drawing_status_no_template(tmp_path, monkeypatch):
    model_dir = tmp_path / "MODEL"
    model_dir.mkdir()
    monkeypatch.setattr(assembly.common, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(assembly.rb, "model_code_candidates", lambda code: ["MODEL"])

    import web.autogen_drawing as ag
    monkeypatch.setattr(ag, "find_template", lambda code: (None, None))

    d = assembly.drawing_status("MODEL")
    assert d["ready"] is False
    assert d["reason"] == "no_template"


def test_drawing_status_pending_with_template(tmp_path, monkeypatch):
    model_dir = tmp_path / "MODEL"
    model_dir.mkdir()
    (model_dir / "assembly.step").write_bytes(b"step")
    monkeypatch.setattr(assembly.common, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(assembly.rb, "model_code_candidates", lambda code: ["MODEL"])

    import web.autogen_drawing as ag
    monkeypatch.setattr(ag, "find_template", lambda code: ("tpl", {}))

    d = assembly.drawing_status("MODEL")
    assert d["ready"] is False
    assert d["reason"] == "pending"


def test_drawing_status_pending_shape(tmp_path, monkeypatch):
    model_dir = tmp_path / "MODEL"
    model_dir.mkdir()
    monkeypatch.setattr(assembly.common, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(assembly.rb, "model_code_candidates", lambda code: ["MODEL"])

    import web.autogen_drawing as ag
    monkeypatch.setattr(ag, "find_template", lambda code: ("tpl", {}))

    d = assembly.drawing_status("MODEL")
    assert d["ready"] is False
    assert d["reason"] == "pending_shape"
