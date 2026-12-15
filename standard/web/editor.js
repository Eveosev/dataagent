import { h, icon, btn, tool, option, options, block, number, types } from './common.js'

export function editor(source, plan, question, reason, submit) {
  const cols = source.columns
  const list = (filter, current, none = '') =>
    (none ? option('', none, current) : '') +
    cols
      .filter(filter)
      .map((c) => option(c.name, c.name + ' · ' + types[c.kind], current))
      .join('')
  const nums = (c) => c.kind === 'number'
  const dates = (c) => c.kind === 'date'
  const all = () => true
  const filter = ({ field, value } = {}) => `<div class="da-filter">
    <select aria-label="筛选字段">${list(all, field)}</select>
    <span>=</span><input aria-label="筛选值" required maxlength="512" placeholder="等于…" value="${h(value)}">
    ${tool('drop-filter', 'close', '移除筛选')}</div>`
  const node = block(`<form id="build">
    ${reason ? `<div class="da-caution">${h(reason)}</div>` : ''}
    <label>分析问题<input name="question" value="${h(question)}" placeholder="本次分析的标题" maxlength="500"></label>
    <fieldset><legend>计算口径</legend>
      <div class="da-pair"><label>汇总方式<select name="op">${options({ count: '记录数', sum: '合计', avg: '平均值', min: '最小值', max: '最大值', distinct: '去重计数' }, plan.op)}</select></label>
      <label>统计字段<select name="field"></select></label></div>
      <label>扣减字段<select name="subtract">${list(nums, plan.subtract, '不扣减')}</select></label>
      <div class="da-filters">${(plan.filters || []).map(filter).join('')}</div>
      ${btn('filter', '添加筛选', 'plus', '', 'quiet')}
    </fieldset>
    <fieldset><legend>分组与时间</legend>
      <label>分组字段<select name="group">${list(all, plan.group, '不分组')}</select></label>
      <label>时间粒度<select name="bucket">${options({ '': '原始日期', day: '按天', month: '按月', quarter: '按季度', year: '按年' }, plan.bucket)}</select></label>
      <div class="da-pair"><label>时间范围<select name="period">${options({ all: '全部时间', month: '本月', quarter: '本季度', year: '本年', custom: '自定义' }, plan.period || 'all')}</select></label>
      <label>比较周期<select name="compare">${options({ none: '不比较', previous: '上一周期', year: '去年同期' }, plan.compare || 'none')}</select></label></div>
      <label>依据日期<select name="date">${list(dates, plan.date)}</select></label>
      <div class="da-pair" id="dates">
        <label>开始日期<input type="date" name="start" value="${h(plan.start)}"></label>
        <label>结束日期<input type="date" name="end" value="${h(plan.end)}"></label></div>
      <small class="da-period-note"></small>
    </fieldset>
    <label>图表类型<select name="chart">${options({ bar: '柱状图', line: '折线图', table: '表格' }, plan.chart || 'bar')}</select></label>
    <button class="da-btn primary da-submit" type="submit">${icon('spark')}运行分析</button>
  </form>`)
  const form = node.querySelector('form')
  const get = (name) => form.elements.namedItem(name)
  const val = (name) => get(name).value
  const toggle = (name, show) => {
    get(name).closest('label').hidden = !show
    get(name).disabled = !show
  }
  const filters = form.querySelector('.da-filters')
  function update() {
    const op = val('op')
    const count = op === 'count'
    const period = val('period')
    const validField = op === 'distinct' ? all : nums
    get('field').innerHTML = list(validField, val('field') || plan.field)
    toggle('field', !count)
    toggle('subtract', !count && op !== 'distinct')
    toggle(
      'bucket',
      cols.some((c) => c.name === val('group') && dates(c)),
    )
    toggle('date', period !== 'all')
    toggle('compare', period !== 'all' && val('group') !== val('date'))
    form.querySelector('#dates').hidden = period !== 'custom'
    for (const k of ['start', 'end']) get(k).required = period === 'custom'
    const ref = cols.find((c) => c.name === val('date'))
    form.querySelector('.da-period-note').textContent =
      period === 'all'
        ? ''
        : !ref
          ? '未检测到 YYYY-MM-DD 日期列。'
          : `数据范围 ${ref.min} 至 ${ref.max}。${period === 'custom' ? '起止日期均计入，上一周期按等长天数计算。' : '以数据最大日期定位本期。'}`
    form.querySelector('[data-act="filter"]').disabled = filters.children.length >= 8
    form.querySelectorAll('.da-filter').forEach((row, i) => {
      const id = 'values' + i
      const field = cols.find((c) => c.name === row.querySelector('select').value)
      row.querySelector('input').setAttribute('list', id)
      row.querySelector('datalist')?.remove()
      const choices = document.createElement('datalist')
      choices.id = id
      choices.innerHTML = field.examples
        .map((t) => option(t.value, t.value + ' · ' + t.count + ' 条', ''))
        .join('')
      row.append(choices)
    })
    get('field').required = !count
    get('date').required = period !== 'all'
  }
  update()
  form.addEventListener('change', update)
  form.addEventListener('click', (event) => {
    const b = event.target.closest('[data-act]')
    if (!b) return
    if (b.dataset.act === 'filter') {
      filters.insertAdjacentHTML('beforeend', filter())
      filters.lastElementChild.querySelector('select').focus()
    } else if (b.dataset.act === 'drop-filter') b.closest('.da-filter').remove()
    else return
    event.stopPropagation()
    update()
  })
  form.addEventListener('submit', (e) => {
    e.preventDefault()
    const spec = {}
    for (const key of ['op', 'field', 'subtract', 'group', 'bucket', 'period', 'compare', 'date', 'chart']) {
      if (!get(key).disabled && val(key)) spec[key] = val(key)
    }
    if (spec.period === 'custom') Object.assign(spec, { start: val('start'), end: val('end') })
    spec.filters = Array.from(filters.children, (row) => ({
      field: row.querySelector('select').value,
      value: row.querySelector('input').value,
    }))
    const summary =
      (spec.group ? '按' + spec.group + '分析' : '') + (spec.field || '') + get('op').selectedOptions[0].text
    submit(spec, val('question').trim() || summary)
  })
  return node
}

