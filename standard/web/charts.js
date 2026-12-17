import { h, tick, number, pct, label, quality, contrast, unit } from './common.js'

function axis(lo, hi) {
  if (hi === lo) hi = lo + 1
  const target = (hi - lo) / 5
  const order = 10 ** Math.floor(Math.log10(target))
  const step = order * ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((v) => v * order >= target) || 10)
  const start = Math.floor(lo / step)
  const end = Math.ceil(hi / step)
  return Array.from({ length: end - start + 1 }, (_, i) => (i + start) * step)
}

const shortening = (s, len) => (Array.from(s).length > len ? Array.from(s).slice(0, len).join('') + '…' : s)

export function svgPlot(r, chart, width, height, compact = false) {
  const count = chart.points.length
  if (!count) return ''
  const points = r.rows.slice(chart.chart === 'line' ? chart.omitted : 0).slice(0, count)
  const narrow = width < 430
  const base = !!r.prior
  const line = chart.chart === 'line'
  const data = points.flatMap((p) => [p.value, p.base]).filter(Number.isFinite)
  if (!data.length) return '<p class="da-sub">本次汇总没有非空值</p>'
  const ticks = axis(Math.min(chart.domain[0], ...data), Math.max(chart.domain[1], ...data))
  const left = Math.max(...ticks.map((t) => tick(t).length)) * 7 + 18
  const w = width - left - 10
  const head = 16
  const inner = height - head - 36
  const y = (v) => head + ((ticks.at(-1) - v) / (ticks.at(-1) - ticks[0])) * inner
  const step = w / count
  const center = (i) => left + step * (i + 0.5)
  const bar = Math.min(base ? 36 : 57, step * (base ? 0.31 : 0.58))
  const gap = Math.min(5, step * 0.06)
  const labels = Math.max(1, Math.ceil((narrow ? 46 : 68) / step))
  const font = compact || narrow ? 11 : 12
  const txt = (x, y, label, anchor = 'middle', attr = '') =>
    '<text x="' + x + '" y="' + y + '" text-anchor="' + anchor + '" ' + attr + '>' + h(label) + '</text>'
  let svg =
    '<svg class="da-plot" width="100%" height="100%" viewBox="0 0 ' +
    width +
    ' ' +
    height +
    '" font-size="' +
    font +
    '" role="group" aria-label="' +
    (line ? '趋势折线图' : '分组柱状图') +
    '">'
  for (const t of ticks) {
    const pos = y(t)
    svg +=
      '<path class="' +
      (t === 0 ? 'axis' : 'gridline') +
      '" d="M' +
      left +
      ' ' +
      pos +
      'h' +
      w +
      '"/>' +
      txt(left - 10, pos + 4, tick(t), 'end')
  }
  const paths = ['', '']
  for (let i = 0; i < count; i++) {
    const row = points[i]
    const x = center(i)
    const name = label(row)
    if (i % labels === 0) {
      const convert = r.plan.bucket === 'month' && narrow ? name.replace(/^\d{2}/, '') : name
      svg += txt(
        x,
        height - 10,
        shortening(convert, Math.max(3, Math.floor((step * labels - 6) / (narrow ? 9 : 10)))),
      )
    }
    for (const k of base ? [1, 0] : [0]) {
      const value = k ? row.base : row.value
      const cls = k ? 'baseline' : 'actual'
      if (value == null) continue
      const cy = y(value)
      if (line) {
        const joined = i > 0 && points[i - 1][k ? 'base' : 'value'] != null
        paths[k] += (joined ? 'L' : 'M') + x + ' ' + cy
        svg +=
          '<circle class="' + cls + '" cx="' + x + '" cy="' + cy + '" r="' + (step < 13 ? 2.2 : 3.8) + '"/>'
      } else {
        const x0 = base ? x + (k ? gap / 2 : -bar - gap / 2) : x - bar / 2
        const top = Math.min(y(0), cy)
        const size = Math.max(1, Math.abs(y(0) - cy))
        svg +=
          '<rect class="' +
          cls +
          '" x="' +
          x0 +
          '" y="' +
          top +
          '" width="' +
          bar +
          '" height="' +
          size +
          '" rx="' +
          Math.min(4, size / 3, bar / 5) +
          '"/>'
      }
    }
  }
  if (line)
    paths.forEach((d, i) => {
      if (d) svg += '<path d="' + d + '" class="trend ' + (i ? 'prior' : '') + '"/>'
    })
  if (!compact)
    points.forEach((p, i) => {
      const summary =
        label(p) +
        '，本期 ' +
        number(p.value, 6) +
        (base ? '，比较期 ' + number(p.base, 6) + '，变化 ' + pct(p.change) : '')
      svg +=
        '<rect class="da-hit" data-point="' +
        i +
        '" role="button" aria-label="' +
        h(summary) +
        '" tabindex="0" x="' +
        (left + step * i) +
        '" y="' +
        head +
        '" height="' +
        inner +
        '" width="' +
        step +
        '"/>'
    })
  return svg + '</svg>'
}

export function thumbnail(r, chart, width, height) {
  if (!r.rows.length) return '<span class="da-sub">没有匹配记录</span>'
  if (chart.chart !== 'table') return svgPlot(r, chart, width, height, true)
  const rows = r.rows.slice(0, 4)
  return `<span class="da-mini-rows">
    <strong>${h(r.plan.group || '分组')}</strong><strong>本期</strong>
    ${rows.map((p) => `<span>${h(label(p))}</span><span>${number(p.value, 6)}</span>`).join('')}
    ${rows.length < r.rows.length ? `<small>前 ${rows.length} / ${number(r.rows.length)} 组</small>` : ''}
  </span>`
}

