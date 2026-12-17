import { mountStudio } from '/studio-ui/studio.js'
import { Collaborator } from './collaborate.js'
import { Live } from './live.js'
import { h, icon, block, option, call, tool, btn, skyBtn, skyIcon, number } from './common.js'
import { traces } from './traces.js'
import { desk } from './desk.js'
import { mountPlot } from './charts.js'
import * as pages from './pages.js'
import * as details from './details.js'
import { editor, confirmForm } from './editor.js'
import { settings } from './settings.js'
import { showMap } from './map.js'
import { showResult } from './result-drawer.js'
import { exploreWorkbook, workbookOptions } from './explore.js'

const fragment = new URLSearchParams(location.hash.slice(1))
const access = fragment.get('access')
const nav = [
  { id: 'analysis', label: '分析工作台', icon: 'spark' },
  { id: 'data', label: '数据来源', icon: 'database' },
  { id: 'metrics', label: '业务口径', icon: 'review' },
  { id: 'board', label: '收藏看板', icon: 'layers' },
  { id: 'traces', label: '追踪记录', icon: 'trace' },
  { id: 'settings', label: '设置', icon: 'settings', footer: true },
]
const page = access ? fragment.get('page') : location.hash.slice(1)
const legacyPlatform = ['platform', 'settings/platform'].includes(page)
const initial =
  legacyPlatform || page === 'settings/duplex' ? 'settings' : nav.find((n) => n.id === page)?.id || 'analysis'
if (access) history.replaceState(null, '', location.pathname)
const ui = mountStudio(document.querySelector('#app'), {
  brand: 'DataAgent',
  caption: 'AgentCPM Studio',
  nav,
  current: initial,
  onNavigate: (id) => safe(() => navigate(id)),
})
const v = ui.view
let drawerLife
ui.drawer.addEventListener('close', () => {
  if (ui.drawer.open) return
  drawerLife?.abort()
  ui.drawer.querySelector('.drawer-content').replaceChildren()
  delete ui.drawer.dataset.drawerType
  ui.drawer.classList.remove('da-wide')
})
let index,
  ctx,
  r,
  chart,
  boardItems,
  checks,
  mode = initial,
  settingsDraft = '',
  traceId = null,
  co,
  live,
  mobile = 'result',
  unmount = () => {},
  timer,
  busy = false
const src = (suffix = '') => 'sources/' + ctx.source.id + suffix
const rid = (suffix = '') => 'runs/' + r.id + suffix
const by = (selector) => document.querySelector(selector)
const toast = by('.da-toast')
function notify(message) {
  clearTimeout(timer)
  const saved = message === '已保存到分析历史'
  toast.classList.toggle('sky-saved', saved)
  toast.textContent = message
  if (saved) toast.insertAdjacentHTML('afterbegin', skyIcon('saved'))
  toast.hidden = false
  if (saved && innerWidth >= 1210) by('.top-actions').before(toast)
  else if (ui.drawer.open) ui.drawer.append(toast)
  else document.body.append(toast)
  timer = setTimeout(() => (toast.hidden = true), 4200)
}
function drawer(name, node, wide = false, type = '') {
  drawerLife?.abort()
  drawerLife = new AbortController()
  ui.drawer.classList.toggle('da-wide', wide)
  ui.drawer.dataset.drawerType = type
  ui.openDrawer(name, node)
  return drawerLife.signal
}
function inspect(view, point) {
  showResult(drawer, { source: ctx.source, result: r, chart, live, view, point })
}
function showTrace() {
  const node = document.createElement('div')
  const signal = drawer('协作追踪', node, true, 'analysis-trace')
  const session = live?.state?.session || traceId
  if (!session) {
    node.innerHTML = '<p class="da-sub">本次分析还没有追踪记录。可以先提问或选择图表中的分组。</p>'
    return
  }
  traces(node, session, null, signal)
}
function fail(error) {
  if (error.status === 401) login(error.message)
  else notify(error.message || '操作失败，请重试')
}
async function safe(fn) {
  if (busy) return
  busy = true
  const wait = setTimeout(() => {
    document.body.classList.add('da-busy')
    ui.setStatus('处理中')
  }, 160)
  try {
    await fn()
  } catch (error) {
    fail(error)
  } finally {
    busy = false
    clearTimeout(wait)
    document.body.classList.remove('da-busy')
    ui.setStatus('')
  }
}

