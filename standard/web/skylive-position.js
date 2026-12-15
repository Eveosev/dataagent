// Anchor to the chart's comparison row. The overlay never participates in the desk grid.
const clamp = (n, a, b) => Math.max(a, Math.min(n, b))
const rect = (selector) => document.querySelector(selector)?.getBoundingClientRect()
const place = (node, x, y) => {
  node.style.left = Math.round(x) + 'px'
  node.style.top = Math.round(y) + 'px'
}

export class SkyPosition {
  constructor(node, grip, card) {
    this.node = node
    this.card = card
    this.events = new AbortController()
    const { signal } = this.events
    this.request = () => {
      if (!this.frame)
        this.frame = requestAnimationFrame(() => {
          this.frame = 0
          this.layout()
        })
    }
    this.observer = new ResizeObserver(this.request)
    for (const el of [node, card]) this.observer.observe(el)
    for (const target of [window, window.visualViewport]) {
      target?.addEventListener('resize', this.request, { signal })
      target?.addEventListener('scroll', this.request, { signal, capture: true, passive: true })
    }
    const reset = () => {
      this.moved = null
      this.layout()
    }
    this.reset = reset
    for (const handle of grip) {
      handle.ondblclick = reset
      handle.onpointerdown = (e) => {
        if (!e.isPrimary || e.button !== 0) return
        this.dragged = false
        const box = node.getBoundingClientRect()
        handle.setPointerCapture(e.pointerId)
        handle.onpointermove = (move) => {
          if (!handle.hasPointerCapture(move.pointerId)) return
          const dx = move.clientX - e.clientX,
            dy = move.clientY - e.clientY
          if (!this.dragged && Math.hypot(dx, dy) < 5) return
          this.dragged = true
          this.moved = { right: box.right + dx, center: box.top + box.height / 2 + dy }
          this.layout()
        }
        handle.onlostpointercapture = () => (handle.onpointermove = null)
      }
      handle.addEventListener('click', (e) => {
        if (this.dragged && e.detail) {
          this.dragged = false
          e.stopPropagation()
        }
      })
    }
    this.bind()
  }

  bind() {
    if (this.chart) this.observer.unobserve(this.chart)
    this.chart = document.querySelector('.da-chart') || document.querySelector('.da-result')
    if (this.chart) this.observer.observe(this.chart)
    this.request()
  }

  layout() {
    const { node, card } = this
    const area = rect('.da-result')
    const basis = rect('.da-basis')
    const mobile = innerWidth < 700
    const view = window.visualViewport
    const left = (view?.offsetLeft || 0) + 8
    const top = (view?.offsetTop || 0) + 8
    const right = left + (view?.width || innerWidth) - 16
    const bottom = top + (view?.height || innerHeight) - 16
    const pop = node.querySelector('.sky-pop:not([hidden])')
    const w = node.offsetWidth,
      h = node.offsetHeight
    const x = this.moved?.right ?? (area?.width ? area.right - (mobile ? 14 : 27) : right - 6)
    const center = this.moved?.center ?? (basis?.width ? basis.top - (mobile ? 24 : 30) : bottom - 46)
    const y = h > 60 && !this.moved ? center + 22 - h : center - h / 2
    const minY = top + (pop ? pop.offsetHeight + 10 : 0)
    place(node, clamp(x - w, left, right - w), clamp(y, Math.min(minY, bottom - h), bottom - h))
    if (pop) {
      pop.style.right = Math.min(0, node.getBoundingClientRect().right - left - pop.offsetWidth) + 'px'
    }
    if (card.hidden) return
    const chart = rect('.da-chart')
    const mark = rect('.da-co-mark')
    const control = rect('.da-co-target')
    const pw = card.offsetWidth,
      ph = card.offsetHeight
    const dock = node.getBoundingClientRect()
    let cx = dock.right - pw,
      cy = dock.top - ph - 12
    if (chart?.width && card.classList.contains('sky-guidance')) {
      const legend = rect('.da-legend'),
        types = rect('.da-types')
      const mid = mark?.width ? mark.left + mark.width / 2 : chart.left + chart.width / 2
      const gutter = 12
      const room = types.left - legend.right - gutter * 2
      if (control && !mark) {
        cx = control.left + (control.width - pw) / 2
        cy = control.top - ph - 12
        if (cy < top + 48) cy = control.bottom + 12
      } else if (room >= pw) {
        cx = clamp(mid - pw / 2, legend.right + gutter, types.left - gutter - pw)
        cy = rect('.da-summary').bottom + 8
      } else {
        cx = clamp(mid - pw / 2, chart.left, chart.right - pw)
        cy = chart.top + 2
      }
      if (
        mark &&
        !control &&
        mark.right > cx &&
        mark.left < cx + pw &&
        mark.top < cy + ph &&
        chart.width - pw > mark.width + 18
      ) {
        if (mid < chart.left + chart.width / 3) cx = Math.min(chart.right - pw, mark.right + 8)
        if (mid > chart.right - chart.width / 3) cx = Math.max(chart.left, mark.left - pw - 8)
      }
    }
    if (cy + ph > dock.top - 6 && cy < dock.bottom && cx + pw > dock.left && cx < dock.right)
      cy = dock.top - ph - 12
    place(card, clamp(cx, left, right - pw), clamp(cy, top, bottom - ph))
  }

  close() {
    this.observer.disconnect()
    this.events.abort()
    cancelAnimationFrame(this.frame)
  }
}
