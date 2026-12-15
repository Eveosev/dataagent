import {
  h,
  icon,
  btn,
  tool,
  empty,
  number,
  pct,
  title,
  unit,
  label,
  contrast,
  quality,
  span,
  metricTitle,
} from './common.js'

function story(r) {
  if (!r.current.total.rows) return '当前条件没有匹配记录。可以扩大日期范围，或移除一项筛选。'
  if (r.current.check.empty) return '找到匹配记录，但指标字段都是空值，无法得出数值结论。'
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
  let parent = r?.parent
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

function chat(ctx, r, model) {
  return (
    '<section class="da-chat da-surface" aria-label="分析对话">' +
    '<div class="da-row da-thread-head"><h2>分析对话</h2><div class="da-actions">' +
    tool('history', 'history', '分析历史') +
    tool('new', 'plus', '新建分析') +
    '</div></div>' +
    '<div class="da-thread">' +
    previousTurns(ctx, r) +
    (r ? '<div class="da-message">' + h(r.question) + '</div>' : '') +
    '<div class="da-byline"><span class="da-agent">' +
    icon('spark') +
    '</span>DataAgent</div>' +
    '<div class="da-answer">' +
    (r
      ? story(r)
      : '已经读入 <b>' +
        number(ctx.source.rows) +
        '</b> 条记录，共 ' +
        ctx.source.columns.length +
        ' 个字段。你可以直接提问，也可以选择字段和计算方式。') +
    '</div>' +
    (r
      ? '<button type="button" class="da-text-btn" data-act="proof">' +
        icon('trace') +
        (r.current.check.empty ? '查看匹配情况' : '查看分析依据') +
        icon('chevron') +
        '</button>'
      : '') +
    '<div class="da-ideas"><small>' +
    (r ? '继续分析' : '试着提问') +
    '</small>' +
    suggestions(ctx, r) +
    '</div></div>' +
    '<form class="da-composer" id="ask"><textarea rows="2" spellcheck="false" maxlength="500" aria-label="数据问题" placeholder="' +
    (r ? '继续提问，或调整分析条件…' : '想从这份数据了解什么？') +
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

function outcome(ctx, r, chart) {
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
    '<div class="da-row da-result-heading"><div><h1>' +
    h(title(r)) +
    '</h1><div class="da-sub">' +
    span(cur) +
    (s.demo ? '　·　合成示例' : '') +
    '</div></div><div class="da-actions">' +
    tool('map', 'expand', '打开结果画布') +
    tool('pin', 'layers', r.pinned ? '移出看板' : '加入看板', 'aria-pressed="' + r.pinned + '"') +
    btn('export', '导出', 'download', 'aria-label="导出"') +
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
    '<div class="da-types" role="group" aria-label="图表类型">' +
    segment +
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
    (base ? '<div class="da-note">比较期　' + span(base) + '</div>' : '') +
    '<div class="da-basis"><div class="da-row"><button class="da-text-btn" data-act="edit">' +
    icon('edit') +
    '<span>' +
    h(r.expression) +
    '</span></button>' +
    btn('confirm', stat, 'review', cur.check.empty ? 'disabled' : '', 'quiet') +
    '</div>' +
    '<div class="da-row"><button class="da-audit" data-act="proof">' +
    icon(cur.check.empty ? 'info' : 'check') +
    evidence +
    (cur.check.missing ? ' · 缺失 ' + cur.check.missing + ' 条' : '') +
    '</button><div class="da-actions">' +
    btn('evidence', '明细', 'table', '', 'quiet') +
    btn('sql', 'SQL', 'prompt', '', 'quiet') +
    '</div></div></div></section>'
  )
}

export function desk(ctx, r, chart, model, mobile) {
  return (
    '<div class="da-mobile-switch" role="group" aria-label="工作区视图">' +
    btn('mobile', '对话', 'spark', 'data-to="chat" aria-pressed="' + (mobile === 'chat') + '"') +
    btn('mobile', '结果', 'bar', 'data-to="result" aria-pressed="' + (mobile === 'result') + '"') +
    '</div>' +
    '<div class="da-desk" data-side="' +
    mobile +
    '">' +
    chat(ctx, r, model) +
    outcome(ctx, r, chart) +
    '</div>'
  )
}
