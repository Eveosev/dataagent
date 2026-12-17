import {
  h,
  icon,
  btn,
  tool,
  badge,
  empty,
  number,
  types,
  pct,
  resultTitle,
  unit,
  quality,
  span,
  dateText,
  pageTitle,
} from './common.js'
import { thumbnail } from './charts.js'
import { workbookReport } from './explore.js'

const box = (name, content, actions = '') => `<section class="da-surface da-section">
  <div class="da-row"><h2>${h(name)}</h2><div class="da-actions">${actions}</div></div>${content}</section>`
const table = (headers, rows) => `<div class="da-scroll"><table class="da-grid da-left">
  <thead><tr>${headers.map((t) => `<th>${h(t)}</th>`).join('')}</tr></thead>
  <tbody>${rows.map((row) => `<tr>${row.map((v) => `<td>${v == null ? '<span class="da-sub">空值</span>' : h(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
export const uploadButton = () => btn('upload', '导入数据', 'upload', '', 'primary')
export function startPage() {
  return `<div class="da-surface da-first">${empty(
    'database',
    '导入第一份数据',
    '支持 CSV、TSV、Excel、JSON、JSONL 和 SQLite。文件保存在本机工作区。',
    uploadButton(),
  )}</div>`
}

export function sources(ctx, index) {
  const s = ctx.source
  const list = index.sources
    .map(
      (
        v,
      ) => `<button class="da-source-choice" data-act="source" data-id="${v.id}" aria-pressed="${s.id === v.id}">
    ${icon('database')}<span><strong>${h(v.name)}${v.table ? ' / ' + h(v.table) : ''}</strong>
    <small>${number(v.rows)} 行　·　${dateText(v.created)}</small></span>${s.id === v.id ? icon('check') : ''}</button>`,
    )
    .join('')
  const fields = table(
    ['字段', '类型', '不同值', '空值', '常见值'],
    s.columns.map((c) => [
      c.name,
      types[c.kind],
      number(c.distinct),
      number(c.missing),
      c.examples
        .map((e) => e.value)
        .slice(0, 3)
        .join(' · '),
    ]),
  )
  const fde = s.fde
  return `<div class="da-page">${pageTitle('数据来源', '导入后生成独立快照。更新文件会保留原分析记录。', uploadButton())}
    <div class="da-source-layout"><aside>${box('数据快照', list)}</aside>
    <section class="da-stack">
      ${box(
        s.name,
        `<div class="da-facts">${s.demo ? badge('合成示例') : ''}${badge(s.kind.toUpperCase())}
          ${s.table ? badge(s.table) : ''}<span>${number(s.rows)} 行　${s.columns.length} 列</span>
          <span>${dateText(s.created)}</span></div>
        ${
          s.previous
            ? `<p class="da-note">${s.compatible ? '字段结构一致，上一版口径需重新运行并确认。' : '数据范围、字段或类型发生变化，旧口径已隔离。'}
          ${btn('source', '查看上一版', 'history', 'data-id="' + s.previous + '"', 'quiet')}</p>`
            : ''
        }
        <details><summary>快照与 FDE 证据</summary>
          <p class="da-code">${h(s.revision)}</p>
          ${
            fde
              ? `<p>${h(fde.claim)}</p><dl><dt>工作记录</dt><dd>${h(fde.work_id)}</dd>
          <dt>证据</dt><dd>${h(fde.evidence)}</dd><dt>字段知识</dt><dd>${h(fde.knowledge_id)} · v${fde.revision}</dd></dl>`
              : '<p>未启用 FDE Harness，此快照只保留本地记录。</p>'
          }
          </details>
          ${s.warnings.length ? `<p class="da-caution">${h(s.warnings.join(' '))}</p>` : ''}
          ${workbookReport(ctx)}`,
        btn('refresh', '更新文件', 'cycle') + btn('new', '开始分析', 'spark', '', 'primary'),
      )}
      ${box('字段概况', fields)}
      ${box(
        '数据预览',
        table(
          s.columns.map((c) => c.name),
          ctx.sample,
        ),
        badge('前 ' + ctx.sample.length + ' 行'),
      )}
    </section></div></div>`
}

function ruleItem(m, action = 'metric') {
  const candidate = action === 'candidate'
  const state = candidate ? '待复核' : m.origin === 'example' ? '示例' : m.active ? '本地已确认' : '已撤销'
  return `<article class="da-rule">
    <div><div class="da-actions"><h3>${h(m.name)}${m.unit ? '（' + h(m.unit) + '）' : ''}</h3>${badge(state, m.active && !candidate ? 'ok' : '')}<small>v${m.version}</small></div>
    <p>${h(m.expression)}</p><p class="da-sub">${h(m.note)}</p></div>
    <div class="da-actions">${m.active && !candidate ? btn('revoke', '撤销', '', 'data-name="' + h(m.name) + '"', 'quiet') : ''}
      ${btn(action, candidate ? '复核运行' : '使用口径', 'arrowRight', 'data-name="' + h(m.name) + '"')}</div></article>`
}

export function knowledge(ctx, checks) {
  const s = ctx.source
  const active = ctx.metrics.filter((m) => m.active)
  const pending = (s.candidates || []).filter((c) => !ctx.metrics.some((m) => m.name === c.name))
  const testRows = checks?.length
    ? table(
        ['口径', '预期', '本次', '结果'],
        checks.map((m) => [
          m.name + ' · v' + m.version,
          number(m.expected),
          number(m.actual),
          m.ok ? '一致' : '有差异',
        ]),
      )
    : '<p class="da-sub">在当前快照上重跑已保存的查询，对照预期合计和记录数。</p>'
  return `<div class="da-page">${pageTitle('业务口径', s.name + ' · 仅作用于当前快照', btn('skills', '导出知识包', 'download') + btn('edit', '新建分析', 'plus', '', 'primary'))}
    <div class="da-stack">${box(
      '可用口径',
      active.length
        ? active.map((m) => ruleItem(m)).join('')
        : empty(
            'review',
            '尚无已确认口径',
            '运行分析后，在结果底部确认口径，填写名称、单位和适用范围。',
            btn('edit', '编辑条件', 'settings'),
          ),
    )}
      ${pending.length ? box('上一版候选', pending.map((m) => ruleItem(m, 'candidate')).join('')) : ''}
      ${box('回归评测', testRows, btn('evaluate', '运行评测', 'cycle', active.length ? '' : 'disabled'))}
      ${
        ctx.versions.length
          ? box(
              '版本记录',
              table(
                ['口径', '版本', '变更', '定义', '时间'],
                ctx.versions.map((m) => [
                  m.name,
                  'v' + m.version,
                  m.origin === 'example' ? '示例' : m.active ? '确认' : '撤销',
                  m.expression,
                  dateText(m.created),
                ]),
              ),
            )
          : ''
      }
    </div></div>`
}

export function board(items, index) {
  return `<div class="da-page">${pageTitle('收藏看板', '收藏的结果绑定原始快照，打开后可以继续分析。', btn('new', '新建分析', 'plus', '', 'primary'))}
    ${
      !items.length
        ? `<div class="da-surface">${empty('layers', '还没有收藏', '在结果右上角选择“加入看板”，即可将多次分析放在一起。', btn('to-desk', '返回分析', 'arrowLeft'))}</div>`
        : `<div class="da-boards">${items
            .map(
              (r) => `<article class="da-surface da-section">
      <div class="da-row"><h2>${h(resultTitle(r))}</h2>${tool('unpin', 'close', '移出看板', 'data-id="' + r.id + '"')}</div>
      <p class="da-sub">${h(index.sources.find((s) => s.id === r.source_id)?.name)} · ${span(r.current)}</p>
      <p class="da-score">${number(r.current.total.value)} ${h(unit(r))}
        <small class="${quality(r.change)}">${r.prior ? pct(r.change) : ''}</small></p>
      <button type="button" class="da-mini" data-act="board-card" data-id="${h(r.id)}"
        aria-label="查看图表 · ${h(resultTitle(r))}" aria-haspopup="dialog" aria-controls="drawer">
        ${thumbnail(r, r.chart, 480, 202)}</button><div class="da-row"><span class="da-sub">${h(dateText(r.created))}</span>
      ${btn('run', '打开分析', 'arrowRight', 'data-source="' + r.source_id + '" data-id="' + r.id + '"')}</div></article>`,
            )
            .join('')}</div>`
    }</div>`
}

export function platform(p) {
  return `<div class="da-stack">${box(
    'DataAgent',
    table(
      ['组件', '版本或状态', '职责'],
      [
        ['Studio UI', 'local/studio-ui ' + p.studio, '导航、搜索、工作区和抽屉'],
        ['FDE Harness', p.fde || '未安装', '观测字段清单、核验证据与采用知识'],
        ['Mint Host', p.mint, '加载并执行四个只读插件'],
        [
          'AgentCPM 模型',
          p.model ? p.model_name + ' · 使用前需核对计划' : '未配置，使用本地问数',
          '根据问题与字段结构提出计划',
        ],
      ],
    ),
  )}
    ${box(
      '可独立复用的插件',
      table(
        ['包', '工具', '作用'],
        p.tools.map((t) => [t.plugin, t.name, t.description]),
      ),
    )}
    ${box(
      '工作区边界',
      `<p>数据快照、历史和已确认口径保存在运行该应用的机器上。不要在多人环境中共享此单用户入口。</p>
      <p>默认按数据中最大日期理解“本季度”等相对时间。支持一张表、一个聚合和一个分组。日期格式为 YYYY-MM-DD。</p>
      <p>缺失数据不补零。变化率以比较期绝对值为分母，比较期为零或缺失时不计算。金额使用浮点数，财务结算前请独立核查原账。</p>`,
    )}
    </div>`
}
export { table }
