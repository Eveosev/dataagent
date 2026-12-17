import {
  h,
  icon,
  btn,
  tool,
  empty,
  number,
  pct,
  resultTitle,
  unit,
  label,
  contrast,
  quality,
  span,
  metricTitle,
  skyBtn,
} from './common.js'

function story(r, compact = false) {
  if (!r.current.total.rows) return '当前条件没有匹配记录。可以扩大日期范围，或移除一项筛选。'
  if (r.current.check.empty) return '找到匹配记录，但指标字段都是空值，无法得出数值结论。'
  const insight = r.scope_filters && r.insights?.growth
  if (insight) {
    return h(insight.summary) + '，占净增额的 <b>' + h(insight.card.percent) + '</b>。'
  }
  const total = r.current.total.value
  const noun = h(metricTitle(r))
  const suffix = h(unit(r))
  let copy = '本期' + noun + '为 <b>' + number(total) + ' ' + suffix + '</b>'
  if (r.prior)
    copy +=
      r.change == null
        ? '，基期为零或无可比值'
        : r.change === 0
          ? '，与比较期持平'
          : '，' +
            contrast(r.plan) +
            (r.change > 0 ? '增长' : '下降') +
            ' <b>' +
            number(Math.abs(r.change * 100)) +
            '%</b>'
  if (compact) return copy + '。' + h(r.insights?.top?.summary)
  const ranked = r.rows.filter((g) => g.value != null).sort((a, b) => b.value - a.value)
  if (ranked.length > 1) {
    const top = ranked[0]
    copy += '。<br><br><b>' + h(label(top)) + '</b> 最高，为 ' + number(top.value) + ' ' + suffix
    if (total > 0 && ['sum', 'count'].includes(r.plan.op) && ranked.every((g) => g.value >= 0))
      copy += '，占 ' + number((top.value / total) * 100, 1) + '%'
    const best = ranked.filter((g) => g.change > 0).sort((a, b) => b.change - a.change)[0]
    if (best && best !== top) copy += '。' + h(label(best)) + ' 增幅最大，达到 ' + pct(best.change)
  }
  return copy + '。'
}

function suggestions(ctx, r) {
  if (r?.scope_filters && r.parent) {
    const parent = ctx.history.find((item) => item.id === r.parent)
    const back = parent
      ? skyBtn(
          'run',
          '返回' + (parent.plan.group || '原') + '总览',
          'back',
          'data-id="' + h(parent.id) + '"',
          'quiet',
        )
      : ''
    if (back) return back
  }
  const cols = ctx.source.columns
  const texts = cols.filter(
    (c) => c.kind === 'text' && c.distinct > 1 && c.distinct < 25 && c.name !== r?.plan.group,
  )
  const date = cols.some((c) => c.kind === 'date')
  const metrics = ctx.metrics.filter((m) => m.active)
  const ideas = []
  if (r) {
    if (texts.length) ideas.push('改为按' + texts[0].name + '分组')
    if (date && !r.plan.bucket) ideas.push('改为按月看趋势')
    if (r.plan.group) ideas.push('换成表格')
  } else {
    if (ctx.source.demo && metrics.some((m) => m.name === '营收'))
      ideas.push('分析本季度各区域营收及环比变化')
    if (texts.length) ideas.push('按' + texts[0].name + '看记录数')
    const num = cols.find((c) => c.kind === 'number')
    if (num) ideas.push('查看' + num.name + '合计')
    ideas.push('查看记录数')
  }
  return ideas
    .slice(0, r ? 2 : 3)
    .map((q) => '<button data-act="suggest" data-q="' + h(q) + '">' + h(q) + icon('arrowRight') + '</button>')
    .join('')
}

function previousTurns(ctx, r) {
  const turns = []
  const previous = ctx.previous && ctx.previous.id === r?.parent ? ctx.previous : null
  let parent = r?.parent
  if (previous) {
    turns.push(`<div class="sky-history">
      <div class="da-message">${h(previous.question)}</div>
      <div class="da-byline"><span class="da-agent">${icon('spark')}</span>DataAgent</div>
      <div class="da-answer">${story(previous, true)}</div>
      ${resultCard(previous, previous.chart, 'previous')}
      <button type="button" class="da-text-btn" data-act="proof" data-from="previous" aria-label="查看上次分析依据">${icon('trace')}查看分析依据</button></div>`)
    parent = previous.parent
  }
  while (parent && turns.length < 100) {
    const item = ctx.history.find((t) => t.id === parent)
    if (!item) break
    turns.unshift(
      '<button type="button" data-act="run" data-id="' +
        item.id +
        '" class="da-old">' +
        icon('history') +
        '<span>' +
        h(item.question) +
        '</span>' +
        icon('chevron') +
        '</button>',
    )
    parent = item.parent
  }
  return turns.join('')
}

