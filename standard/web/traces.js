import { badge, call, dateText, empty, h, icon, number, option, pageTitle } from './common.js'

const kinds = {
  accepted: '已接收问题',
  model: '模型理解',
  guided: '协作讲解',
  proposal: '分析方案',
  review: '复核方案',
  query: '执行查询',
  preview: '生成预览',
  stale: '过期结果',
  interrupt: '打断回答',
  adopted: '采用结果',
  reverted: '回退预览',
  error: '执行失败',
  input: '接收输入',
  text: '收到字幕',
  audio: '收到音频',
  voice_open: '连接实时语音',
  voice_failed: '语音连接失败',
  voice_cancelled: '模型服务确认取消',
  voice_mute: '麦克风状态',
  voice_question: '语音问题',
  voice_result: '语音结果回填',
  voice_interrupt: '语音打断',
  playback: '播放回执',
  voice_chart: '共享图表',
  voice_close: '结束实时语音',
  listen: '转回监听',
  'session.queue_done': '排队结束',
  'session.created': '会话开始',
  'session.closed': '会话结束',
}
const playback = { started: '开始播放', completed: '播放完成', stopped: '停止播放' }
const name = (e) => {
  if (e.kind === 'voice_close' && e.meta?.phase === 'disconnected') return '语音连接中断'
  return (e.kind === 'playback' && playback[e.meta?.phase]) || kinds[e.kind] || e.kind
}
const answer = (m) =>
  [m?.model_session_id && '连接 ' + m.model_session_id, m?.response_id && '回答 ' + m.response_id]
    .filter(Boolean)
    .join(' · ')
const answerKey = ({ meta: m }) =>
  m?.response_id && (m.model_session_id ? m.model_session_id + '/' + m.response_id : m.response_id)
const stale = (e) => e.kind === 'stale' || e.meta?.decision === 'stale'
const filters = [
  ['事件类型', '全部事件', (e) => e.kind, (k) => kinds[k] || k],
  ['输入轮次', '全部轮次', (e) => e.context?.turn_seq || null, (v) => '第 ' + v + ' 轮'],
  [
    '回答编号',
    '全部回答',
    answerKey,
    (v, e) => (e.meta.model_session_id ? v.replace('/', ' · ') : '回答 ' + v),
  ],
]

function timelineItem(event, demo) {
  const { seq, ts_ms, context, meta = {} } = event
  const time = !demo && ts_ms ? new Date(ts_ms).toLocaleTimeString('zh-CN', { hour12: false }) : ''
  const hint = [
    meta.input_id || (context?.turn_seq ? '第 ' + context.turn_seq + ' 轮' : ''),
    answer(meta),
    meta.source_focus || context?.focus,
  ]
    .filter(Boolean)
    .join(' · ')
  return `<button type="button" class="da-tr-event" data-seq="${seq}">
    <span>#${seq}</span><span class="da-tr-dot"></span>
    <span><strong>${h(name(event))}</strong>${hint ? '<small>' + h(hint) + '</small>' : ''}</span>
    ${stale(event) ? badge('已丢弃', 'da-tr-warn') : '<small>' + h(time) + '</small>'}
  </button>`
}

function snapshot(event, previous, demo) {
  const c = event.context,
    before = previous?.context
  if (!c) return '<p class="da-note">此事件的快照不可用，无法还原当时的上下文。</p>'
  const fields = [
    ['focus', '当前选区'],
    ['metric', '指标'],
    ['group', '分组'],
    ['total', '结果合计'],
    ['view_revision', '视图版本'],
  ]
  const value = (v, key) => {
    if (v == null) return '—'
    if (key === 'total') return h(number(v)) + (demo ? ' 元' : '')
    return h(v)
  }
  const rows = fields
    .map(([key, label]) => {
      const changed = before && before[key] !== c[key]
      return `<tr><th scope="row">${label}</th><td>${value(before?.[key], key)}</td>
      <td${changed ? ' class="da-tr-change">' + icon('arrowRight') : '>'}${value(c[key], key)}</td></tr>`
    })
    .join('')
  return `<table class="da-tr-snapshot" aria-label="上下文快照">
    <thead><tr><th>上下文</th><th>${before ? '上一条 #' + previous.seq : '无前序快照'}</th>
    <th>当前 #${event.seq}</th></tr></thead><tbody>${rows}</tbody></table>`
}