function login(message) {
  ui.closeDrawer()
  resetLive()
  ctx = null
  ui.actions.replaceChildren()
  unmount()
  v.innerHTML = `<form class="da-login da-surface"><h1>打开本机工作区</h1>
    <p>${h(message)}。使用终端打印的完整启动链接，或在下方输入访问令牌。</p>
    <input type="password" autocomplete="off" aria-label="访问令牌" required maxlength="512">
    <button class="da-btn primary">进入 DataAgent</button></form>`
  v.querySelector('form').onsubmit = (event) => {
    event.preventDefault()
    safe(() => enter(event.target.querySelector('input').value))
  }
}
async function enter(token) {
  if (token) await call('auth', { token })
  index = await call('workspace')
  const selected =
    index.sources.find((item) => item.id === localStorage.getItem('da.source')) || index.sources[0]
  if (selected) await selectSource(selected.id)
  else mobile = 'chat'
  await navigate(
    page === 'collaborate' ? page : mode,
    legacyPlatform || (page === 'settings/duplex' ? 'duplex' : false),
  )
}
async function selectSource(id, runId) {
  const next = await call('sources/' + id)
  const current = runId || next.history[0]?.id
  const item = current ? await call('runs/' + current) : null
  if (item && item.source_id !== id) throw new Error('分析结果不属于所选数据源')
  if (
    item?.parent &&
    item.scope_filters?.length &&
    next.history.some((parent) => parent.id === item.parent)
  ) {
    const previous = await call('runs/' + item.parent)
    if (previous.source_id === id) next.previous = previous
  }
  ctx = next
  r = item
  resetLive(r && ctx.source.demo)
  chart = r?.chart
  checks = null
  mobile = r ? 'result' : 'chat'
  localStorage.setItem('da.source', id)
}
async function reload() {
  index = await call('workspace')
  await selectSource(ctx.source.id, live?.root.id || r?.id)
  await navigate(mode)
}
function header() {
  if (!index) return
  if (mode === 'traces') return ui.actions.replaceChildren()
  if (mode === 'settings') {
    ui.actions.innerHTML =
      '<button class="da-btn quiet" data-act="to-desk">' + icon('arrowLeft') + '返回工作台</button>'
    return
  }
  ui.actions.innerHTML = `${
    ctx
      ? `<label class="da-picker">${icon('database')}
    <select aria-label="切换数据来源" id="source-select">${index.sources.map((s) => option(s.id, s.name + (s.table ? ' / ' + s.table : ''), ctx.source.id)).join('')}</select>
    ${icon('chevron')}</label>`
      : ''
  }${tool('upload', 'upload', '导入数据')}`
  if (mode === 'analysis') {
    ui.actions.insertAdjacentHTML(
      'beforeend',
      skyBtn(
        co ? 'end-skylive' : 'skylive',
        co ? '结束协作' : 'SkyLive',
        co ? 'exit' : 'launch',
        co
          ? 'title="结束协作，保留预览"'
          : 'aria-label="启动 SkyLive" title="打开实时协作 (Ctrl + Shift + Space)" aria-keyshortcuts="Control+Shift+Space"',
        'da-skylive',
      ),
    )
  }
  const picker = ui.actions.querySelector('select')
  if (picker)
    picker.onchange = () =>
      safe(async () => {
        await selectSource(picker.value)
        await navigate(['data', 'metrics'].includes(mode) ? mode : 'analysis')
      })
}
function updateModel(state) {
  index.platform.model = state.ready
  index.platform.model_name = state.model
  index.platform.model_revision = state.revision
}
async function navigate(id, showPlatform = false) {
  if (!index) return
  if (toast.classList.contains('sky-saved')) toast.hidden = true
  const collaborate = id === 'collaborate'
  if (collaborate && mode === 'analysis' && by('.da-desk')) return openCollaboration()
  if (collaborate) id = 'analysis'
  if (co && !collaborate) endCollaboration()
  const config = id === 'settings' ? await call('settings/model') : null
  boardItems = id === 'board' ? await Promise.all(index.pinned.map((row) => call('runs/' + row.id))) : []
  unmount()
  unmount = () => {}
  ui.closeDrawer()
  if (mode === 'analysis' && ['settings', 'traces'].includes(id))
    settingsDraft = by('#ask textarea')?.value || ''
  const restore = ['settings', 'traces'].includes(mode) && id === 'analysis'
  mode = id
  ui.setCurrent(mode)
  const name = nav.find((n) => n.id === id)?.label
  document.title = (name || '工作台') + ' · DataAgent'
  history.replaceState(null, '', '#' + mode)
  header()
  if (config) {
    updateModel(config)
    settings(v, config, index.platform, safe, updateModel, showPlatform)
  } else if (id === 'board') v.innerHTML = pages.board(boardItems, index)
  else if (id === 'traces') unmount = await traces(v, traceId, () => safe(() => navigate('analysis')))
  else if (!ctx) v.innerHTML = pages.startPage()
  else if (id === 'data') v.innerHTML = pages.sources(ctx, index)
  else if (id === 'metrics') v.innerHTML = pages.knowledge(ctx, checks)
  else render(restore ? settingsDraft : undefined)
  if (collaborate) openCollaboration()
  if (!['settings', 'traces'].includes(id)) settingsDraft = ''
  window.scrollTo({ top: 0 })
}