function savedQuestion(r) {
  let text = r.question
  // Resolve the original demonstrative only for a single, verified scope.
  // Keep the original utterance unchanged in history and on the tooltip.
  if (r.scope_filters?.length === 1 && r.scope_filters[0].value != null)
    text = text.replace(/^只看这个(?:地区|区域|分组)?(?=，|,|$)/, () => '只看' + r.scope_filters[0].value)
  return `<div class="da-message" title="${h(r.question)}">${h(text)}</div>`
}

function resultCard(r, chart, from) {
  const kind = { bar: '柱状图', line: '折线图', table: '表格' }[chart.chart]
  const note = from === 'previous' ? '上次分析' : from === 'preview' ? '预览 · 未保存' : kind
  return `<button type="button" class="chat-graph-card da-result-card" data-act="result-card"
    data-from="${from}" aria-haspopup="dialog" aria-controls="drawer">
    <span class="chat-graph-icon">${icon(chart.chart)}</span>
    <span class="chat-graph-text"><strong>${h(resultTitle(r))}</strong>
    <small>${note} · ${number(r.current.total.value)} ${h(unit(r))}</small></span>${icon('chevron')}</button>`
}

function chat(ctx, r, chart, model, live) {
  const followUp = ctx.previous && ctx.previous.id === r?.parent
  return (
    '<section class="da-chat da-surface" aria-label="分析对话">' +
    '<div class="da-row da-thread-head"><h2>分析对话</h2><div class="da-actions">' +
    tool('history', 'history', '分析历史') +
    tool('new', 'plus', '新建分析') +
    '</div></div>' +
    '<div class="da-thread">' +
    previousTurns(ctx, r) +
    (r ? savedQuestion(r) : '') +
    (followUp
      ? ''
      : '<div class="da-byline"><span class="da-agent">' + icon('spark') + '</span>DataAgent</div>') +
    '<div class="da-answer">' +
    (r
      ? story(r)
      : '已经读入 <b>' +
        number(ctx.source.rows) +
        '</b> 条记录，共 ' +
        ctx.source.columns.length +
        ' 个字段。你可以直接提问，也可以选择字段和计算方式。') +
    '</div>' +
    (r ? resultCard(r, live?.preview ? r.chart : chart, live?.preview ? 'root' : 'current') : '') +
    (r && !followUp
      ? '<button type="button" class="da-text-btn" data-act="proof" data-from="' +
        (live?.preview ? 'root' : 'current') +
        '">' +
        icon('trace') +
        (r.current.check.empty ? '查看匹配情况' : '查看分析依据') +
        icon('chevron') +
        '</button>'
      : '') +
    (live?.preview ? resultCard(live.preview, chart, 'preview') : '') +
    (followUp
      ? '<div class="sky-return">'
      : '<div class="da-ideas"><small>' + (r ? '继续分析' : '试着提问') + '</small>') +
    suggestions(ctx, r) +
    '</div></div>' +
    (r ? '<div class="da-live-row" aria-live="polite"></div>' : '') +
    '<form class="da-composer" id="ask">' +
    (live?.focus
      ? btn(
          'clear-focus',
          (live.preview || r).plan.group + ' · ' + live.focus.label + '　×',
          '',
          'aria-label="取消选区"',
          'da-scope',
        )
      : '') +
    '<textarea rows="2" spellcheck="false" maxlength="500" aria-label="数据问题" placeholder="' +
    (live?.focus
      ? '例如，只看这个，换成按渠道'
      : live && ctx.source.demo && !followUp
        ? '例如，只看华东，换成按渠道'
        : r
          ? '继续提问，或调整分析条件…'
          : '想从这份数据了解什么？') +
    '"></textarea>' +
    (model ? '<small class="da-model-note" hidden>将问题和字段结构发给 ' + h(model) + '</small>' : '') +
    '<div class="da-row"><div class="da-actions">' +
    btn('edit', '编辑条件', 'settings', '', 'quiet') +
    (model
      ? '<label class="da-ai" title="' +
        h(model) +
        ' · 发送问题和字段结构，需核对计划"><input name="model" type="checkbox">使用模型</label>'
      : btn('settings', '配置模型', 'model', '', 'quiet')) +
    '</div><button type="submit" disabled class="da-send" title="发送" aria-label="发送">' +
    icon('send') +
    '</button></div></form></section>'
  )
}