export function confirmForm(ctx, result, submit) {
  const metric = result.active_metric || ctx.metrics.find((m) => m.name === result.title)
  const form =
    block(`<form><div class="da-caution">仅在本次快照中复用。请确认适用范围、金额单位和筛选规则。</div>
    <p class="da-formula">${h(result.expression)}</p>
    <label>口径名称<input required name="name" maxlength="48" placeholder="例如 净营收" value="${h((metric?.name || result.title).slice(0, 48))}"></label>
    <label>单位<input name="unit" maxlength="16" placeholder="元、件、笔…" value="${h(metric?.unit)}"></label>
    <label>适用范围和业务说明<textarea name="note" required rows="4" maxlength="600" placeholder="说明适用的订单范围、核算时间或例外条件">${h(metric?.note)}</textarea></label>
    <div class="da-confirm-preview"></div><button type="submit" class="da-btn primary da-submit">确认并保存</button></form>`)
  const input = form.querySelector('[name="name"]')
  const version = () => ctx.metrics.find((m) => m.name === input.value.trim())
  function preview() {
    const before = version()
    const old = before?.expected?.value
    form.querySelector('.da-confirm-preview').innerHTML =
      `<p>${before ? '将保存为 v' + (before.version + 1) + '，保留上一版记录。' : '将创建新口径。'}</p>
      ${before ? `<p>原定义　${h(before.expression)}</p>` : ''}
      <p>本次复核　<strong>${number(result.current.total.value, 6)}</strong> · ${result.current.total.used} 条有效记录</p>
      ${old != null ? `<small>上次确认值为 ${number(old, 6)}，比较前请核对两个查询的时间范围。</small>` : ''}`
  }
  preview()
  input.addEventListener('input', preview)
  form.querySelector('form').addEventListener('submit', (e) => {
    e.preventDefault()
    submit({ ...Object.fromEntries(new FormData(e.target)), expected: version()?.version || 0 })
  })
  return form
}
