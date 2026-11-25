"""hlr_arcfit 单元测试 — 离散弦 → 圆/弧/直线实体的还原规则。

背景(路线 D B1): PolyAlgo 把圆/弧/样条全部离散成短弦，视图会因此"残缺"
(小圆漏检、一条边被打散成几十条短弦)。本测试锁住三条判据:
  1. 小圆(只有 4-5 条弦)也要拟合出来 —— min_points 不能取 6;
  2. 六角/方形轮廓不能被误判成圆 —— 需要 sagitta 守卫;
  3. 未成圆的链合并成单个 line/polyline 并补齐 mm_coords，供尺寸重绑匹配，
     但"折返路径"(薄片/重叠边)不能塌成一条直线。
纯 Python，无需 OCC。
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from drawing.hlr_arcfit import (  # noqa: E402
    fit_circular_features, _split_mixed_straight_arc, _chain_points,
)


def poly_chain(pts):
    """把点列转成共端点的 line 段列表(模拟离散弦)。"""
    return [{"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]}
            for a, b in zip(pts, pts[1:])]


def arc_pts(cx, cy, r, n, a0=0.0, a1=2 * math.pi):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n),
             cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def fit(segs, deflection=0.5):
    return fit_circular_features(segs, min_points=4, max_radius=1e4,
                                 sagitta_tol=1.5 * deflection,
                                 straight_tol=max(0.2, deflection))


def test_small_circle_with_few_chords_is_recovered():
    # r=5mm 的螺栓孔在 deflection=0.5 网格下约 6 条弦，旧参数(min_points=6 +
    # 2.0mm 短边过滤)会把它整圈删掉，故 min_points 需放宽且不能按弦长过滤
    segs = poly_chain(arc_pts(100, 50, 5, 6))
    out = fit(segs)
    circles = [s for s in out if s["type"] == "circle"]
    assert len(circles) == 1, out
    assert abs(circles[0]["r"] - 5) < 0.05
    assert abs(circles[0]["cx"] - 100) < 0.05 and abs(circles[0]["cy"] - 50) < 0.05


def test_four_chord_loop_stays_polygon():
    # 4 条弦的闭环几何上就是正方形(矢高 0.293r 远超三角化容差), 不应报成圆;
    # 这是精度与召回的必要取舍: 只按残差判定会把所有棱柱面都变成圆。
    # 拐角拆分后每条边独立成 line(可标注), 整体仍是 4 条直线段, 几何不丢
    out = fit(poly_chain(arc_pts(100, 50, 5, 4)))
    assert not [s for s in out if s["type"] == "circle"], out
    lines = [s for s in out if s["type"] == "line"]
    assert len(lines) == 4, out


def test_hexagon_is_not_fitted_as_circle():
    # 六角轮廓: 顶点在圆上, Kasa 残差≈0, 必须靠矢高判据挡掉
    pts = [(20 * math.cos(2 * math.pi * i / 6), 20 * math.sin(2 * math.pi * i / 6))
           for i in range(7)]
    out = fit(poly_chain(pts))
    assert not [s for s in out if s["type"] == "circle"], out
    # 仍应作为独立实体保留, 几何不丢
    assert sum(1 for s in out if s["type"] in ("line", "polyline")) >= 1


def test_long_edge_chords_merge_into_single_line_with_mm_meta():
    # 一条 410mm 直边被切成若干弦: 必须合并成一条带 mm_coords 的 line,
    # 否则下游按边线指纹匹配尺寸标注会失配
    pts = [(0.0 + 410.0 * i / 5, 12.0) for i in range(6)]
    out = fit(poly_chain(pts))
    assert len(out) == 1, out
    seg = out[0]
    assert seg["type"] == "line"
    assert seg["meta"]["orientation"] == "horizontal"
    assert seg["meta"]["mm_coords"] == [0.0, 12.0, 410.0, 12.0]
    assert abs(seg["meta"]["length"] - 410.0) < 1e-6


def test_doubling_back_chain_keeps_full_geometry():
    # 薄片/重叠边会走出"去而复返"的路径: 在 180° 折返处被拐角拆分,
    # 但每段线段各自独立为 line, 不丢线(原始 3 段线段端点全部保留)
    pts = [(0.0, 0.0), (0.0, 30.0), (0.0, 0.0), (5.0, 0.0)]
    out = fit(poly_chain(pts))
    assert not [s for s in out if s["type"] == "circle"], out
    lines = [s for s in out if s["type"] == "line"]
    assert len(lines) == 3, out
    seg_set = {(round(s["x1"], 6), round(s["y1"], 6),
                round(s["x2"], 6), round(s["y2"], 6)) for s in lines}
    assert (0.0, 0.0, 0.0, 30.0) in seg_set
    assert (0.0, 30.0, 0.0, 0.0) in seg_set
    assert (0.0, 0.0, 5.0, 0.0) in seg_set


def test_spline_arc_keeps_curve_metadata():
    # 非整圆的弧仍输出 polyline + curve=circle, 供前端与标注取半径
    out = fit(poly_chain(arc_pts(0, 0, 40, 12, 0.0, math.radians(120))))
    assert len(out) == 1
    seg = out[0]
    assert seg["type"] == "polyline"
    assert seg["meta"]["curve"] == "circle"
    assert abs(seg["meta"]["radius"] - 40) < 0.05
    assert abs(seg["meta"]["arc_span"] - math.radians(120)) < 0.01


def _straight_then_fillet_then_straight():
    """横边(转角0) → R5 90°圆角(每段约10°) → 竖边(转角0),共端点链。"""
    pts = [(0.0, 0.0), (20.0, 0.0), (40.0, 0.0)]           # 横边
    cx, cy, r = 40.0, 5.0, 5.0                              # 圆角圆心(40,5)
    for i in range(1, 10):                                   # -90°→0°(约10°/段)
        a = -math.pi / 2 + (math.pi / 2) * i / 9
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    pts += [(45.0, 20.0), (45.0, 40.0)]                      # 竖边
    return poly_chain(pts)


def test_mixed_chain_splits_straight_arc_straight():
    chain = _straight_then_fillet_then_straight()
    subs = _split_mixed_straight_arc(chain)
    assert len(subs) >= 3, [len(s) for s in subs]
    # 首尾子链是纯直线段(哪怕只剩一段,单段也是合法 line),中间是圆弧
    assert len(subs[0]) >= 1 and len(subs[-1]) >= 1
    # 首子链水平、末子链竖直
    assert abs(subs[0][0]["y2"] - subs[0][0]["y1"]) < 0.5
    assert abs(subs[-1][0]["x2"] - subs[-1][0]["x1"]) < 0.5


def test_mixed_chain_preserves_all_geometry():
    chain = _straight_then_fillet_then_straight()
    original = _chain_points(chain)
    subs = _split_mixed_straight_arc(chain)
    # 每个子链的点列并集必须覆盖原链所有点(几何零丢失)
    covered = set()
    for s in subs:
        covered.update((round(p[0], 6), round(p[1], 6)) for p in _chain_points(s))
    for p in original:
        assert (round(p[0], 6), round(p[1], 6)) in covered, p


def test_fit_emits_independent_lines_for_mixed_chain():
    chain = _straight_then_fillet_then_straight()
    out = fit_circular_features(chain, min_points=4, max_radius=1e4,
                                sagitta_tol=0.75, straight_tol=0.2)
    lines = [s for s in out if s["type"] == "line"]
    # 横边、竖边各自成独立 line(前端可分别选中做平行标注)
    assert len(lines) >= 2, out
    orientations = {s["meta"].get("orientation") for s in lines}
    assert "horizontal" in orientations and "vertical" in orientations, out


def fillet_chain(r=5.0, sweep=90.0, step=10.0, lead=40.0, tail=20.0):
    """横边 → 圆角 → 切线延伸边,共端点离散链;横边、延伸边各 2 段。"""
    n = max(2, int(round(sweep / step)))
    pts = [(0.0, 0.0), (lead / 2, 0.0), (lead, 0.0)]
    for i in range(1, n + 1):
        a = -math.pi / 2 + math.radians(sweep) * i / n
        pts.append((lead + r * math.cos(a), r + r * math.sin(a)))
    ex, ey = pts[-1]
    tx, ty = math.cos(math.radians(sweep)), math.sin(math.radians(sweep))
    pts += [(ex + tx * tail / 2, ey + ty * tail / 2), (ex + tx * tail, ey + ty * tail)]
    return poly_chain(pts)


def assert_split_keeps_geometry(chain):
    subs = _split_mixed_straight_arc(chain)
    covered = set()
    for sub in subs:
        covered.update((round(p[0], 6), round(p[1], 6)) for p in _chain_points(sub))
    for p in _chain_points(chain):
        assert (round(p[0], 6), round(p[1], 6)) in covered, p
    return subs


def test_mixed_split_across_radii_and_densities():
    # 阈值按峰值转角比例取:不同圆角半径、不同离散步长(deflection)都能识别,
    # 不依赖某个型号下恰好成立的绝对转角数值
    for r in (3.0, 8.0, 20.0):
        for step in (6.0, 10.0, 15.0):
            chain = fillet_chain(r=r, step=step)
            subs = assert_split_keeps_geometry(chain)
            assert len(subs) >= 3, (r, step, [len(s) for s in subs])
            assert abs(subs[0][0]["y2"] - subs[0][0]["y1"]) < 0.5
            assert abs(subs[-1][0]["x2"] - subs[-1][0]["x1"]) < 0.5


def test_mixed_split_across_sweep_angles():
    for sweep in (30.0, 45.0, 120.0, 180.0):
        chain = fillet_chain(sweep=sweep, step=10.0)
        subs = assert_split_keeps_geometry(chain)
        assert len(subs) >= 3, (sweep, [len(s) for s in subs])


def test_two_fillets_with_middle_straight_splits_five_ways():
    r, n = 5.0, 9
    pts = [(0.0, 0.0), (20.0, 0.0), (40.0, 0.0)]
    for i in range(1, n + 1):
        a = -math.pi / 2 + (math.pi / 2) * i / n
        pts.append((40 + r * math.cos(a), 5 + r * math.sin(a)))
    pts += [(45.0, 22.5), (45.0, 40.0)]
    for i in range(1, n + 1):
        a = (math.pi / 2) * i / n
        pts.append((40 + r * math.cos(a), 40 + r * math.sin(a)))
    pts += [(20.0, 45.0), (0.0, 45.0)]
    subs = assert_split_keeps_geometry(poly_chain(pts))
    assert len(subs) >= 5, [len(s) for s in subs]
    assert abs(subs[0][0]["y2"] - subs[0][0]["y1"]) < 0.5
    assert abs(subs[2][0]["x2"] - subs[2][0]["x1"]) < 0.5


def test_s_shaped_two_fillets_keeps_geometry_and_ends():
    # S 形两弧连接处切向连续,中间的过渡短段会被当作直边独立出来;
    # 无论拆成 3 段还是 5 段,点列覆盖不变、两端直边独立,即可正常标注
    r, n = 5.0, 9
    pts = [(0.0, 0.0), (20.0, 0.0), (40.0, 0.0)]
    for i in range(1, n + 1):
        a = -math.pi / 2 + (math.pi / 2) * i / n
        pts.append((40 + r * math.cos(a), 5 + r * math.sin(a)))
    for i in range(1, n + 1):
        a = math.pi - (math.pi / 2) * i / n
        pts.append((50 + r * math.cos(a), 5 + r * math.sin(a)))
    pts += [(60.0, 10.0), (80.0, 10.0)]
    subs = assert_split_keeps_geometry(poly_chain(pts))
    assert len(subs) >= 3, [len(s) for s in subs]
    assert abs(subs[0][0]["y2"] - subs[0][0]["y1"]) < 0.5
    assert abs(subs[-1][0]["y2"] - subs[-1][0]["y1"]) < 0.5


def test_short_straight_one_chord_each_sides_of_fillet():
    # 真实型号前视图右侧轮廓:横边仅 1 段 + 90°圆角(过渡弦转角约弧内的一半)
    # + 竖边仅 1 段。旧算法要求两侧各 2 段直边,整条链不拆 → 前端判为曲线。
    pts = [(223.37, 217.65), (237.52, 217.65)]
    cx, cy, r = 237.52, 216.37, 1.28
    for i in range(1, 9):
        a = math.pi / 2 - (math.pi / 2) * i / 8
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    pts.append((238.80, 76.23))
    chain = poly_chain(pts)
    subs = assert_split_keeps_geometry(chain)
    # 应拆成 横边(1) / 圆角(8) / 竖边(1) 三段
    assert [len(s) for s in subs] == [1, 8, 1], [len(s) for s in subs]
    out = fit_circular_features(chain, min_points=4, max_radius=1e4,
                                sagitta_tol=0.15, straight_tol=0.2)
    lines = [s for s in out if s["type"] == "line"]
    assert len(lines) == 2, out
    orientations = {s["meta"].get("orientation") for s in lines}
    assert "horizontal" in orientations and "vertical" in orientations, out


def test_small_arc_between_long_lines_not_merged_into_one_line():
    # 大直线 + 小圆角(15° < 旧 20° 下限) + 大直线:旧算法不拆弧区,且因垂距
    # < straight_tol 把整条链合并为一条 line,前端共线选择会横跨圆角选中。
    # 现在弧区应被拆开,两条长直边各自独立 line,不会被一条跨弧 line 顶替。
    chain = fillet_chain(r=20.0, sweep=15.0, step=5.0, lead=40.0, tail=40.0)
    subs = assert_split_keeps_geometry(chain)
    assert len(subs) >= 3, [len(s) for s in subs]
    out = fit_circular_features(chain, min_points=4, max_radius=1e4,
                                sagitta_tol=0.15, straight_tol=0.2)
    lines = [s for s in out if s["type"] == "line"]
    # 横边、斜边各自独立成 line,不能合成一条跨过圆角的 line
    assert len(lines) == 2, out
    assert all(math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) < 45 for s in lines), out


def test_pure_arc_is_not_split_despite_full_arc_zone():
    # 纯圆弧转角处处等大(无"半转角"过渡段),不能误切出首尾直边
    arc = poly_chain(arc_pts(0, 0, 40, 12, 0.0, math.radians(120)))
    assert len(_split_mixed_straight_arc(arc)) == 1


def test_pure_line_arc_and_doubling_back_are_not_split():
    pure_line = fillet_chain(r=0.001, sweep=0.001, step=1.0)
    assert len(_split_mixed_straight_arc(pure_line)) == 1
    pure_arc = poly_chain(arc_pts(0, 0, 40, 12, 0.0, math.radians(120)))
    assert len(_split_mixed_straight_arc(pure_arc)) == 1
    back = poly_chain([(0.0, 0.0), (0.0, 30.0), (0.0, 0.0), (5.0, 0.0)])
    assert len(_split_mixed_straight_arc(back)) == 1
