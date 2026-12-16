import { h, icon, btn, badge, block, call, number } from './common.js'

const roles = { detail: '明细', summary: '汇总', lookup: '对照', notes: '说明', unknown: '数据' }
const modes = { local: '本地识别', model: 'AI 探索', manual: '手动调整' }
const title = (book, id) => book.sheets[id - 1].title
const goal = (value = '') =>
  `<input name="goal" aria-label="分析目标" maxlength="500" value="${h(value)}" placeholder="想分析什么？例如，按渠道看实际销售额">`
const boundary = (platform) => `默认向 ${h(platform.model_name)} 发送目标、可见表名、推测的表头和结构统计。`
export function workbookOptions(platform) {
  if (!platform.model)
    return `<label class="da-x-check"><input type="checkbox" name="review">导入单张 Excel 时也先看预览</label>
    <p class="da-sub">多张工作表会自动进入预览。<button type="button" class="da-x-link" data-act="settings">配置模型 API</button> 后，可以用 AI 探索表间关系和数据范围。</p>`
  return `<label class="da-x-check"><input type="checkbox" name="auto">上传时用 AI 探索 Excel</label>
  <div class="da-x-auto">${goal()}<p class="da-sub">${boundary(platform)} 不发送文件和样本行。</p></div>
  <p class="da-sub da-x-default">默认在本机查看工作簿结构，也可以预览后再请 AI 探索。</p>`
}

function steps(report) {
  if (!report.steps.length) return ''
  const lines = report.steps.map((s) => {
    const where = h(title(report, s.sheet)) + ' · ' + h(s.range)
    const r = s.result
    if (s.action === 'check_total')
      return (
        where +
        '　' +
        (r.matches === true
          ? '末行与前面数值之和相等'
          : r.matches === false
            ? '末行与前面数值之和不同'
            : h(r.reason))
      )
    if (s.action === 'compare')
      return `${where} 与 ${h(title(report, s.other_sheet))} · ${h(s.other_range)}　${number(r.shared)} 个共同值，右列${r.right_unique ? '无重复' : '未确认唯一'}`
    return where + `　已查看 ${r.observed_rows.length} 行的结构`
  })
  return `<details class="da-x-steps"><summary>查看 ${lines.length} 次本机检查</summary><ul>${lines.map((line) => `<li>${line}</li>`).join('')}</ul></details>`
}

export function workbookReport({ source: s, workbook: book }) {
  if (!book || !s.region) return ''
  const main = s.id === book.sources[0].id
  return `<div class="da-workbook">
    <div>${icon('layers')}<strong>${h(s.worksheet)} · ${h(s.region.range)}</strong>${badge(modes[book.mode])}
    ${s.region.role !== 'unknown' ? badge(roles[s.region.role]) : ''}<span class="da-sub">本次导入 ${book.sources.length} 个独立区域</span></div>
    ${book.mode !== 'local' ? `<p>${h(book.summary)}</p>` : ''}
    ${s.region.reason ? `<p class="da-sub">${h(s.region.reason)}</p>` : ''}
    ${steps(book)}
    ${main && book.questions.length ? `<div class="da-x-questions">${book.questions.map((q) => btn('new', q, 'spark', 'data-question="' + h(q) + '"')).join('')}</div>` : ''}
  </div>`
}

function grid(area) {
  const cols = area.fields.slice(0, 12)
  const row = (item, excluded = false) => `<tr ${excluded ? 'class="da-x-omitted"' : ''}>
    <th scope="row">${item.row}${excluded ? ' · 未选' : ''}</th>${item.values.map((v) => `<td>${v == null ? '<span class="da-sub">—</span>' : h(v)}</td>`).join('')}</tr>`
  return `<div class="da-scroll"><table class="da-grid da-left" aria-label="数据预览">
    <thead><tr><th>行号</th>${cols.map((v) => `<th>${h(v)}</th>`).join('')}</tr></thead>
    <tbody>${area.sample.map((item) => row(item)).join('')}${area.after.map((item) => row(item, true)).join('')}</tbody>
  </table></div>
  <small>${area.rows > area.sample.length ? '显示首尾样本，' : ''}${area.fields.length > cols.length ? '仅展示前 12 列，' : ''}行号对应原工作表。${area.after.length ? '灰色行位于当前区域之外。' : ''}</small>`
}

function selection(book, selected, current, primary) {
  const rows = book.regions.map((area, i) => {
    const label = h(title(book, area.sheet))
    return `<div class="da-x-item ${i === current ? 'current' : ''}">
      <input type="checkbox" aria-label="导入 ${label} ${area.range}" data-include="${i}" ${selected.has(i) ? 'checked' : ''}>
      <button type="button" aria-pressed="${current === i}" data-region="${i}">
      <span>${label}${i === primary ? `<em>优先分析</em>` : ''}</span>
      <small>${h(area.range)} · ${number(area.rows)} 行${area.role !== 'unknown' ? ' · ' + roles[area.role] : ''}</small>
      </button></div>`
  })
  const ignored = book.sheets.filter((s) => !s.range)
  return `<div class="da-x-list">${rows.join('')}</div>${ignored.length ? `<details><summary>跳过 ${ignored.length} 张表</summary>${ignored.map((s) => `<p>${h(s.title)} · ${s.state === 'hidden' ? '隐藏，未读取' : '空白'}</p>`).join('')}</details>` : ''}`
}

