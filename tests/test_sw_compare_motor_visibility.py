# -*- coding: utf-8 -*-
"""SW 选型对比:电机名必须归一成配置 key 才能正确抑制大电机。

回归点:前端发的电机是旧编号/名称(D55 / "5.5KW电机"),配置 motor 表的
key 已改成新编号(D5.5_AB182)。若直接把名称传给 resolve_visibility 查表
会落空,电机 on/off 不生效,11kw 大电机因"默认显示"露出 —— 表现为选 D55
却装成 D11。修复后 _resolve_selection 先经 resolve_motor 归一。

运行:
    conda run -n pdf1 python -m pytest tests/test_sw_compare_motor_visibility.py -q
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_PROJECT_ROOT, "src"))

from web.blueprints import sw_compare_ops as ops  # noqa: E402


def test_d55_name_suppresses_d11_big_motor():
    r = ops._resolve_selection("250折返-F-H3K1-L101-D55", "5.5KW电机", "250折返")
    assert r["motor_name"] == "5.5KW电机"
    assert r["visibility"].get("11kw") is False, "D11 大电机必须被抑制"
    assert r["visibility"].get("5.5kw") is True, "D55 小电机必须显示"


def test_d11_name_shows_big_motor():
    r = ops._resolve_selection("250折返-F-H3K1-L101-D11", "11kw电机", "250折返")
    assert r["visibility"].get("11kw") is True
    assert r["visibility"].get("5.5kw") is False
