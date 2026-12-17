import { h, btn, link, block, badge, number, unit, pct, span, dateText, label } from './common.js'
import { table } from './pages.js'

export function history(ctx, r) {
  return block(
    ctx.history.length
      ? ctx.history
          .map(
            (
              item,
            ) => `<button data-act="run" data-id="${item.id}" class="da-record" aria-pressed="${r?.id === item.id}">
    <strong>${h(item.question)}</strong><span>${h(item.expression)}</span><small>${dateText(item.created)}　${item.pinned ? '已加入看板' : ''}</small></button>`,
          )
          .join('')
      : '<p>该快照还没有分析。</p>',
  )
}

export function proof(s, r, preview = false) {
  const m = r.active_metric
  const rows = [r.current, r.prior].filter(Boolean)
  const mark = r.evidence
  return block(`<h3>使用的数据</h3><p>${h(s.name)} · ${number(s.rows)} 行 · ${h(s.table || s.kind.toUpperCase())}</p>
    <small class="da-code">${h(r.revision)}</small>
    <h3>统计口径</h3><p>${h(r.expression)}</p>
    <p>${m ? badge(m.name + ' · v' + m.version + (m.origin === 'example' ? ' · 示例' : ' · 本地确认'), 'ok') + ' ' + h(m.note) : '本次为临时分析，尚无对应的有效口径。'}</p>
    ${r.metric && r.metric.digest !== m?.digest ? `<p class="da-caution">运行时曾引用 ${h(r.metric.name)} v${r.metric.version}，请留意口径变更。</p>` : ''}
    <h3>独立复算</h3><p class="da-sub">以 SQL 选出的明细重新聚合，复核合计值、匹配行数和有效行数。业务口径由使用者确认。</p>
    ${rows
      .map(
        (z, i) => `<div class="da-inspection"><strong>${i ? '比较期' : '本期'}　${span(z)}</strong>
      <div>SQL 汇总　${number(z.total.value, 6)}　明细复算　${number(z.check.expected, 6)}</div>
      <div>已匹配 ${z.total.rows} 行 · 有效 ${z.total.used} 行 · 缺失 ${z.check.missing} 行</div>
      ${preview ? '' : btn('evidence', '回查明细', 'table', 'data-scope="' + (i ? 'prior' : 'current') + '"', 'quiet')}</div>`,
      )
      .join('')}
    <h3>来源证据</h3>${
      mark
        ? `<p>FDE Harness 已核验并采用字段知识 v${mark.revision}。</p>
      ${s.fde?.handoff ? '<p>字段清单已通过文件级交接核验。此核验仅覆盖字段目录，不代表业务记录完整或口径已获批准。</p>' : ''}<dl><dt>工作记录</dt><dd>${h(mark.work_id)}</dd><dt>知识</dt><dd>${h(mark.knowledge_id)}</dd><dt>证据</dt><dd>${h(mark.evidence)}</dd></dl>`
        : preview
          ? '<p>这是只读预览。采用结果后可回查明细和来源证据。</p>'
          : '<p>本快照只保留本地数据锚点。</p>'
    }
    <div class="da-actions">${preview ? '' : btn('sql', '查看查询', 'prompt')}${btn('edit', '调整条件', 'edit')}</div>`)
}

// The toolbar and row actions address the current view. A prior snapshot's
// evidence is read-only until the user returns to that analysis.
export function historicalProof(s, r) {
  const panel = proof(s, r)
  panel.querySelectorAll('[data-act]').forEach((button) => button.remove())
  return panel
}

export function query(r) {
  return block(
    `<p class="da-sub">查询在独立的只读快照中执行。问号参数按顺序绑定，日期上界取截止日的次日。</p>${[
      r.current,
      r.prior,
    ]
      .filter(Boolean)
      .map(
        (obj, i) => `<h3>${i ? '比较期' : '本期'} · ${span(obj)}</h3>
      <pre>${h(obj.query.sql)}</pre><small>绑定参数</small>
      <pre>${h(JSON.stringify(obj.query.params, null, 2))}</pre>
      <details><summary>合计和明细查询</summary><pre>${h(obj.query.totalSql)}</pre><pre>${h(obj.query.detailSql)}</pre></details>`,
      )
      .join('')}`,
  )
}
function anchor(item) {
  const a = item.anchor.selector
  if (a.keys?.row != null) return '记录行 ' + a.keys.row
  if (a.keys?.line != null) return '文件行 ' + a.keys.line
  if (a.keys) return JSON.stringify(a.keys)
  if (a.kind === 'excel_cell') return a.sheet + '!' + a.range
  if (a.pointer) return a.pointer
  return '快照第 ' + (item.index + 1) + ' 条'
}
export function records(data, scope) {
  return block(`<p class="da-sub">${scope === 'prior' ? '比较期' : '本期'}匹配 ${number(data.total)} 行。定位列指向每条记录的首个原始锚点。</p>
    ${table(
      ['原始定位', ...data.fields],
      data.records.map((r) => [anchor(r), ...r.values]),
    )}
    <div class="da-row da-paging">${btn('evidence', '上一页', 'arrowLeft', `data-scope="${scope}" data-offset="${data.offset - 20}" ${data.offset === 0 ? 'disabled' : ''}`)}
    <span>${data.total ? data.offset + 1 : 0} – ${data.offset + data.records.length}</span>
    ${btn('evidence', '下一页', 'arrowRight', `data-scope="${scope}" data-offset="${data.offset + 20}" ${data.offset + data.records.length >= data.total ? 'disabled' : ''}`)}</div>`)
}

export function focusPoint(r, p, live, historical) {
  const insights = Object.values(r.insights || {}).filter((insight) => insight.label === p.label)
  return block(`<h3>${h(label(p))}</h3>
   ${insights.map(({ card }) => `<p>${h(card.title)}${card.percent ? ' · ' + h(card.percent) : ''}，${h(card.detail)}</p>`).join('')}
   <dl><dt>本期</dt><dd>${number(p.value, 6)} ${h(unit(r))}</dd>
   ${r.prior ? `<dt>比较期</dt><dd>${number(p.base, 6)}</dd><dt>变化</dt><dd>${pct(p.change)}</dd>` : ''}
   <dt>有效记录</dt><dd>${p.used} / ${p.rows}</dd></dl>
   ${!historical && r.plan.group && !r.plan.bucket && p.label != null ? (live && p.rows ? btn('focus', '选中并追问', 'spark', '', 'primary') : btn('drill', '只分析该分组', 'search', '', 'primary')) : ''}`)
}

export function reports(r) {
  return block(`<h3>${h(r.question)}</h3><p>报告包含汇总表、查询与参数、时间范围和来源版本。文件在本机生成。</p>
    <div class="da-actions">${link('/api/runs/' + r.id + '/report.html', 'HTML 报告', 'report')}${link('/api/runs/' + r.id + '/report.csv', '全量 CSV', 'table')}</div>`)
}
export function skills(s) {
  return block(`<h3>${h(s.name)}</h3><p>知识包包含来源结构、当前可用口径、查询参数及评测结果预期。通用 Runbook 可用于其他项目。</p>
     <p class="da-caution">导出会保留字段名、业务说明和筛选值，请按数据权限使用。原始行和字段样本不在包内。</p>
     ${link('/api/sources/' + s.id + '/skills', '下载 Skills 压缩包', 'download')}`)
}