function preview(book, current, primary) {
  const area = book.regions[current],
    sheet = book.sheets[area.sheet - 1]
  const hint = area.possible_total
  return `<div class="da-x-heading"><h3>${h(sheet.title)}</h3>${badge(roles[area.role])}
      <small>${number(area.rows)} 行 · ${number(area.fields.length)} 列</small>
      ${current !== primary ? '<button type="button" class="da-x-link" data-priority>优先分析这张表</button>' : ''}</div>
    <p>${h(area.reason)}</p>
    ${hint ? `<div class="da-x-sum">第 ${hint.row} 行的「${h(hint.fields.slice(0, 2).join('、'))}」与上方合计相等，可能重复统计。<button type="button" class="da-x-link" data-exclude>排除末行</button></div>` : ''}
    ${sheet.missing || sheet.cached ? `<p class="da-caution">此表有 ${sheet.cached} 个公式使用已保存的值，不会重算。${sheet.missing ? `${sheet.missing} 个单元格缺少有效缓存或报错，相关列暂停计算。` : ''}</p>` : ''}
    <form class="da-x-adjust">
      <label>数据区域<input name="address" value="${h(area.range)}" required spellcheck="false"></label>
      <label>表头行数<input name="headers" value="${area.header_rows}" required min="0" type="number"></label>
      <button class="da-btn" disabled>更新预览</button>
    </form>
    <small>原表范围 ${h(sheet.range)}，无表头时填 0。</small>
    ${grid(area)}`
}

function modelForm(platform, opts) {
  const refresh = '<button type="button" class="da-x-link" data-refresh>刷新配置</button>'
  if (!platform.model)
    return `<p class="da-sub">当前在本机探索。要用 AI 判断表间关系，可先<a class="da-x-link" href="/#settings" target="_blank" rel="noopener noreferrer">配置模型 API</a>，再回到这里${refresh}。</p>`
  return `<form class="da-x-goal">
    <div>${goal(opts.goal)}
      <button class="da-btn">${icon('spark')}AI 探索</button>
    </div>
    <div><small>${boundary(platform)} ${refresh}</small>
      <label class="da-x-check"><input type="checkbox" name="samples" ${opts.samples ? 'checked' : ''}>允许发送少量样本值</label>
    </div>
  </form>`
}

