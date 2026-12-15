import { mountStudio } from '/studio-ui/studio.js'
import { h, icon, block, option, call, tool } from './common.js'
import { desk } from './desk.js'
import { mountPlot } from './charts.js'
import * as pages from './pages.js'
import * as details from './details.js'
import { editor, confirmForm } from './editor.js'
import { settings } from './settings.js'
import { showMap } from './map.js'

const fragment = new URLSearchParams(location.hash.slice(1))
const access = fragment.get('access')
const nav = [
  { id: 'analysis', label: '分析工作台', icon: 'spark' },
  { id: 'data', label: '数据来源', icon: 'database' },
  { id: 'metrics', label: '业务口径', icon: 'review' },
  { id: 'board', label: '收藏看板', icon: 'layers' },
  { id: 'settings', label: '设置', icon: 'settings', footer: true },
]
const legacyPlatform = ['#platform', '#settings/platform'].includes(location.hash)
const initial = legacyPlatform
  ? 'settings'
  : nav.find((n) => n.id === location.hash.slice(1))?.id || 'analysis'
if (access) history.replaceState(null, '', location.pathname)
const ui = mountStudio(document.querySelector('#app'), {
  brand: 'DataAgent',
  caption: 'AgentCPM Studio',
  nav,
  current: initial,
  onNavigate: (id) => safe(() => navigate(id)),
})
const v = ui.view
ui.drawer.addEventListener('close', () => {
  if (!ui.drawer.open) ui.drawer.querySelector('.drawer-content').replaceChildren()
})
let index,
  ctx,
  r,
  chart,
  point,
  checks,
  mode = initial,
  settingsDraft = '',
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
  toast.textContent = message
  toast.hidden = false
  if (ui.drawer.open) ui.drawer.append(toast)
  else document.body.append(toast)
  timer = setTimeout(() => (toast.hidden = true), 4200)
}
function drawer(name, node, wide = false) {
  ui.drawer.classList.toggle('da-wide', wide)
  ui.openDrawer(name, node)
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
  await navigate(mode, legacyPlatform)
}
async function selectSource(id, runId) {
  const next = await call('sources/' + id)
  const current = runId || next.history[0]?.id
  const item = current ? await call('runs/' + current) : null
  if (item && item.source_id !== id) throw new Error('分析结果不属于所选数据源')
  ctx = next
  r = item
  chart = r?.chart
  checks = null
  mobile = r ? 'result' : 'chat'
  localStorage.setItem('da.source', id)
}
async function reload() {
  index = await call('workspace')
  await selectSource(ctx.source.id, r?.id)
  await navigate(mode)
}
function header() {
  if (!index) return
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
  const config = id === 'settings' ? await call('settings/model') : null
  const items = id === 'board' ? await Promise.all(index.pinned.map((row) => call('runs/' + row.id))) : []
  unmount()
  unmount = () => {}
  ui.closeDrawer()
  if (mode === 'analysis' && id === 'settings') settingsDraft = by('#ask textarea')?.value || ''
  const restore = mode === 'settings' && id === 'analysis'
  mode = id
  ui.setCurrent(mode)
  const name = nav.find((n) => n.id === id)?.label
  document.title = (name || '工作台') + ' · DataAgent'
  history.replaceState(null, '', '#' + mode)
  header()
  if (config) {
    updateModel(config)
    settings(v, config, index.platform, safe, updateModel, showPlatform)
  } else if (id === 'board') v.innerHTML = pages.board(items, index)
  else if (!ctx) v.innerHTML = pages.startPage()
  else if (id === 'data') v.innerHTML = pages.sources(ctx, index)
  else if (id === 'metrics') v.innerHTML = pages.knowledge(ctx, checks)
  else render(restore ? settingsDraft : undefined)
  if (id !== 'settings') settingsDraft = ''
  window.scrollTo({ top: 0 })
}

function render(draft = by('#ask textarea')?.value || '') {
  unmount()
  v.innerHTML = desk(ctx, r, chart, index.platform.model && index.platform.model_name, mobile)
  unmount = mountPlot(v.querySelector('.da-chart'), r, chart, (p) => {
    point = p
    drawer('分组详情', details.focusPoint(r, p))
  })
  const thread = v.querySelector('.da-thread')
  if (r?.parent) thread.scrollTop = thread.scrollHeight
  const ask = v.querySelector('#ask')
  const input = ask.querySelector('textarea')
  input.value = draft
  const model = ask.elements.model
  if (model) {
    model.onchange = () => {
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
    if (input.value.trim()) safe(() => propose(input.value.trim(), !!ask.elements.model?.checked))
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
function edit(plan, question = '', reason = '', method = 'editor') {
  drawer(
    '分析条件',
    editor(ctx.source, plan, question, reason, (spec, q) => safe(() => analyze(spec, q, method))),
  )
}
async function analyze(plan, question, method) {
  const next = await call(src('/run'), { plan, question, method, parent: r?.id })
  ctx = await call(src())
  r = next
  chart = r.chart
  const input = by('#ask textarea')
  if (input) input.value = ''
  mobile = 'result'
  await navigate('analysis')
}
function pickFile(previous) {
  const node = block(`<p>单张表，最大 8 MiB，最多 10,000 行、64 列和 120,000 个单元格。</p>
    ${previous ? '<div class="da-caution">将生成新快照。上一版结果保留，口径需复核运行。</div>' : ''}
    <label class="da-drop">${icon('upload')}<strong>选择文件或拖到这里</strong>
      <small>CSV · TSV · XLSX · JSON · JSONL · SQLite</small>
      <input aria-label="选择文件" type="file" accept=".csv,.tsv,.json,.jsonl,.xlsx,.sqlite,.sqlite3,.db"></label>
    <p class="da-sub">文件由本机工作区读取。Excel 请保留单张表并将公式粘贴成值。SQLite 将提示选择业务表。</p>`)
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
  if (!file.size || file.size > 8388608) throw new Error('请选择非空且不超过 8 MiB 的文件')
  const args = new URLSearchParams({ name: file.name })
  if (previous) args.set('previous', previous)
  if (table) args.set('table', table)
  try {
    const next = await call('sources?' + args, file)
    index = await call('workspace')
    await selectSource(next.id)
    await navigate('data')
    notify('已导入 ' + next.rows + ' 条记录')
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
  }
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
      r = null
      chart = null
      mobile = 'chat'
      if (by('#ask textarea')) by('#ask textarea').value = ''
      await navigate('analysis')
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
      return propose(data.q, !!by('#ask input[name=model]')?.checked)
    case 'map':
      return showMap(ui, ctx, r, chart, (data) => safe(() => handle(data)))
    case 'proof':
      return drawer('分析依据', details.proof(ctx.source, r))
    case 'sql':
      return drawer('只读 SQL', details.query(r))
    case 'evidence': {
      const scope = data.scope || 'current'
      const info = await call(rid('/evidence?scope=' + scope + '&offset=' + (data.offset || 0)))
      return drawer('来源明细', details.records(info, scope), true)
    }
    case 'pin':
      return pin(r.id, !r.pinned)
    case 'unpin':
      return pin(data.id, false)
    case 'type':
      chart = await call(rid('/chart?kind=' + data.type))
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
  safe(() => handle(b.dataset))
})
safe(() => enter(access))
