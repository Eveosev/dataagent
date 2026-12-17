import { icon } from '/studio-ui/studio.js'
export { icon }
export const skyIcon = (name) =>
  `<img class="sky-symbol" alt="" draggable="false" src="/web/skylive/${name}.svg">`
export const skyBtn = (act, text, glyph, attrs = '', css = '') =>
  `<button type="button" class="da-btn ${css}" data-act="${act}" ${attrs}>${skyIcon(glyph)}${h(text)}</button>`
export const h = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
export const number = (val, digits = 2) =>
  val == null ? '—' : val.toLocaleString('zh-CN', { maximumFractionDigits: digits })
export const pct = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + number(v * 100, 2) + '%')
export const tick = (v) =>
  Math.abs(v) >= 1e8
    ? number(v / 1e8, 1) + '亿'
    : Math.abs(v) >= 1e4
      ? number(v / 1e4, 1) + '万'
      : number(v, 3)
export const dateText = (iso) =>
  new Date(iso).toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
export const span = (r) =>
  r?.span ? r.span.start.replaceAll('-', '.') + ' – ' + r.span.end.replaceAll('-', '.') : '全部时间'
export const label = (g) => (g.label == null ? '（空值）' : String(g.label))
export const types = { number: '数值', text: '文本', date: '日期' }
export const periods = { quarter: '季度', month: '月度', year: '年度', day: '日期' }
export const contrast = (plan) =>
  plan.compare === 'year' ? '同比' : plan.period === 'custom' ? '较前期' : '环比'
export const quality = (v) => (v == null || v === 0 ? '' : v > 0 ? 'da-up' : 'da-down')
export const metricTitle = (r) => r.active_metric?.name || r.title
export const unit = (r) => r.active_metric?.unit ?? r.unit
export const title = (r) => {
  const group = r.plan.bucket ? '按' + periods[r.plan.bucket] : r.plan.group ? '各' + r.plan.group : ''
  return group + metricTitle(r) + (r.plan.bucket ? '趋势' : '')
}
export const resultTitle = (r) => (r.scope_filters?.map((f) => f.value).join(' · ') || '') + title(r)
export const tool = (action, glyph, text, attrs = '', className = '') =>
  '<button type="button" data-act="' +
  action +
  '" class="da-tool ' +
  className +
  '" ' +
  attrs +
  ' title="' +
  h(text) +
  '" aria-label="' +
  h(text) +
  '">' +
  icon(glyph) +
  '</button>'
export const btn = (action, text, glyph = '', attrs = '', css = '') =>
  '<button type="button" class="da-btn ' +
  css +
  '" data-act="' +
  action +
  '" ' +
  attrs +
  '>' +
  (glyph ? icon(glyph) : '') +
  h(text) +
  '</button>'
export const link = (url, text, glyph) =>
  '<a class="da-btn" download href="' + h(url) + '">' + (glyph ? icon(glyph) : '') + h(text) + '</a>'
export const option = (value, text, current) =>
  '<option value="' +
  h(value) +
  '"' +
  (String(value) === String(current ?? '') ? ' selected' : '') +
  '>' +
  h(text) +
  '</option>'
export const options = (items, current) =>
  Object.entries(items)
    .map(([key, name]) => option(key, name, current))
    .join('')
export const block = (html) => {
  const node = document.createElement('div')
  node.className = 'da-form'
  node.innerHTML = html
  return node
}
export const badge = (text, style = '') => '<span class="da-tag ' + style + '">' + h(text) + '</span>'
export const pageTitle = (text, sub, actions = '') =>
  '<div class="da-page-title"><div><h1>' +
  h(text) +
  '</h1><p>' +
  h(sub) +
  '</p></div><div class="da-actions">' +
  actions +
  '</div></div>'
export const empty = (glyph, title, text, action = '') =>
  '<div class="da-empty">' +
  icon(glyph) +
  '<h2>' +
  h(title) +
  '</h2><p>' +
  h(text) +
  '</p>' +
  action +
  '</div>'
export const call = async (path, body = undefined, signal) => {
  const opts =
    body === undefined
      ? {}
      : body instanceof File
        ? { method: 'POST', body }
        : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
  const res = await fetch('/api/' + path, { ...opts, signal })
  const json = await res.json().catch(() => ({ detail: '本地服务暂时不可用，请重试' }))
  if (!res.ok) throw Object.assign(new Error(json.detail), { status: res.status, tables: json.tables })
  return json
}