function outcome(ctx, r, chart, preview) {
  const s = ctx.source
  if (!r)
    return (
      '<section class="da-result da-surface">' +
      empty(
        'bar',
        '选择第一个分析问题',
        '左侧提问，或用编辑器选择要汇总的字段、分组和日期。',
        btn('edit', '选择分析条件', 'settings', '', 'primary'),
      ) +
      '</section>'
    )
  const scope = r.scope_filters?.map((f) => f.value).join(' · ') || ''
  const cur = r.current
  const base = r.prior
  const metric = r.active_metric
  const type = chart.chart
  const segment = [
    ['bar', '柱状图'],
    ['line', '折线图'],
    ['table', '表格'],
  ]
    .map(([name, text]) =>
      tool('type', name, text, 'data-type="' + name + '" aria-pressed="' + (type === name) + '"'),
    )
    .join('')
  const stat = !metric ? '确认口径' : metric.origin === 'example' ? '示例口径' : '已确认口径'
  const evidence = cur.check.empty ? '暂无有效值' : '已复核 ' + number(cur.total.rows) + ' 条记录'
  return (
    '<section class="da-result da-surface" aria-label="分析结果">' +
    (preview
      ? '<div class="da-preview-bar"><span>' +
        h(scope + (r.plan.group || '') + '预览 · 未保存') +
        '</span><div class="da-actions">' +
        skyBtn('undo-preview', '回退', 'undo', '', 'quiet') +
        skyBtn('adopt', '采用结果', 'adopt', '', 'primary') +
        '</div></div>'
      : '') +
    '<div class="da-row da-result-heading"><div><h1>' +
    h(resultTitle(r)) +
    '</h1><div class="da-sub">' +
    span(cur) +
    (s.demo ? '　·　合成示例' : '') +
    (base ? '<span class="sky-comparison">比较期　' + span(base) + '</span>' : '') +
    '</div></div><div class="da-actions">' +
    (preview
      ? tool('trace', 'trace', '查看追踪')
      : tool('map', 'home', '打开结果画布', 'aria-haspopup="dialog" aria-controls="drawer"') +
        tool('pin', 'layers', r.pinned ? '移出看板' : '加入看板', 'aria-pressed="' + r.pinned + '"') +
        btn('export', '导出', 'download', 'aria-label="导出"')) +
    '</div></div>' +
    '<div class="da-summary"><div><span>' +
    h(metricTitle(r)) +
    (unit(r) ? '（' + h(unit(r)) + '）' : '') +
    '</span>' +
    '<div class="da-primary-number">' +
    number(cur.total.value) +
    '</div></div>' +
    (base
      ? '<div class="da-secondary"><span>' +
        contrast(r.plan) +
        '</span><strong class="' +
        quality(r.change) +
        '">' +
        pct(r.change) +
        '</strong></div>' +
        '<div class="da-secondary"><span>比较期</span><strong>' +
        number(base.total.value) +
        '</strong></div>'
      : '') +
    '</div>' +
    '<div class="da-row da-chartbar"><div class="da-legend"><span><i></i>' +
    (base ? '本期' : h(metricTitle(r))) +
    '</span>' +
    (base ? '<span title="' + span(base) + '"><i class="base"></i>比较期</span>' : '') +
    '</div>' +
    '<div class="da-actions"><div class="da-types" role="group" aria-label="图表类型">' +
    segment +
    '</div>' +
    tool('result-card', 'expand', '展开图表', 'aria-haspopup="dialog" aria-controls="drawer"') +
    '</div></div>' +
    (r.rows.length
      ? '<div class="da-chart" data-chart="' + type + '"></div>'
      : empty('search', '没有匹配记录', '试试调整时间或筛选条件。', btn('edit', '调整条件', 'edit'))) +
    (chart.omitted
      ? '<div class="da-note">显示' +
        (type === 'line' ? '末尾' : '前') +
        ' ' +
        chart.points.length +
        ' / ' +
        chart.total +
        ' 组，导出包含全部。</div>'
      : '') +
    (base
      ? '<div class="da-note da-period"><span>比较期　' +
        span(base) +
        '</span>' +
        (!preview && r.scope_filters && r.insights?.growth
          ? skyBtn('growth', '查看增长贡献', 'follow', '', 'sky-reopen')
          : '') +
        '</div>'
      : '') +
    '<div class="da-basis"><div class="da-row"><button class="da-text-btn" data-act="edit">' +
    icon('edit') +
    '<span>' +
    h(r.expression) +
    '</span></button>' +
    (preview ? '' : btn('confirm', stat, 'review', cur.check.empty ? 'disabled' : '', 'quiet')) +
    '</div>' +
    '<div class="da-row"><button class="da-audit" data-act="proof">' +
    icon(cur.check.empty ? 'info' : 'check') +
    evidence +
    (cur.check.missing ? ' · 缺失 ' + cur.check.missing + ' 条' : '') +
    '</button><div class="da-actions">' +
    (preview
      ? ''
      : btn('evidence', '明细', 'table', '', 'quiet') + btn('sql', 'SQL', 'prompt', '', 'quiet')) +
    '</div></div></div></section>'
  )
}

export function desk(ctx, r, chart, model, mobile, live) {
  return (
    '<div class="da-mobile-switch" role="group" aria-label="工作区视图">' +
    btn('mobile', '对话', 'spark', 'data-to="chat" aria-pressed="' + (mobile === 'chat') + '"') +
    btn('mobile', '结果', 'bar', 'data-to="result" aria-pressed="' + (mobile === 'result') + '"') +
    '</div>' +
    '<div class="da-desk" data-side="' +
    mobile +
    '">' +
    chat(ctx, live?.preview ? live.root : r, chart, model, live) +
    outcome(ctx, r, chart, live?.preview) +
    '</div>'
  )
}
