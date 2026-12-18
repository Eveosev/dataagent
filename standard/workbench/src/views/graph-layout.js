// Coordinates are in canvas units. Keep edits separate from the inferred layout.
export const W = 226,
  H = 124
const DX = 430,
  DY = 222
const touches = (p, q, x = W + 20, y = H + 20) => Math.abs(p.x - q.x) < x && Math.abs(p.y - q.y) < y
const weight = (e) => (e.guess ? 1 : e.report ? 3 : 5)

export function positions(items, links, pinned = {}, stacked = false) {
  const cols = stacked ? 1 : items.length <= 7 ? 2 : Math.ceil(Math.sqrt(items.length * 0.86))
  const dy = stacked ? H + 68 : DY
  const neighbors = new Map(items.map((a) => [a.id, []]))
  for (const e of links) {
    neighbors.get(e.a)?.push({ id: e.b, w: weight(e) })
    neighbors.get(e.b)?.push({ id: e.a, w: weight(e) })
  }
  const result = {},
    unplaced = new Set(neighbors.keys())
  for (const id of unplaced) {
    const p = pinned[id]
    if (Number.isFinite(p?.x) && Number.isFinite(p?.y)) {
      result[id] = p
      unplaced.delete(id)
    }
  }
  // Grow connected components first. A narrow gutter stays free between columns.
  for (let i = 0; unplaced.size; i++) {
    // In a vertical chain the most connected table belongs in the middle.
    const row =
      stacked && items.length === 3 && links.length >= 2 && i < 2 ? 1 - i : Math.floor(i / cols)
    const point = { x: DX * (i % cols), y: dy * row }
    if (Object.entries(pinned).some(([k, q]) => result[k] && touches(point, q))) continue
    let best = -1,
      chosen
    for (const id of unplaced) {
      let score = 0
      for (const { id: k, w } of neighbors.get(id)) {
        if (result[k]) {
          const r = Math.hypot((point.x - result[k].x) / DX, (point.y - result[k].y) / dy)
          score += w / (0.1 + r * r)
        } else score += w * 0.002
      }
      if (score > best) {
        best = score
        chosen = id
      }
      if (best === 0 && !links.length) break
    }
    result[chosen] = point
    unplaced.delete(chosen)
  }
  return result
}

const overlaps = (a, b) =>
  a.x <= b.x + b.w && a.x + a.w >= b.x && a.y <= b.y + b.h && a.y + a.h >= b.y
function segment(a, b, margin = 4) {
  return {
    x: Math.min(a.x, b.x) - margin,
    y: Math.min(a.y, b.y) - margin,
    w: Math.abs(a.x - b.x) + 2 * margin,
    h: Math.abs(a.y - b.y) + 2 * margin
  }
}
function port(p, dir, s) {
  return dir === 'h'
    ? { x: p.x + (W * (1 + s)) / 2, y: p.y + H / 2 }
    : { x: p.x + W / 2, y: p.y + (H * (1 + s)) / 2 }
}
function rounded(points) {
  const first = points[0],
    last = points.at(-1)
  let path = `M${first.x} ${first.y}`
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1],
      b = points[i],
      c = points[i + 1]
    const dist = (t) => Math.hypot(t.x - b.x, t.y - b.y)
    const radius = Math.min(18, dist(a) * 0.4, dist(c) * 0.4)
    if (!radius) continue
    const step = (t) =>
      [b.x + ((t.x - b.x) * radius) / dist(t), b.y + ((t.y - b.y) * radius) / dist(t)].join(' ')
    path += ` L${step(a)} Q${b.x} ${b.y} ${step(c)}`
  }
  return path + ` L${last.x} ${last.y}`
}

function candidates(a, b, sideGap) {
  const result = []
  function add(...points) {
    const compact = points.filter(
      (p, i) => !i || p.x !== points[i - 1].x || p.y !== points[i - 1].y
    )
    result.push(
      compact.filter(
        (p, i) =>
          i === 0 ||
          i === compact.length - 1 ||
          !['x', 'y'].some((k) => compact[i - 1][k] === p[k] && compact[i + 1][k] === p[k])
      )
    )
  }
  for (const dir of ['h', 'v']) {
    const horizontal = dir === 'h',
      k = horizontal ? 'x' : 'y',
      m = horizontal ? 'y' : 'x'
    const span = horizontal ? W : H,
      sign = Math.sign(b[k] - a[k]) || 1
    if (Math.abs(b[k] - a[k]) > span + 38) {
      const p = port(a, dir, sign),
        q = port(b, dir, -sign)
      const mid = (p[k] + q[k]) / 2
      add(p, { ...p, [k]: mid }, { ...q, [k]: mid }, q)
      // Go around a bend, leaving from one side and arriving on the adjacent side.
      if (Math.abs(b[m] - a[m]) > (horizontal ? H : W) + 36) {
        const other = port(b, horizontal ? 'v' : 'h', -Math.sign(b[m] - a[m]))
        add(p, { ...p, [k]: other[k] }, other)
      }
    }
    for (const s of [-1, 1]) {
      const p = port(a, dir, s),
        q = port(b, dir, s)
      const mid =
        (s < 0 ? Math.min(p[k], q[k]) : Math.max(p[k], q[k])) + s * (horizontal ? sideGap : 44)
      add(p, { ...p, [k]: mid }, { ...q, [k]: mid }, q)
    }
  }
  return result
}