function endCollaboration() {
  if (!co) return
  const panel = co
  co = null
  panel.close()
  if (panel.review) live.dismiss(panel.review)
  if (live.pending) live.stop().catch(fail)
  ui.setCurrent('analysis')
  header()
  document.title = '分析工作台 · DataAgent'
  history.replaceState(null, '', '#analysis')
}

function openCollaboration(showGrowth = false) {
  if (toast.classList.contains('sky-saved')) toast.hidden = true
  if (co) {
    return co.expand()
  }
  if (!r) return notify('先打开一份分析结果，再启动 SkyLive。')
  if (!live) resetLive(true)
  const switchToResult = mobile !== 'result' && matchMedia('(max-width: 750px)').matches
  document.title = 'SkyLive 实时协作 · DataAgent'
  history.replaceState(null, '', '#collaborate')
  mobile = 'result'
  co = new Collaborator(v, live, index.platform, ctx.source.demo, {
    showGrowth,
    error: fail,
    chart: () => chart.chart,
    exit: () => {
      endCollaboration()
      render()
    },
    settings: (section) => safe(() => navigate('settings', section)),
    trace: () => safe(showTrace),
    inspect: (label) =>
      safe(() => {
        const row = r.rows.find((item) => item.label === label)
        if (!row || live.pending) return
        inspect('graph', row)
      }),
    edit: (review) => edit(review.plan, review.question, review.reason, 'editor', review),
    undo: () =>
      safe(async () => {
        if (live.pending) await live.stop()
        if (live.preview) await live.revert()
        else co?.message('已在最初的分析结果。')
      }),
    select: (label) =>
      safe(async () => {
        if (label == null) live.focus = null
        else await live.select(label)
        co?.selected()
        render()
      }),
  })
  header()
  if (switchToResult || live.focus || co.savedContribution) render()
  else progress()
}

document.addEventListener('keydown', (event) => {
  if (!index || ui.drawer.open || event.isComposing || event.repeat || by('dialog[open]')) return
  if (event.ctrlKey && event.shiftKey && event.code === 'Space') {
    event.preventDefault()
    if (co) co.toggle()
    else safe(() => navigate('collaborate'))
  }
  if (event.key === 'Escape' && co) {
    event.preventDefault()
    co.escape()
  }
})