export function dataTable(r) {
  const hasBase = !!r.prior
  const head = ['分组', '本期' + (unit(r) ? '（' + unit(r) + '）' : '')]
  if (hasBase) head.push('比较期', contrast(r.plan))
  head.push('有效 / 匹配')
  return (
    '<div class="da-scroll"><table class="da-grid"><thead><tr>' +
    head.map((t) => '<th>' + h(t) + '</th>').join('') +
    '</tr></thead><tbody>' +
    r.rows
      .slice(0, 200)
      .map(
        (row) =>
          '<tr><td>' +
          h(label(row)) +
          '</td><td>' +
          number(row.value, 6) +
          '</td>' +
          (hasBase
            ? '<td>' +
              number(row.base, 6) +
              '</td><td class="' +
              quality(row.change) +
              '">' +
              pct(row.change) +
              '</td>'
            : '') +
          '<td>' +
          row.used +
          ' / ' +
          row.rows +
          '</td></tr>',
      )
      .join('') +
    '</tbody></table></div>'
  )
}

export function mountPlot(target, r, chart, onPoint, mark, selection) {
  const stop = () => {}
  if (!target || !r.rows.length) return stop
  const offset = chart.chart === 'line' ? chart.omitted : 0
  function highlight() {
    if (!selection) return
    for (const el of target.querySelectorAll('[data-point]')) {
      const active = r.rows[Number(el.dataset.point) + offset] === selection.point
      el.setAttribute('aria-pressed', String(active))
      el.closest('tr')?.classList.toggle('da-co-mark', active)
    }
  }
  function select(point) {
    if (selection) {
      selection.point = point
      highlight()
    }
    onPoint(point)
  }
  if (chart.chart === 'table') {
    target.innerHTML = dataTable(r)
    if (onPoint && ((r.plan.group && !r.plan.bucket) || (selection && r.plan.bucket))) {
      target.querySelectorAll('tbody tr').forEach((row, index) => {
        const label = row.cells[0]
        const button = document.createElement('button')
        button.className = 'da-text-btn'
        button.textContent = label.textContent
        button.dataset.point = index
        button.onclick = () => select(r.rows[index])
        label.replaceChildren(button)
        if (mark != null && r.rows[index].label === mark) row.classList.add('da-co-mark')
      })
      highlight()
    }
    return stop
  }
  const tip = document.createElement('div')
  tip.className = 'da-hint'
  tip.hidden = true
  function draw() {
    const height = target.clientHeight
    const width = target.clientWidth
    if (width < 50 || height < 60) return
    const min = chart.chart === 'bar' ? chart.points.length * 43 + 62 : 0
    const plotWidth = Math.max(min, width)
    target.innerHTML =
      '<div class="da-plot-frame" style="width:' +
      plotWidth +
      'px">' +
      svgPlot(r, chart, plotWidth, height - 2) +
      '</div>'
    target.append(tip)
    highlight()
    if (mark != null || selection?.point) {
      const index =
        (selection ? r.rows.indexOf(selection.point) : r.rows.findIndex((p) => p.label === mark)) - offset
      const hit = target.querySelector('[data-point="' + index + '"]')
      if (hit) {
        if (!selection) hit.classList.add('da-co-mark')
        const left = Number(hit.getAttribute('x'))
        const w = Number(hit.getAttribute('width'))
        if (left < target.scrollLeft || left + w > target.scrollLeft + width)
          target.scrollLeft = Math.max(0, left + w / 2 - width / 2)
      }
    }
  }
  const observer = new ResizeObserver(draw)
  observer.observe(target)
  function event(e) {
    const hit = e.target.closest('[data-point]')
    if (e.type === 'mouseleave' || e.type === 'focusout' || !hit) {
      tip.hidden = true
      return
    }
    const p = r.rows[Number(hit.dataset.point) + offset]
    if (e.type === 'click' || (e.type === 'keydown' && ['Enter', ' '].includes(e.key))) {
      e.preventDefault()
      tip.hidden = true
      select(p)
      return
    }
    if (e.type === 'keydown') return
    const pos = hit.getBoundingClientRect(),
      box = target.getBoundingClientRect()
    tip.innerHTML =
      '<strong>' +
      h(label(p)) +
      '</strong><div>本期　' +
      number(p.value, 6) +
      ' ' +
      h(unit(r)) +
      '</div>' +
      (r.prior
        ? '<div>比较期　' +
          number(p.base, 6) +
          '</div><div>' +
          contrast(r.plan) +
          '　' +
          pct(p.change) +
          '</div>'
        : '') +
      '<small>' +
      p.used +
      ' 条有效记录</small>'
    tip.hidden = false
    const x = pos.left - box.left + pos.width / 2
    tip.style.left =
      target.scrollLeft +
      Math.max(
        4,
        Math.min(box.width - tip.offsetWidth - 6, x + (x > box.width / 2 ? -tip.offsetWidth - 12 : 12)),
      ) +
      'px'
    tip.style.top = '4px'
  }
  const events = ['focusin', 'focusout', 'mousemove', 'mouseleave', 'click', 'keydown']
  events.forEach((name) => target.addEventListener(name, event))
  draw()
  return () => {
    observer.disconnect()
    events.forEach((name) => target.removeEventListener(name, event))
  }
}