export async function exploreWorkbook(
  initial,
  { drop, dialog, drawer, platform, safe, imported, updateModel },
) {
  const path = 'workbooks/' + initial.key
  let finished = false
  const discard = () => {
    window.removeEventListener('pagehide', discard)
    if (!finished) fetch('/api/' + path, { method: 'DELETE', keepalive: true }).catch(() => {})
    finished = true
  }
  if (!drop?.isConnected || !dialog.open) return discard()
  dialog.addEventListener('close', discard, { once: true })
  window.addEventListener('pagehide', discard, { once: true })
  const host = drop.parentNode
  const opts = { goal: host.querySelector('[name=goal]')?.value || '', samples: false }
  const auto = host.querySelector('[name=auto]')?.checked
  const sheet = initial.sheets[0],
    first = initial.regions[0]
  const simple =
    initial.sheets.length === 1 &&
    sheet.range === first.range &&
    first.header_rows === 1 &&
    !first.possible_total &&
    !initial.review_note &&
    !sheet.cached &&
    !sheet.missing
  if (simple && !platform.model && !host.querySelector('[name=review]')?.checked) {
    drop.querySelector('strong').textContent = '正在生成数据快照…'
    try {
      const next = await call(path + '/import', { version: initial.version })
      finished = true
      return await imported(next)
    } finally {
      discard()
    }
  }

  const node = block('')
  node.classList.add('da-explore')
  let book = initial,
    selected,
    current,
    primary
  const el = (selector) => node.querySelector(selector)
  const show = (data) => {
    book = data
    selected = new Set(book.regions.flatMap((area, i) => (area.include ? [i] : [])))
    current = primary = selected.values().next().value
    render()
  }
  const perform = async (label, action) => {
    const message = el('.da-x-status')
    message.classList.remove('error')
    message.textContent = label
    node.setAttribute('aria-busy', 'true')
    for (const control of node.querySelectorAll('input,button:not(:disabled)')) {
      control.disabled = true
      control.dataset.suspended = ''
    }
    try {
      await action()
      message.textContent = ''
    } catch (error) {
      if (!finished) {
        message.textContent = error.message.includes('预览')
          ? error.message
          : error.message + '。当前预览已保留。'
        message.classList.add('error')
      } else throw error
    } finally {
      node.removeAttribute('aria-busy')
      for (const control of node.querySelectorAll('[data-suspended]')) {
        control.disabled = false
        delete control.dataset.suspended
      }
    }
  }
  const ai = () =>
    perform('AI 正在查看各表结构，核对分析范围…', async () => {
      const stop = document.createElement('button')
      stop.type = 'button'
      stop.className = 'da-x-link'
      stop.textContent = '停止探索'
      stop.onclick = async () => {
        stop.disabled = true
        stop.textContent = '正在停止…'
        try {
          await call(path + '/stop', {})
        } catch {
          stop.disabled = false
          stop.textContent = '重试停止'
        }
      }
      el('.da-x-status').after(stop)
      try {
        const next = await call(path + '/explore', {
          goal: opts.goal,
          model_revision: platform.model_revision,
          include_samples: opts.samples,
        })
        if (next.notice) throw new Error(next.notice)
        if (!finished) show(next)
      } finally {
        stop.remove()
      }
    })
  function render() {
    node.innerHTML = `<header class="da-x-head">
        <h3>${h(book.name)}</h3><small>${book.sheets.length} 张工作表</small>${badge(modes[book.mode])}
        ${book.mode !== 'local' ? '<button class="da-x-link" data-local>恢复本地识别</button>' : ''}
      </header>
      ${modelForm(platform, opts)}
      ${book.review_note ? `<p class="da-caution">${h(book.review_note)}</p>` : ''}
      <section class="da-x-summary"><div>${icon(book.mode === 'model' ? 'spark' : 'layers')}<span>${h(book.summary)}</span></div>${steps(book)}</section>
      <div class="da-x-body">
        <aside>${selection(book, selected, current, primary)}</aside>
        <section class="da-x-panel">${preview(book, current, primary)}</section>
      </div>
      <footer><div><span class="da-x-status" role="status"></span>
        <small>${book.previous ? '优先分析的区域将作为上一版的新快照。' : ''}每个区域独立保存，不自动合并。</small></div>
        <button class="da-btn primary" data-save ${!selected.size ? 'disabled' : ''}>导入 ${selected.size} 个区域</button></footer>`
    el('[data-refresh]').onclick = () =>
      safe(() =>
        perform('正在检查模型配置…', async () => {
          const state = await call('settings/model')
          updateModel(state)
          opts.samples = false
          render()
          el('.da-x-status').textContent = state.ready
            ? '已加载模型配置。点击「AI 探索」开始。'
            : '还没有可用的模型，请先检查设置。'
        }),
      )
    const form = el('.da-x-goal')
    if (form) {
      form.oninput = () => {
        opts.goal = form.elements.goal.value
        opts.samples = form.elements.samples.checked
      }
      form.onsubmit = (e) => {
        e.preventDefault()
        safe(ai)
      }
    }
    if (el('[data-local]'))
      el('[data-local]').onclick = () =>
        safe(() => perform('正在恢复…', async () => show(await call(path + '/local', {}))))
    const redraw = (selector) => {
      const list = el('.da-x-list')
      const { scrollTop, scrollLeft } = list
      render()
      el('.da-x-list').scrollTo(scrollLeft, scrollTop)
      el(selector)?.focus({ preventScroll: true })
    }
    for (const button of node.querySelectorAll('[data-region]'))
      button.onclick = () => {
        current = Number(button.dataset.region)
        redraw(`[data-region="${current}"]`)
      }
    for (const input of node.querySelectorAll('[data-include]'))
      input.onchange = () => {
        const i = Number(input.dataset.include)
        if (input.checked) selected.add(i)
        else selected.delete(i)
        if (!selected.has(primary)) primary = selected.values().next().value
        redraw(`[data-include="${i}"]`)
      }
    if (el('[data-priority]'))
      el('[data-priority]').onclick = () => {
        selected.add(current)
        primary = current
        redraw(`[data-region="${current}"]`)
      }
    const adjust = el('.da-x-adjust')
    if (el('[data-exclude]'))
      el('[data-exclude]').onclick = () => {
        adjust.elements.address.value = book.regions[current].possible_total.without
        adjust.oninput()
        adjust.requestSubmit()
      }
    adjust.oninput = () => {
      const dirty =
        adjust.elements.address.value !== book.regions[current].range ||
        adjust.elements.headers.value !== String(book.regions[current].header_rows)
      adjust.querySelector('button').disabled = !dirty
      for (const element of node.querySelectorAll(
        '[data-exclude],[data-priority],[data-region],[data-include]',
      ))
        element.disabled = dirty
      el('[data-save]').disabled = dirty || !selected.size
      el('.da-x-status').textContent = dirty ? '请先更新预览，再导入。' : ''
    }
    adjust.onsubmit = (e) => {
      e.preventDefault()
      safe(() =>
        perform('正在核对范围…', async () => {
          book = await call(path + '/adjust', {
            version: book.version,
            index: current,
            range: adjust.elements.address.value.trim(),
            header_rows: Number(adjust.elements.headers.value),
          })
          render()
        }),
      )
    }
    el('[data-save]').onclick = () =>
      safe(() =>
        perform('正在本机生成数据快照…', async () => {
          const data = { version: book.version, primary }
          if (book.regions.some((r, i) => r.include !== selected.has(i))) data.selected = [...selected]
          const next = await call(path + '/import', data)
          finished = true
          await imported(next)
        }),
      )
  }
  show(initial)
  drawer('探索工作簿', node, true)
  if (auto) await ai()
}