// Resolve parent IDs within one session. Only a unique, earlier parent can
// supply input metadata, and only while the same execution is active.
function linkEvents(events) {
  const byId = new Map()
  for (const e of events) byId.set(e.event_id, byId.has(e.event_id) ? null : e)
  for (const e of events) {
    e.sourceSeq = null
    const parent = e.parent && byId.get(e.parent)
    if (!parent || parent.seq >= e.seq) continue
    e.sourceSeq = parent.seq
    if (e.generation == null || parent.generation !== e.generation) continue
    e.meta ??= {}
    // A connection event can follow a reply without belonging to that reply.
    if (e.meta.model_session_id) continue
    for (const key of ['input_id', 'source_focus']) e.meta[key] ??= parent.meta?.[key]
    if (!e.meta.response_id && parent.meta?.response_id) {
      e.meta.response_id = parent.meta.response_id
      if (parent.meta.model_session_id) e.meta.model_session_id = parent.meta.model_session_id
    }
  }
}

function source(event) {
  if (event.parent == null) return ''
  if (event.sourceSeq == null) return '<span class="da-tr-warn">无法确认来源，引用缺失或不唯一</span>'
  return `<button class="da-btn quiet" data-source="${event.sourceSeq}">${icon('arrowLeft')}来源 #${event.sourceSeq}</button>`
}

function detail(event, events, demo) {
  const c = event.context,
    m = event.meta || {}
  const previous = events[events.indexOf(event) - 1]
  const reason = m.reason || (stale(event) ? '旧回答已失效' : '')
  const model = [
    demo ? '模拟输入，未调用模型' : c?.model ? '使用模型' : c?.model === false ? '本地分析' : '未记录',
    m.method === 'editor' ? '手动编辑' : m.method === 'local' ? '本地规划' : m.method,
    m.fields != null && m.fields + ' 个字段',
    m.filters != null && m.filters + ' 个筛选条件',
  ]
    .filter(Boolean)
    .join(' · ')
  const fields = [
    ['模型摘要（脱敏）', model],
    ['下发状态', m.delivery_stopped && '已停止向浏览器发送这条回答'],
    [
      '模型状态',
      m.backend_stop && (m.backend_stop === 'cancelled' ? '服务端已报告取消' : '尚未确认停止生成'),
    ],
    ['本次工具调用', m.tool === 'query' ? '数据查询（query）' : m.tool || '无调用记录'],
    [
      '媒体',
      [
        m.media_ms != null && '输入位置 ' + m.media_ms + ' ms',
        m.played_ms != null && '本机已播 ' + m.played_ms + ' ms',
        m.voice_epoch != null && '语音代次 ' + m.voice_epoch,
        m.samples != null && number(m.samples) + ' 个采样点',
        m.force_listen && '强制监听',
      ]
        .filter(Boolean)
        .join(' · '),
    ],
    ['事件 ID', event.event_id],
  ]
  const facts = [
    c?.turn_seq && '第 ' + c.turn_seq + ' 轮',
    m.input_id && '输入 ' + m.input_id,
    answer(m),
    event.generation && '执行代次 ' + event.generation,
  ].filter(Boolean)
  return `<div class="da-row">
      <h2 aria-live="polite">#${event.seq}　${h(name(event))} ${stale(event) ? badge('已丢弃', 'da-tr-warn') : ''}</h2>
      ${source(event)}
    </div>
    <p class="da-sub">${h(facts.join(' · '))}</p>
    ${reason ? `<p class="da-tr-reason ${stale(event) || event.kind === 'error' ? 'da-tr-warn' : ''}"><strong>${stale(event) ? '丢弃原因' : '说明'}</strong>　${h(reason)}</p>` : ''}
    <div class="da-tr-heading da-row"><h3>${icon('layers')}上下文管理器</h3>
      ${c?.version != null ? badge('快照 v' + c.version) : ''}</div>
    <p class="da-sub">原选区 <strong>${h(m.source_focus || '未记录')}</strong>
      ${icon('arrowRight')} 当前选区 <strong>${h(c?.focus || '未记录')}</strong></p>
    ${snapshot(event, previous, demo)}
    ${!demo && c && c.total == null && !c.metric && !c.group ? '<small>未记录或已脱敏的内容以「—」显示。</small>' : ''}
    <div class="da-tr-heading"><h3>${icon('tool')}执行详情</h3></div>
    <dl class="da-tr-facts">${fields
      .filter(([, v]) => v)
      .map(([k, v]) => '<dt>' + k + '</dt><dd>' + h(v) + '</dd>')
      .join('')}</dl>`
}