function resetLive(enabled = false) {
  endCollaboration()
  live?.close()
  live = enabled ? new Live(r, updateLive, fail) : null
  traceId = null
}

function progress() {
  co?.refresh()
  const bar = v.querySelector('.da-live-row')
  if (!bar) return
  const pending = live?.pending
  const model = by('#ask input[name=model]')
  if (model) model.disabled = !!(co || pending || live?.preview || live?.focus)
  bar.hidden = !!co
  bar.innerHTML = pending
    ? '<span>正在分析，可直接改口</span>' + btn('stop', '停止', '', '', 'quiet')
    : '<label class="da-ai"><input type="checkbox" name="preview"' +
      (live ? ' checked' : '') +
      (live?.preview ? ' disabled' : '') +
      '>实时预览</label>' +
      '<small>' +
      (live ? '采用后保存' : '普通分析') +
      '</small>'
  const toggle = bar.querySelector('input')
  if (toggle)
    toggle.onchange = () => {
      resetLive(toggle.checked)
      render()
    }
  for (const action of ['adopt', 'undo-preview', 'edit', 'pin', 'confirm', 'type']) {
    document.querySelectorAll('[data-act="' + action + '"]').forEach((b) => {
      if (pending && !b.disabled) {
        b.disabled = true
        b.dataset.wait = 'true'
      } else if (!pending && b.dataset.wait) {
        b.disabled = false
        delete b.dataset.wait
      }
    })
  }
}

function updateLive(status, result) {
  if (status === 'progress') return progress()
  traceId = live.state.session
  const displayed = r?.id
  r = result
  if (r.id !== displayed && ui.drawer.dataset.drawerType === 'chat-evidence') ui.closeDrawer()
  if (status === 'preview' || status === 'ready' || r.id !== displayed) chart = r.chart
  co?.update(status, result)
  const review = live.state.review
  if (!review && ['preview', 'guided'].includes(status)) mobile = 'result'
  if (mode !== 'analysis') return
  const writing = document.activeElement === by('#ask textarea')
  render()
  if (review && !co?.review) edit(review.plan, review.question, review.reason, 'editor', review)
  else if (writing && mobile === 'result') by('#ask textarea')?.focus({ preventScroll: true })
}

