import { h, number, unit, span, contrast, pct, quality, call, label, resultTitle } from './common.js'
import { mountPlot } from './charts.js'
import { proof, historicalProof, query, records, focusPoint } from './details.js'

// One Studio drawer, pinned to the result that was clicked. Switching sections
// never changes the workbench chart, live focus, draft or saved analysis.
export function showResult(drawer, { source, result, chart, live, origin, view = 'graph', point }) {
  const historical = !!origin
  const preview = !historical && !!live?.preview
  const saved = !historical && !preview
  const tabs = [
    ['graph', '图表'],
    ['proof', '分析依据'],
  ]
  if (saved) tabs.push(['evidence', '来源明细'], ['sql', 'SQL'])
  const root = document.createElement('div')
  root.className = 'da-inspect'
  root.innerHTML = `<div class="drawer-tabs" role="group" aria-label="分析详情视图">
    ${tabs.map(([key, name]) => `<button type="button" data-section="${key}" aria-pressed="false">${name}</button>`).join('')}
    </div><div class="da-inspect-body"></div>`
  const body = root.lastElementChild
  const buttons = [...root.querySelectorAll('[data-section]')]
  const signal = drawer(resultTitle(result), root, false, 'chat-evidence')
  const scroll = root.closest('.drawer-content')
  let unplot,
    request = 0
  let page = { scope: 'current', offset: 0 }
  signal.addEventListener('abort', () => unplot?.(), { once: true })

  function graph() {
    const { current, prior } = result
    const note = [origin || (preview ? '预览 · 未保存' : ''), source.name, source.table]
      .filter(Boolean)
      .join(' · ')
    body.innerHTML = `<section class="card da-result-figure" aria-label="图表详情">
      <header class="card-head"><div>
        <p class="da-sub">${h(note)} · ${span(current)}</p>
        <strong>${number(current.total.value)} ${h(unit(result))}</strong>
        ${prior ? `<span class="da-delta ${quality(result.change)}">${contrast(result.plan)} ${pct(result.change)}</span>` : ''}
      </div></header>
      ${prior && chart.chart !== 'table' ? `<div class="da-legend"><span><i></i>本期</span><span><i class="base"></i>比较期　${span(prior)}</span></div>` : ''}
      ${result.rows.length ? `<div class="da-chart" data-chart="${chart.chart}"></div>` : '<p class="da-sub">当前条件没有匹配记录。</p>'}
      ${chart.omitted ? `<p class="da-note">显示${chart.chart === 'line' ? '末尾' : '前'} ${chart.points.length} / ${chart.total} 组</p>` : ''}
    </section>`
    const plot = body.querySelector('.da-chart')
    function choose(row) {
      point = row
      const card = focusPoint(result, point, live, historical)
      card.classList.add('card', 'da-point')
      card.setAttribute('aria-label', '分组详情 · ' + label(row))
      card.setAttribute('aria-live', 'polite')
      body.querySelector('.da-point')?.remove()
      body.append(card)
      const index = result.rows.indexOf(point)
      for (const action of card.querySelectorAll('[data-act=focus], [data-act=drill]')) {
        action.dataset.position = index
        action.dataset.result = result.id
      }
    }
    unplot = mountPlot(plot, result, chart, choose, null, { point })
    if (point) choose(point)
  }

  async function show(section, data = {}, focus = false) {
    const selected = buttons.find((b) => b.dataset.section === section)
    if (!selected || signal.aborted) return
    const revision = ++request
    unplot?.()
    unplot = null
    for (const b of buttons) b.setAttribute('aria-pressed', String(b === selected))
    scroll.scrollTop = 0
    if (focus) selected.focus({ preventScroll: true })
    selected.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    if (section === 'graph') return graph()
    let card
    if (section === 'proof')
      card = historical ? historicalProof(source, result) : proof(source, result, preview)
    if (section === 'sql') card = query(result)
    if (section === 'evidence') {
      if (data.scope) page = { scope: data.scope, offset: Number(data.offset || 0) }
      const { scope, offset } = page
      body.innerHTML = '<p role="status" class="da-note">正在读取明细…</p>'
      try {
        const info = await call(
          'runs/' + result.id + '/evidence?' + new URLSearchParams({ scope, offset }),
          undefined,
          signal,
        )
        if (signal.aborted || request !== revision) return
        card = records(info, scope)
      } catch {
        if (signal.aborted || request !== revision) return
        body.innerHTML =
          '<p role="alert" class="da-caution">无法读取这页明细，请重试。</p><button type="button" class="control" data-section="evidence">重试</button>'
        return
      }
    }
    card.classList.add('card', 'da-result-info')
    body.replaceChildren(card)
  }

  root.addEventListener('click', (event) => {
    const button = event.target.closest('button')
    if (!button || button.disabled) return
    const section = button.dataset.section || button.dataset.act
    if (!tabs.some(([key]) => key === section)) return
    event.stopPropagation()
    show(section, button.dataset, true)
  })
  show(view)
}
