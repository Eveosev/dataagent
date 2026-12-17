import { h, btn, icon, number, call, span, resultTitle, unit } from './common.js'
import { thumbnail } from './charts.js'

// An unbounded viewport over the selected analysis and its parent results.
// Only the layout is stored in the browser. Records and summaries stay in the workspace.
export async function showMap(drawer, ctx, current, chart) {
  const modal = document.createElement('div')
  modal.className = 'da-map'
  modal.innerHTML = '<p role="status" class="da-sub">正在读取分析记录…</p>'
  const signal = drawer('结果画布', modal, true, 'result-map')
  const chain = [current]
  const seen = new Set([current.id])
  let prev = current.parent
  while (prev && !seen.has(prev) && chain.length < 50) {
    seen.add(prev)
    let parent
    try {
      parent = await call('runs/' + prev, undefined, signal)
    } catch {
      if (signal.aborted) return
      modal.textContent = '暂时无法读取上次分析，请关闭画布后重试。'
      return
    }
    if (signal.aborted) return
    if (parent.source_id !== ctx.source.id) break
    chain.unshift(parent)
    prev = parent.parent
  }
  const storageKey = 'da.map.' + ctx.source.id
  let layout = {}
  try {
    layout = JSON.parse(localStorage.getItem(storageKey) || '{}')
  } catch {}
  modal.innerHTML = `<div class="da-map-head da-row"><small>${chain.length} 项分析</small><div class="da-actions">
    ${btn('smaller', '−', '', 'aria-label="缩小"')}<output></output>${btn('larger', '+', '', 'aria-label="放大"')}
    ${btn('fit', '适应画布')}</div></div>
    <div class="da-window" tabindex="0" aria-label="拖动画布或使用方向键平移"><div class="da-plane"></div></div>
    <div class="da-note">拖动空白处平移，拖动标题排列结果。点击图表返回相应分析。</div>`
  const frame = modal.querySelector('.da-window')
  const plane = modal.querySelector('.da-plane')
  const output = modal.querySelector('output')
  let scale = 1,
    x = 0,
    y = 0,
    drag = null
  const cards = []
  const w = 420,
    height = 350
  const place = (card) => {
    card.dom.style.transform = 'translate(' + card.left + 'px,' + card.top + 'px)'
  }
  for (const [i, item] of chain.entries()) {
    const dom = document.createElement('article')
    dom.className = 'card da-map-card' + (current.id === item.id ? ' chosen' : '')
    dom.style.width = w + 'px'
    dom.style.height = height + 'px'
    const config = item.id === current.id ? chart : item.chart
    dom.innerHTML = `<header class="card-head"><b>${i + 1}</b>${h(resultTitle(item))}${icon('more')}</header>
      <button type="button" data-act="run" data-id="${h(item.id)}"><span>${span(item.current)}</span>
        <strong>${number(item.current.total.value)} ${h(unit(item))}</strong>
        <div class="da-mini">${thumbnail(item, config, w - 40, 186)}</div>
      </button>`
    plane.append(dom)
    const pos = layout[item.id]
    const card = {
      dom,
      id: item.id,
      left: Number.isFinite(pos?.x) ? pos.x : (i % 3) * (w + 30),
      top: Number.isFinite(pos?.y) ? pos.y : Math.floor(i / 3) * (height + 30),
    }
    if (cards.some((c) => Math.abs(c.left - card.left) < 50 && Math.abs(c.top - card.top) < 50)) {
      card.left = Math.max(...cards.map((c) => c.left)) + w + 30
    }
    cards.push(card)
    place(card)
  }
  function apply() {
    plane.style.transform = `translate(${x}px,${y}px) scale(${scale})`
    output.textContent = Math.round(scale * 100) + '%'
  }
  function fit() {
    const left = Math.min(...cards.map((c) => c.left)),
      top = Math.min(...cards.map((c) => c.top))
    const width = Math.max(...cards.map((c) => c.left + w)) - left
    const h = Math.max(...cards.map((c) => c.top + height)) - top
    scale = Math.min((frame.clientWidth - 38) / width, (frame.clientHeight - 38) / h, 1.22)
    x = (frame.clientWidth - width * scale) / 2 - left * scale
    y = (frame.clientHeight - h * scale) / 2 - top * scale
    apply()
  }
  function zoom(factor, cx = frame.clientWidth / 2, cy = frame.clientHeight / 2) {
    const next = Math.min(2.5, Math.max(0.08, scale * factor))
    x = cx - (cx - x) * (next / scale)
    y = cy - (cy - y) * (next / scale)
    scale = next
    apply()
  }
  modal.addEventListener('click', (e) => {
    const b = e.target.closest('button')
    if (!b || b.dataset.id) return
    e.stopPropagation()
    const action = b.dataset.act
    if (action === 'fit') fit()
    else zoom(action === 'larger' ? 1.18 : 1 / 1.18)
  })
  frame.onpointerdown = (e) => {
    if (e.target.closest('button') || e.button !== 0) return
    const card = cards.find((c) => c.dom.contains(e.target))
    drag = { card, x: e.clientX, y: e.clientY, ox: card ? card.left : x, oy: card ? card.top : y }
    frame.setPointerCapture(e.pointerId)
  }
  frame.onpointermove = (e) => {
    if (!drag) return
    const dx = e.clientX - drag.x,
      dy = e.clientY - drag.y
    if (drag.card) {
      drag.card.left = drag.ox + dx / scale
      drag.card.top = drag.oy + dy / scale
      place(drag.card)
    } else {
      x = drag.ox + dx
      y = drag.oy + dy
      apply()
    }
  }
  frame.onpointercancel =
    frame.onpointerup =
    frame.onlostpointercapture =
      () => {
        if (drag?.card) {
          const card = drag.card
          layout[card.id] = { x: card.left, y: card.top }
          localStorage.setItem(storageKey, JSON.stringify(layout))
        }
        drag = null
      }
  frame.addEventListener(
    'wheel',
    (e) => {
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        const rect = frame.getBoundingClientRect()
        zoom(Math.exp(-e.deltaY * 0.01), e.clientX - rect.left, e.clientY - rect.top)
      }
    },
    { passive: false },
  )
  frame.onkeydown = (e) => {
    if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', '+', '-'].includes(e.key)) return
    e.preventDefault()
    if (e.key === '+' || e.key === '-') zoom(e.key === '+' ? 1.18 : 1 / 1.18)
    else {
      x += e.key === 'ArrowRight' ? -48 : e.key === 'ArrowLeft' ? 48 : 0
      y += e.key === 'ArrowDown' ? -48 : e.key === 'ArrowUp' ? 48 : 0
      apply()
    }
  }
  fit()
  const resize = new ResizeObserver(fit)
  resize.observe(frame)
  signal.addEventListener('abort', () => resize.disconnect(), { once: true })
}