export async function traces(view, initialSession, onBack, signal) {
  const root = document.createElement('div')
  root.className = 'da-page da-traces'
  root.innerHTML =
    (onBack
      ? pageTitle(
          '追踪记录',
          '只读回放，查看事件发生时的上下文和处理结果。',
          `<button class="da-btn" data-back>${icon('arrowLeft')}返回工作台</button>`,
        )
      : '') +
    `
    <section class="da-surface da-tr-browser${onBack ? '' : ' card'}">
      <div class="da-tr-session da-actions">
        <label class="da-picker">${icon('history')}<select aria-label="追踪会话"></select>${icon('chevron')}</label>
        <span class="da-sub" data-stamp></span>
        <button class="da-btn" data-refresh>${icon('cycle')}刷新记录</button>
      </div>
      <div role="status"></div>
      <div class="da-tr-body" hidden>
        <section class="da-tr-timeline" aria-label="事件时间轴">
          <div class="da-row"><h2 title="序号表示记录顺序，筛选后可以跳号">事件时间轴</h2><small data-count></small></div>
          <div class="da-tr-filters">${filters.map(([label]) => '<select aria-label="' + label + '"></select>').join('')}</div>
          <div class="da-tr-list"></div>
        </section>
        <section class="da-tr-reader" aria-label="事件详情">
          <div class="da-actions da-tr-scrub">
            <button class="da-btn" aria-label="上一条" title="上一条">${icon('arrowLeft')}</button>
            <input type="range" aria-label="定位事件" min="0" step="1">
            <button class="da-btn" aria-label="下一条" title="下一条">${icon('arrowRight')}</button>
          </div>
          <div class="da-tr-detail"></div>
        </section>
      </div>
    </section>`
  view.replaceChildren(root)
  const get = (sel) => root.querySelector(sel)
  const session = get('select'),
    refresh = get('[data-refresh]'),
    status = get('[role=status]')
  const selects = [...root.querySelectorAll('.da-tr-filters select')]
  const list = get('.da-tr-list'),
    reader = get('.da-tr-detail'),
    range = get('input')
  const prev = range.previousElementSibling,
    next = range.nextElementSibling
  let events = [],
    visible = [],
    selected,
    demo,
    timer,
    revision = 0

  function reveal() {
    const row = list.querySelector('[aria-current]')
    if (
      row &&
      (row.offsetTop < list.scrollTop ||
        row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight)
    )
      list.scrollTop = row.offsetTop - (list.clientHeight - row.offsetHeight) / 2
  }
  const resize = new ResizeObserver(reveal)
  resize.observe(list)

  function show(index) {
    selected = visible[index]
    prev.disabled = index <= 0
    next.disabled = index >= visible.length - 1
    range.disabled = visible.length < 2
    range.max = Math.max(0, visible.length - 1)
    range.value = index
    list.querySelector('[aria-current]')?.removeAttribute('aria-current')
    if (!selected) {
      range.removeAttribute('aria-valuetext')
      reader.innerHTML = empty(
        'search',
        '没有匹配的事件',
        '请调整轮次、回答或事件类型。',
        '<button class="da-btn" data-clear>清除筛选</button>',
      )
      return
    }
    const row = list.children[index]
    row.setAttribute('aria-current', 'step')
    range.setAttribute('aria-valuetext', '事件 #' + selected.seq + ' ' + name(selected))
    reveal()
    reader.innerHTML = detail(selected, events, demo)
    reader.scrollTop = 0
  }

  function filter(seq) {
    visible = events.filter((e) =>
      selects.every((s, i) =>
        s.value === 'discarded' && i === 0 ? stale(e) : !s.value || String(filters[i][2](e)) === s.value,
      ),
    )
    get('[data-count]').textContent = visible.length + ' / ' + events.length + ' 条'
    list.innerHTML = visible.map((e) => timelineItem(e, demo)).join('')
    const found = visible.findIndex((e) => e.seq === seq)
    show(found < 0 ? Math.max(0, visible.length - 1) : found)
  }

  function populate(items, keep) {
    const cursor = keep && selected !== events.at(-1) ? selected?.seq : null
    events = items
    linkEvents(events)
    selects.forEach((select, i) => {
      const [, all, read, format] = filters[i]
      const values = new Map()
      for (const event of events) {
        const v = read(event)
        if (v != null && !values.has(v)) values.set(v, format(v, event))
      }
      const chosen = keep ? select.value : ''
      const discarded = i === 0 && events.some(stale) ? option('discarded', '已丢弃', chosen) : ''
      select.innerHTML =
        option('', all, chosen) +
        discarded +
        [...values].map(([v, label]) => option(v, label, chosen)).join('')
    })
    status.textContent = events.length ? '' : '此会话暂无可查看的事件。'
    get('.da-tr-body').hidden = !events.length
    filter(cursor)
  }

  function clear(message) {
    status.textContent = message
    get('.da-tr-body').hidden = true
    get('[data-stamp]').textContent = ''
    list.replaceChildren()
    reader.replaceChildren()
  }

  // A GET after the last database sequence can legally skip positions from other sessions.
  async function read(current, keep, request, attempts = 20, after = 0) {
    const resume = after > 0
    const items = []
    for (;;) {
      const page = await call(
        'analysis/traces/' + encodeURIComponent(current.id) + '?after=' + after,
        undefined,
        signal,
      )
      if (request !== revision) return
      if (page.id !== current.id || (page.has_more && !page.events.length)) throw new Error()
      for (const event of page.events) {
        if (!Number.isSafeInteger(event.seq) || event.seq <= after) throw new Error()
        items.push(event)
        after = event.seq
      }
      if (!page.has_more) break
    }
    if (!resume) populate(items, keep)
    else if (items.length) populate(events.concat(items), true)

    const last = events.at(-1)
    const pending = !demo && ['accepted', 'model', 'proposal', 'query'].includes(last?.kind)
    const updated = last?.ts_ms || current.updated
    get('[data-stamp]').innerHTML = demo
      ? badge('模拟双工 · 未调用模型', 'da-tr-warn')
      : pending && attempts
        ? '等待新事件…'
        : updated
          ? '更新于 ' + dateText(updated)
          : ''
    if (pending && attempts) {
      // Only follow an unfinished turn for a short time. Do not touch its live session.
      timer = setTimeout(
        () =>
          read(current, true, request, attempts - 1, after).catch(() => {
            if (request === revision) clear('无法续读追踪记录，请检查访问权限后刷新。')
          }),
        1500,
      )
    }
  }

  async function load(id, keep = false) {
    clearTimeout(timer)
    const request = ++revision
    session.disabled = refresh.disabled = true
    clear('正在读取追踪记录…')
    try {
      const { sessions } = await call('analysis/traces', undefined, signal)
      if (request !== revision) return
      const current = id ? sessions.find((s) => s.id === id) : sessions[0]
      session.innerHTML =
        (current ? '' : option('', '选择会话', '')) +
        sessions.map((s) => option(s.id, s.title, current?.id)).join('')
      if (!current) {
        status.textContent = id
          ? '当前会话暂无可查看的追踪记录，请切换会话。'
          : '还没有追踪记录。提交数据问题后可在此查看。'
        return
      }
      demo = current.demo
      await read(current, keep && current.id === id, request)
    } catch {
      if (request === revision) clear('无法读取追踪记录，请检查访问权限后刷新。')
    } finally {
      session.disabled = refresh.disabled = false
    }
  }

  if (onBack) get('[data-back]').onclick = onBack
  refresh.onclick = () => load(session.value, true)
  session.onchange = () => load(session.value)
  selects.forEach((s) => (s.onchange = () => filter(selected?.seq)))
  list.onclick = (e) => {
    const row = e.target.closest('[data-seq]')
    if (row) show(visible.findIndex((event) => event.seq === Number(row.dataset.seq)))
  }
  prev.onclick = () => show(range.valueAsNumber - 1)
  next.onclick = () => show(range.valueAsNumber + 1)
  range.oninput = () => show(range.valueAsNumber)
  reader.onclick = (e) => {
    const button = e.target.closest('[data-source], [data-clear]')
    if (!button) return
    selects.forEach((s) => (s.value = ''))
    filter(Number(button.dataset.source))
    range.focus({ preventScroll: true })
  }

  const dispose = () => {
    ++revision
    resize.disconnect()
    clearTimeout(timer)
  }
  signal?.addEventListener('abort', dispose, { once: true })
  await load(initialSession)
  return dispose
}
