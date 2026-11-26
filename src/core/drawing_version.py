# -*- coding: utf-8 -*-
"""出图产物版本签名 —— 配置或出图代码变化后让缓存自动失效。

view-palette 与 drawing_source 的缓存键原本只有型号 + shape 指纹,能发现模型
重建,却发现不了 .env 出图参数(如 poly deflection)或出图代码被改动:这时旧缓存
照样命中,用户看到的是旧算法生成的工程图。签名覆盖出图配置与关键实现文件。
"""
import os

from core import paths

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_DRAWING_FILES = (
    os.path.join(_SRC_DIR, "core", "drawing_engine.py"),
    os.path.join(_SRC_DIR, "drawing", "hlr_poly.py"),
    os.path.join(_SRC_DIR, "drawing", "hlr_brep_circles.py"),
    os.path.join(_SRC_DIR, "drawing", "hlr_arcfit.py"),
    os.path.join(_SRC_DIR, "batch", "batch_drawing.py"),
    os.path.join(_SRC_DIR, "drawing", "dim", "dim_rebind.py"),
    os.path.join(_SRC_DIR, "drawing", "dim", "overlong_fit.py"),
)

_ENV_KEYS = ("DRAWING_ALGO", "DRAWING_POLY_DEFLECTION", "DRAWING_POLY_DO_FIT",
             "DRAWING_MIN_DRAWING_RATIO")


def signature():
    parts = []
    for path in (os.path.join(paths.PROJECT_ROOT, ".env"),) + _DRAWING_FILES:
        try:
            parts.append(str(os.stat(path).st_mtime_ns))
        except OSError:
            parts.append("0")
    parts.extend("%s=%s" % (key, os.environ.get(key, "")) for key in _ENV_KEYS)
    return "|".join(parts)