function render(draft = by('#ask textarea')?.value || '') {
  unmount()
  v.innerHTML = desk(ctx, r, chart, index.platform.model && index.platform.model_name, mobile, live)
  const unplot = mountPlot(
    v.querySelector('.da-chart'),
    r,
    chart,
    (p) => {
      if (co && r.plan.group && !r.plan.bucket && p.label != null && p.rows) return co.select(p.label)
      inspect('graph', p)
    },
    co?.mark,
  )
  const bar = v.querySelector('.da-preview-bar')
  const desktop = matchMedia('(min-width: 1210px)')
  const placeBar = () => {
    if (!bar) return
    if (desktop.matches) by('.top-actions').before(bar)
    else v.querySelector('.da-result').prepend(bar)
  }
  placeBar()
  if (bar) desktop.addEventListener('change', placeBar)
  unmount = () => {
    desktop.removeEventListener('change', placeBar)
    bar?.remove()
    unplot()
  }
  co?.annotate()
  const thread = v.querySelector('.da-thread')
  if (r?.parent) thread.scrollTop = thread.scrollHeight
  const ask = v.querySelector('#ask')
  const input = ask.querySelector('textarea')
  input.value = draft
  progress()
  const model = ask.elements.model
  if (model) {
    model.onchange = () => {
      if (model.checked && live) resetLive()
      progress()
      ask.querySelector('.da-model-note').hidden = !model.checked
    }
  }
  input.oninput = () => {
    ask.querySelector('.da-send').disabled = !input.value.trim()
  }
  input.oninput()
  input.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault()
      ask.requestSubmit()
    }
  }
  ask.onsubmit = (e) => {
    e.preventDefault()
    const question = input.value.trim()
    if (!question) return
    if (busy) return notify('当前操作即将完成，请稍后发送。')
    if (live) {
      input.value = ''
      input.oninput()
      input.focus()
      if (co) co.ask(question)
      else live.submit(question)
    } else safe(() => propose(question, !!ask.elements.model?.checked))
  }
}
async function propose(question, model = false) {
  const reply = await call(src('/propose'), {
    question,
    parent: r?.id,
    model,
    model_revision: model ? index.platform.model_revision : undefined,
  })
  if (reply.review) edit(reply.plan, question, reply.reason, reply.method)
  else await analyze(reply.plan, question, reply.method)
}
function edit(plan, question = '', reason = '', method = 'editor', review) {
  if (live && mode === 'analysis') {
    const current = live
    if (review) ui.drawer.addEventListener('close', () => current.dismiss(review), { once: true })
    const node = editor(ctx.source, plan, question, reason, (spec, q) => {
      current.submit(q, spec, review)
      ui.closeDrawer()
    })
    node.querySelector('.da-submit').textContent = '预览结果'
    drawer('分析条件', node)
    return
  }
  drawer(
    '分析条件',
    editor(ctx.source, plan, question, reason, (spec, q) => safe(() => analyze(spec, q, method))),
  )
}
async function analyze(plan, question, method) {
  const next = await call(src('/run'), { plan, question, method, parent: r?.id })
  ctx = await call(src())
  r = next
  resetLive(ctx.source.demo)
  chart = r.chart
  const input = by('#ask textarea')
  if (input) input.value = ''
  mobile = 'result'
  await navigate('analysis')
}
function pickFile(previous) {
  const node = block(`<p>可以直接导入整本 Excel。工作表会在本机分批读取，分别保存。</p>
    ${previous ? '<div class="da-caution">将生成新快照。上一版结果保留，口径需复核运行。</div>' : ''}
    <label class="da-drop">${icon('upload')}<strong>选择文件或拖到这里</strong>
      <small>CSV · TSV · XLSX · JSON · JSONL · SQLite</small>
      <input aria-label="选择文件" type="file" accept=".csv,.tsv,.json,.jsonl,.xlsx,.sqlite,.sqlite3,.db"></label>
    ${workbookOptions(index.platform)}
    <details><summary>其他格式的导入范围</summary>
      <p class="da-sub">CSV、TSV、JSON、JSONL 和 SQLite 单个文件最多 8 MiB，最多 10,000 行、64 列和 120,000 个单元格。SQLite 可选择业务表。</p>
    </details>`)
  const target = node.querySelector('.da-drop')
  target.ondragover = (e) => {
    e.preventDefault()
    target.classList.add('over')
  }
  target.ondragleave = () => target.classList.remove('over')
  target.ondrop = (e) => {
    e.preventDefault()
    target.classList.remove('over')
    safe(() => upload(e.dataTransfer.files[0], previous))
  }
  target.querySelector('input').onchange = (e) => safe(() => upload(e.target.files[0], previous))
  drawer(previous ? '更新数据快照' : '导入数据', node)
}
async function upload(file, previous, table) {
  if (!file) return
  if (!file.size) throw new Error('文件为空，请选择包含数据的文件')
  const excel = /\.xlsx$/i.test(file.name)
  if (!excel && file.size > 8 * 1024 ** 2) throw new Error('此格式的文件不能超过 8 MiB')
  const drop = excel && ui.drawer.querySelector('.da-drop')
  if (drop) {
    for (const control of drop.parentNode.querySelectorAll('input')) control.disabled = true
    drop.querySelector('strong').textContent = '正在本机读取工作表…'
    const size =
      file.size < 1024 ** 2 ? number(file.size / 1024) + ' KiB' : number(file.size / 1024 ** 2) + ' MiB'
    drop.querySelector('small').textContent = file.name + ' · ' + size
    drop.setAttribute('role', 'status')
  }
  const args = new URLSearchParams({ name: file.name })
  if (previous) args.set('previous', previous)
  if (table) args.set('table', table)
  if (excel) args.set('explore', 'true')
  try {
    const next = await call('sources?' + args, file)
    if (excel)
      return await exploreWorkbook(next, {
        drop,
        updateModel,
        dialog: ui.drawer,
        drawer,
        platform: index.platform,
        safe,
        imported,
      })
    await imported(next)
  } catch (e) {
    if (!e.tables) throw e
    const node = block(
      `<form><label>业务表<select>${e.tables.map((t) => option(t, t, '')).join('')}</select></label><button class="da-btn primary da-submit">导入选中表</button></form>`,
    )
    node.querySelector('form').onsubmit = (e) => {
      e.preventDefault()
      safe(() => upload(file, previous, e.target.querySelector('select').value))
    }
    drawer('选择 SQLite 表', node)
  } finally {
    if (drop?.isConnected) {
      const input = drop.querySelector('input')
      input.value = ''
      for (const control of drop.parentNode.querySelectorAll('input')) control.disabled = false
      drop.querySelector('strong').textContent = '选择文件或拖到这里'
      drop.querySelector('small').textContent = 'CSV · TSV · XLSX · JSON · JSONL · SQLite'
      drop.removeAttribute('role')
    }
  }
}
async function imported(next) {
  index = await call('workspace')
  await selectSource(next.id)
  await navigate('data')
  const total = next.workbook?.sources.length
  notify(
    total > 1
      ? `已分别保存 ${total} 个区域，当前查看「${next.table}」`
      : '已导入 ' + number(next.rows, 0) + ' 条记录',
  )
}
async function pin(id, on) {
  await call('runs/' + id + '/pin', { pinned: on })
  await reload()
  notify(on ? '已加入收藏看板' : '已移出收藏看板')
}
function confirm() {
  drawer(
    '确认业务口径',
    confirmForm(ctx, r, (data) =>
      safe(async () => {
        await call(rid('/confirm'), data)
        await reload()
        notify('已保存口径与回归用例')
      }),
    ),
  )
}
function revoke(name) {
  const metric = ctx.metrics.find((m) => m.name === name)
  const node = block(`<p>撤销“${h(name)}”后，新问题将停止复用这条口径。历史分析与版本记录会保留。</p>
    <button class="da-btn primary da-submit">确认撤销</button>`)
  node.querySelector('button').onclick = () =>
    safe(async () => {
      await call(src('/revoke'), { name, expected: metric.version })
      await reload()
      notify('已撤销口径')
    })
  drawer('撤销业务口径', node)
}
async function handle(data) {
  switch (data.act) {
    case 'end-skylive':
      return co?.handlers.exit()
    case 'growth':
      if (!co) openCollaboration(true)
      if (!co?.savedContribution) co?.ask('谁贡献了最多增长？')
      return
    case 'skylive':
      return openCollaboration()
    case 'focus':
      if (live.pending) return notify('请等待当前结果或点击停止。')
      if (data.result !== r.id) return
      await live.select(r.rows[Number(data.position)].label)
      co?.selected(false)
      mobile = 'chat'
      ui.closeDrawer()
      render()
      by('#ask textarea').focus()
      return
    case 'clear-focus':
      if (co) return co.select(null)
      live.focus = null
      return render()
    case 'trace':
      return showTrace()
    case 'undo-preview':
      return live.revert()
    case 'adopt': {
      const draft = by('#ask textarea')?.value
      co?.stopAudio()
      const { run } = await live.adopt()
      const session = live.state.session
      await selectSource(ctx.source.id, run)
      traceId = session
      await navigate('analysis')
      if (draft) {
        by('#ask textarea').value = draft
        by('#ask textarea').oninput()
      }
      notify('已保存到分析历史')
      return
    }
    case 'settings':
      return navigate('settings')
    case 'upload':
      return pickFile(null)
    case 'refresh':
      return pickFile(ctx.source.id)
    case 'source':
      await selectSource(data.id)
      return navigate('data')
    case 'new':
      resetLive()
      r = null
      chart = null
      mobile = 'chat'
      if (by('#ask textarea')) by('#ask textarea').value = ''
      await navigate('analysis')
      if (data.question && by('#ask textarea')) {
        by('#ask textarea').value = data.question
        by('#ask textarea').dispatchEvent(new Event('input', { bubbles: true }))
      }
      by('#ask textarea')?.focus()
      return
    case 'mobile':
      mobile = data.to
      render()
      return
    case 'to-desk':
      return navigate('analysis')
    case 'history':
      return drawer('分析历史', details.history(ctx, r))
    case 'run':
      await selectSource(data.source || ctx.source.id, data.id)
      return navigate('analysis')
    case 'suggest':
      if (co) return co.ask(data.q)
      if (live) {
        live.submit(data.q)
        return
      }
      return propose(data.q, !!by('#ask input[name=model]')?.checked)
    case 'map':
      return showMap(drawer, ctx, r, chart)
    case 'board-card': {
      const result = boardItems.find((item) => item.id === data.id)
      const source = index.sources.find((item) => item.id === result?.source_id)
      if (source) showResult(drawer, { source, result, chart: result.chart, origin: '收藏看板' })
      return
    }
    case 'result-card':
    case 'proof': {
      const view = data.act === 'result-card' ? 'graph' : 'proof'
      if (!['previous', 'root'].includes(data.from)) return inspect(view)
      const previous = data.from === 'previous'
      const result = previous ? ctx.previous : live?.root
      if (!result) return
      return showResult(drawer, {
        source: ctx.source,
        result,
        chart: result.chart,
        origin: previous ? '上次分析' : '原分析',
        view,
      })
    }
    case 'sql':
    case 'evidence':
      return inspect(data.act)
    case 'pin':
      return pin(r.id, !r.pinned)
    case 'unpin':
      return pin(data.id, false)
    case 'type':
      chart = live?.preview
        ? await call(live.path + '/results/' + r.id + '/chart?kind=' + data.type)
        : await call(rid('/chart?kind=' + data.type))
      render()
      by('.da-types [aria-pressed=true]')?.focus({ preventScroll: true })
      return
    case 'edit':
      return edit({ ...(r?.plan || ctx.suggested), ...(chart ? { chart: chart.chart } : {}) }, '')
    case 'confirm':
      return confirm()
    case 'revoke':
      return revoke(data.name)
    case 'metric':
    case 'candidate': {
      const m = (data.act === 'candidate' ? ctx.source.candidates : ctx.metrics).find(
        (v) => v.name === data.name,
      )
      return edit(
        { ...(m.plan || ctx.suggested), ...m.measure },
        m.name + '分析',
        data.act === 'candidate' ? '来自上一快照，请核对并重新确认。' : m.note,
      )
    }
    case 'drill': {
      if (data.result !== r.id) return
      const point = r.rows[Number(data.position)]
      const filters = r.plan.filters.filter((f) => f.field !== r.plan.group)
      filters.push({ field: r.plan.group, value: point.label })
      const next = { ...r.plan, filters }
      delete next.group
      return edit(next, point.label + ' · ' + r.title)
    }
    case 'export':
      return drawer('导出结果', details.reports(r))
    case 'skills':
      return drawer('导出知识包', details.skills(ctx.source))
    case 'evaluate':
      checks = await call(src('/evaluate'), {})
      return navigate('metrics')
  }
}
document.querySelector('#app').addEventListener('click', (event) => {
  const b = event.target.closest('[data-act]')
  if (!b || b.disabled || !index) return
  if (b.getAttribute('aria-haspopup') === 'dialog') b.focus({ preventScroll: true })
  if (b.dataset.act === 'stop') return live?.stop().catch(fail)
  safe(() => handle(b.dataset))
})
safe(() => enter(access))
