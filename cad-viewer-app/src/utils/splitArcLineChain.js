// 旧图纸缓存里会有"圆角弦 + 一条超长直弦"被合并成单条 polyline 的病态链:
// 前端 toLineSeg 按"首尾偏差/弦长"判直线,长弦把整体比值压到 1.5% 以下,
// 于是点圆角也选中整条直线(高亮跨越圆角)。后端重新投影已能拆开,但缓存的
// drawing_source.json 不重新投影,这里在载入时做同形态拆分兜底。
// 只认"超长直弦远大于其余弦"的明确形态,不碰普通曲线/折线。

const TURN_MIN = 20 * Math.PI / 180

function chordLengths(pts) {
  const out = []
  for (let i = 1; i < pts.length; i++) out.push(Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
  return out
}

function turnSpan(pts) {
  let span = 0
  for (let i = 2; i < pts.length; i++) {
    const ax = pts[i - 1][0] - pts[i - 2][0], ay = pts[i - 1][1] - pts[i - 2][1]
    const bx = pts[i][0] - pts[i - 1][0], by = pts[i][1] - pts[i - 1][1]
    const la = Math.hypot(ax, ay), lb = Math.hypot(bx, by)
    if (la < 1e-9 || lb < 1e-9) continue
    const dot = Math.max(-1, Math.min(1, (ax * bx + ay * by) / (la * lb)))
    span += Math.abs(Math.acos(dot))
  }
  return span
}

/**
 * 找出"前段圆弧 + 末端超长直弦"的拆分点:返回长弦起点下标,否则 -1。
 * 判据与后端 hlr_arcfit 同源:长弦 > 其余弦均值 8 倍、前段累计转角 > 20°。
 */
function splitIndexOf(seg) {
  const pts = seg?.points
  if (seg?.type !== 'polyline' || !Array.isArray(pts) || pts.length < 6) return -1
  const chords = chordLengths(pts)
  const rest = chords.slice(0, -1)
  const avg = rest.reduce((s, v) => s + v, 0) / rest.length
  const tail = chords[chords.length - 1]
  if (avg < 1e-6 || tail < avg * 8 || tail < 30) return -1
  if (turnSpan(pts.slice(0, -1)) < TURN_MIN) return -1
  return pts.length - 2
}

/**
 * 拆分混合链,保证标注 refs 的 idx 全部不变:
 * 原位置替换为拆出的独立 line(标注引用它),圆角链追加到数组末尾。
 */
export function splitArcLineEdges(edges) {
  if (!Array.isArray(edges)) return edges
  const appended = []
  const out = edges.map(seg => {
    const at = splitIndexOf(seg)
    if (at < 0) return seg
    const pts = seg.points
    const arcPts = pts.slice(0, at + 1)
    const straight = { type: 'line', x1: pts[at][0], y1: pts[at][1],
      x2: pts[at + 1][0], y2: pts[at + 1][1], meta: seg.meta || {} }
    appended.push({ type: 'polyline', points: arcPts, meta: seg.meta || {} })
    return straight
  })
  return appended.length ? out.concat(appended) : out
}