export function routes(links, coords) {
  const rectangles = Object.entries(coords).map(([id, p]) => ({ ...p, id, w: W, h: H }))
  const labels = [],
    tracks = []
  const distance = (e) =>
    Math.hypot((coords[e.a].x - coords[e.b].x) / DX, (coords[e.a].y - coords[e.b].y) / DY)
  return [...links]
    .sort((a, b) => weight(b) - weight(a) || distance(a) - distance(b))
    .map((edge) => {
      const a = coords[edge.a],
        b = coords[edge.b]
      const short = (key) => (key?.length > 9 ? key.slice(0, 8) + '…' : key)
      const label = edge.report
        ? '派生成果'
        : short(edge.key) +
          ' · ' +
          (edge.valid ? edge.cardinality : edge.guess ? '待核对' : '需复核')
      const width = 24 + [...label].reduce((n, c) => n + (c.charCodeAt(0) > 255 ? 12 : 7), 0)
      // Adjacent diagonals leave from a separate port, clear of the horizontal key labels.
      if (
        Math.abs(a.x - b.x) > W + width + 18 &&
        Math.abs(a.x - b.x) <= DX + 30 &&
        Math.abs(a.y - b.y) > H &&
        Math.abs(a.y - b.y) <= DY + 30
      ) {
        const sx = Math.sign(b.x - a.x),
          sy = Math.sign(b.y - a.y)
        const x1 = a.x + (W * (1 + sx)) / 2,
          x2 = b.x + (W * (1 - sx)) / 2,
          y1 = a.y + H / 2 + sy * 31,
          y2 = b.y + H / 2 - sy * 31
        const x = (x1 + x2) / 2,
          y = (y1 + y2) / 2,
          box = { x: x - width / 2 - 6, y: y - 18, w: width + 12, h: 36 }
        const bounds = segment({ x: x1 + sx * 4, y: y1 }, { x: x2 - sx * 4, y: y2 }, 0)
        if (
          !rectangles.some((r) => r.id !== edge.a && r.id !== edge.b && overlaps(r, bounds)) &&
          !labels.some((l) => overlaps(l, bounds) || overlaps(l, box))
        ) {
          labels.push(box)
          return {
            edge,
            curve: `M${x1} ${y1} C${x} ${y1} ${x} ${y2} ${x2} ${y2}`,
            label,
            width,
            anchor: { x, y },
            points: [
              { x: x1, y: y1 },
              { x: x2, y: y2 }
            ],
            x1,
            x2,
            y1,
            y2
          }
        }
      }
      let best = Infinity,
        points
      // An edge bypassing the middle table needs room for its whole label.
      const options = candidates(a, b, a.x === b.x ? Math.max(82, width / 2 + 12) : 82)
      for (const list of options) {
        let cost = list.length * 13
        for (let i = 1; i < list.length; i++) {
          const s = segment(list[i - 1], list[i])
          cost += s.w + s.h
          for (const r of rectangles) {
            if ((i === 1 && r.id === edge.a) || (i === list.length - 1 && r.id === edge.b)) continue
            if (overlaps(s, r)) cost += 10000
          }
          if (labels.some((l) => overlaps(s, l))) cost += 650
          if (tracks.some((t) => overlaps(t, s) && s.w > s.h === t.w > t.h)) cost += 230
        }
        if (cost < best) {
          best = cost
          points = list
        }
      }
      const start = points[0],
        end = points.at(-1),
        spots = []
      for (let i = 1; i < points.length; i++) {
        const p = points[i - 1],
          q = points[i]
        tracks.push(segment(p, q))
        for (const t of [0.5, 0.3, 0.7, 0.15, 0.85]) {
          const x = p.x + t * (q.x - p.x),
            y = p.y + t * (q.y - p.y)
          const box = { x: x - width / 2 - 6, y: y - 18, w: width + 12, h: 36 }
          if (rectangles.some((r) => overlaps(r, box)) || labels.some((r) => overlaps(r, box)))
            continue
          spots.push({
            x,
            y,
            box,
            cost: Math.abs(t - 0.5) * 60 + Math.abs(i - points.length / 2) * 20
          })
        }
      }
      const anchor = spots.sort((a, b) => a.cost - b.cost)[0]
      if (anchor) labels.push(anchor.box)
      return {
        edge,
        curve: rounded(points),
        label,
        width,
        anchor,
        points,
        x1: start.x,
        y1: start.y,
        x2: end.x,
        y2: end.y
      }
    })
}
