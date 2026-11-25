// 图纸坐标换算与边线引用(依赖 svgRef 与已放置视图)
import { ref } from 'vue'

export function useSheetCoords({ placedViews }) {
  const svgRef = ref(null)
  // 分度圆是孔组标注派生的合成圆,不在视图边线里。解析器由 useDimensions 注入
  // (coords 先于 dimensions/core 创建,放标注侧避免循环依赖)。
  let boltCircleResolver = null

  function setBoltCircleResolver(fn) {
    boltCircleResolver = fn
  }

  /** 鼠标事件 → 图纸坐标(含 viewBox 逆变换) */
  function eventToSheetPoint(event) {
    const svg = svgRef.value
    if (!svg) return null
    const ctm = svg.getScreenCTM()
    if (!ctm) return null
    const pt = new DOMPoint(event.clientX, event.clientY).matrixTransform(ctm.inverse())
    return { x: pt.x, y: pt.y }
  }

  /** 1 屏幕 px = 多少图纸单位(sheet mm):由 SVG CTM 实时反推。
   *  供"屏幕 px 语义"的 UI 常量(引线预览偏移 -60px、引线限位 120px 等)
   *  换算到图纸坐标——这些常量原先直接当 sheet 单位用,在 ~3px/mm 的画布上
   *  会被放大 3 倍,导致折线直径的文字/引线被甩到几十毫米外。 */
  function screenPxToSheet() {
    const svg = svgRef.value
    if (!svg) return 1
    const ctm = svg.getScreenCTM()
    if (!ctm || !ctm.a || !isFinite(ctm.a) || ctm.a <= 0) return 1
    return 1 / ctm.a
  }

  /** 指针是否落在图纸卡范围内 */
  function isPointerOverSheet(event) {
    const svg = svgRef.value
    if (!svg) return false
    const rect = svg.getBoundingClientRect()
    return event.clientX >= rect.left && event.clientX <= rect.right
      && event.clientY >= rect.top && event.clientY <= rect.bottom
  }

  /** 视图内容在图纸坐标下的矩形。
   *  内容包围盒是视图局部坐标(= mm × bbox.scale),需再乘显示比例 view.scale,
   *  与视图 <g> 的 transform: translate(view.x, view.y) scale(view.scale) 一致。 */
  function viewSheetRect(view) {
    const s = view.scale ?? 1
    const cb = view.contentBBox
    const bx = cb ? cb.x : 0
    const by = cb ? cb.y : 0
    const bw = cb ? cb.width : (view.bbox?.orig_width ?? view.bbox?.width ?? 0) * (view.bbox?.scale ?? 1)
    const bh = cb ? cb.height : (view.bbox?.orig_height ?? view.bbox?.height ?? 0) * (view.bbox?.scale ?? 1)
    return { x: view.x + bx * s, y: view.y + by * s, width: bw * s, height: bh * s }
  }

  /** 图纸坐标 → 命中的视图(重叠时取最上层)。
   *  供电机包络等"视图级"工具使用:它们只关心落在哪个视图上,不依赖具体边线命中。 */
  function findViewAtPoint(point) {
    if (!point) return null
    const list = placedViews.value
    for (let i = list.length - 1; i >= 0; i--) {
      const r = viewSheetRect(list[i])
      if (r.width <= 0 || r.height <= 0) continue
      if (point.x >= r.x && point.x <= r.x + r.width
        && point.y >= r.y && point.y <= r.y + r.height) return list[i]
    }
    return null
  }

  /** 根据引用取边线数据 */
  function getEdgeByRef(viewId, idx, type, dimId) {
    if (type === 'boltCircle') {
      return boltCircleResolver?.({ viewId, idx, type, dimId })?.seg || null
    }
    const view = placedViews.value.find(v => v.id === viewId)
    if (!view) return null
    const list = type === 'hiddenEdges' ? view.hiddenEdges : view.edges
    return list && list[idx] ? list[idx] : null
  }

  /** 视图显示比例:整卡缩放由 SVG 根节点完成,视图内部只用基础比例,避免双重缩放 */
  function getViewDisplayScale(view) {
    return view.scale
  }

  /** 视图局部坐标 → 图纸坐标 */
  function getSheetPoint(view, lx, ly) {
    const displayScale = getViewDisplayScale(view)
    return { x: view.x + lx * displayScale, y: view.y + ly * displayScale }
  }

  /** 视图 px → mm 换算比例 */
  function getViewMmScale(view) {
    return view.bbox && view.bbox.scale ? view.bbox.scale : 1
  }

  /** edgeRef → 持久化引用 {viewId, idx, type};分度圆额外带 dimId 指向来源孔组 */
  function edgeRefData(edgeRef) {
    if (edgeRef.type === 'boltCircle') {
      return { viewId: edgeRef.viewId, idx: edgeRef.idx, type: edgeRef.type, dimId: edgeRef.dimId }
    }
    return { viewId: edgeRef.viewId, idx: edgeRef.idx, type: edgeRef.type }
  }

  function makeEdgeRef(view, idx, type, seg = null) {
    if (!view) return null
    const edge = seg || getEdgeByRef(view.id, idx, type)
    if (!edge) return null
    return {
      seg: edge,
      view,
      viewId: view.id,
      idx,
      type,
      transform: `translate(${view.x}, ${view.y}) scale(${getViewDisplayScale(view)})`
    }
  }

  function resolveDimRef(ref) {
    if (!ref) return null
    if (ref.type === 'boltCircle') return boltCircleResolver?.(ref) || null
    const view = placedViews.value.find(v => v.id === ref.viewId)
    if (!view) return null
    return makeEdgeRef(view, ref.idx, ref.type)
  }

  /**
   * 命中边的"共线最长"替代:一条长边常被其他零件的短边盖住,DOM 命中拿到的是
   * 短边。这里在同视图内找与命中边共线、且覆盖鼠标位置的最长 line,返回其
   * {idx, type, seg};找不到返回原边。用视图局部坐标比较,避开显示缩放。
   */
  function pickLongestCollinear(viewId, idx, type, sheetPoint) {
    const view = placedViews.value.find(v => v.id === viewId)
    if (!view) return { idx, type }
    const list = type === 'hiddenEdges' ? view.hiddenEdges : view.edges
    const hit = list && list[idx]
    if (!hit) return { idx, type }
    const hxx = hit.type === 'line' ? [hit.x1, hit.y1, hit.x2, hit.y2] : null
    if (!hxx) return { idx, type }
    const [hx1, hy1, hx2, hy2] = hxx
    const hlen = Math.hypot(hx2 - hx1, hy2 - hy1)
    if (hlen < 1e-6) return { idx, type }
    const ux = (hx2 - hx1) / hlen
    const uy = (hy2 - hy1) / hlen
    // 鼠标点 → 视图局部坐标(逆掉 translate+scale)
    const s = getViewDisplayScale(view) || 1
    const lx = sheetPoint ? (sheetPoint.x - view.x) / s : (hx1 + hx2) / 2
    const ly = sheetPoint ? (sheetPoint.y - view.y) / s : (hy1 + hy2) / 2
    const tol = 0.8  // 局部坐标容差(约 0.8mm@scale=1)

    let best = { idx, type, seg: hit }
    let bestLen = hlen
    for (let i = 0; i < list.length; i++) {
      if (i === idx) continue
      const e = list[i]
      if (e.type !== 'line') continue
      const ex = e.x2 - e.x1
      const ey = e.y2 - e.y1
      const elen = Math.hypot(ex, ey)
      if (elen <= bestLen) continue
      const eux = ex / elen
      const euy = ey / elen
      if (Math.abs(eux * ux + euy * uy) < 0.999) continue  // 方向不一致(含反向)
      // 共线:命中边两端到该边所在直线的距离都在容差内
      const dist = (px, py) => Math.abs((px - e.x1) * euy - (py - e.y1) * eux)
      if (dist(hx1, hy1) > tol || dist(hx2, hy2) > tol) continue
      // 沿共线轴比较两段区间:只有重叠或首尾相接的同一段直边才替换。
      // 小圆角会把两条本不相连的直边拉到同一条无穷直线上(圆角外凸量 < tol),
      // 若只判共线+鼠标落点,短边会被跨圆角的长边替换,高亮/标注跨越弧区。
      const proj = (px, py) => ((px - e.x1) * ex + (py - e.y1) * ey) / (elen * elen)
      const th1 = proj(hx1, hy1), th2 = proj(hx2, hy2)
      const overlapPad = tol / elen
      if (Math.max(th1, th2) < -overlapPad || Math.min(th1, th2) > 1 + overlapPad) continue
      // 鼠标投影落在该段范围内(含容差),保证选中的是鼠标所指那一段
      const t = proj(lx, ly)
      if (t < -overlapPad || t > 1 + overlapPad) continue
      best = { idx: i, type, seg: e }
      bestLen = elen
    }
    return best
  }

  return {
    svgRef, eventToSheetPoint, isPointerOverSheet, findViewAtPoint, viewSheetRect,
    getEdgeByRef, getViewDisplayScale, getSheetPoint, getViewMmScale,
    edgeRefData, makeEdgeRef, resolveDimRef, screenPxToSheet, pickLongestCollinear,
    setBoltCircleResolver
  }
}
