import { useState } from 'react'
import {
  ChartBar,
  ChartLine,
  CheckCheck,
  ChevronRight,
  Copy,
  Download,
  History,
  RotateCcw,
  Table2,
  ShieldCheck,
  CornerUpLeft,
  Link2,
  AudioLines,
  Quote
} from 'lucide-react'
import { Glyph, IconButton, ops, nfmt, clock } from '../ui'
import {
  useAppStore,
  useData,
  guard,
  plain,
  side,
  modal,
  openTab,
  graph,
  send,
  set,
  refToken
} from '../store'
import { request } from '../api'
import { DateBasis, ReadingResponse } from './Reading'
import { Table } from './Records'
import { AssistantText } from './AssistantText'

export function Question({ text, versions }) {
  const d = useData()
  return (
    <div className="question">
      <div>
        {text.split(/(⟪\w+⟫)/g).map((p, i) => {
          const k = p.match(/^⟪(\w+)⟫$/)?.[1]
          const past = versions?.[k] && versions[k] !== d.byId[k]?.version
          return k ? (
            <button
              key={i}
              onClick={() =>
                past ? side('source', { id: k, version: versions[k] }) : side('details', { id: k })
              }
            >
              @{d.byId[k]?.name || '资料不可用'}
              {past ? ' · v' + versions[k] : ''}
            </button>
          ) : (
            p
          )
        })}
      </div>
    </div>
  )
}
function Bars({ values, select, selected }) {
  const nums = values.map((v) => v.v).filter((v) => v != null)
  const min = Math.min(0, ...nums),
    max = Math.max(0, ...nums),
    span = max - min || 1
  const zero = 100 * (-min / span)
  return (
    <div className="bars">
      {values.map((v, i) => {
        const ratio = (v.v * 100) / span
        return (
          <button
            key={i}
            aria-pressed={selected === v.label}
            onClick={() => select(v.label)}
            title={(v.label ?? '空值') + ' · ' + (v.v ?? '无可用值') + ' · 查看 ' + v.n + ' 条记录'}
          >
            <span className="ellipsis">{v.label ?? '（空值）'}</span>
            <div className="bar-track">
              {zero > 0 && <i className="baseline" style={{ left: zero + '%' }} />}
              <span
                style={{ width: Math.abs(ratio) + '%', left: zero + Math.min(0, ratio) + '%' }}
                className={ratio < 0 ? 'negative' : ''}
              />
            </div>
            <b>{nfmt(v.v)}</b>
          </button>
        )
      })}
    </div>
  )
}
function Trend({ values, select, selected }) {
  const [idx, hover] = useState(values.length - 1)
  const index = Math.min(idx, values.length - 1)
  const value = values[index],
    nums = values.map((v) => v.v).filter((x) => x != null)
  const min = nums.length ? Math.min(...nums) : 0,
    max = nums.length ? Math.max(...nums) : 1
  const floor = min - (max - min || 1) * 0.14,
    h = max - min + 2 * (max - min || 1) * 0.14
  const x = (i) => 12 + (i / Math.max(1, values.length - 1)) * 476,
    y = (v) => 148 - ((v - floor) / h) * 132
  const path = values
    .map((v, i) =>
      v.v == null ? '' : (i && values[i - 1].v != null ? 'L' : 'M') + x(i) + ',' + y(v.v)
    )
    .join(' ')
  return (
    <div className="trend">
      <div className="trend-readout">
        <span>{value.label ?? '空值'}</span>
        <b>{nfmt(value.v)}</b>
        <span>{value.n} 行</span>
      </div>
      <svg viewBox="0 0 500 160" role="group" aria-label="时间趋势">
        {[0, 1, 2, 3].map((i) => (
          <line key={i} x1="12" y1={16 + i * 44} x2="488" y2={16 + i * 44} className="chart-grid" />
        ))}
        <path d={path} fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" />
        <line className="chart-guide" x1={x(index)} x2={x(index)} y1="10" y2="152" />
        {values.map((v, i) => (
          <g
            key={i}
            tabIndex={0}
            role="button"
            aria-pressed={selected === v.label}
            aria-label={v.label + ' ' + nfmt(v.v)}
            onFocus={() => hover(i)}
            onMouseMove={() => hover(i)}
            onClick={() => select(v.label)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') select(v.label)
            }}
          >
            {v.v != null && (
              <circle
                cx={x(i)}
                cy={y(v.v)}
                r={i === index ? 5 : values.length > 30 ? 1.8 : 3.5}
                fill={i === index ? 'var(--pane)' : 'currentColor'}
                stroke="currentColor"
                strokeWidth={2}
              />
            )}
            <rect
              x={x(i) - 238 / Math.max(1, values.length - 1)}
              y={0}
              width={476 / Math.max(1, values.length - 1)}
              height={159}
              fill="transparent"
            />
          </g>
        ))}
      </svg>
      <div className="trend-axis">
        <span>{values[0].label}</span>
        <span>{values.at(-1).label}</span>
      </div>
    </div>
  )
}
export function AnalysisChart({ answer: a, select, turn }) {
  const selected = useAppStore((s) =>
    s.side.mode === 'proof' && s.side.turn === turn ? s.side.group : undefined
  )
  const [table, showTable] = useState(false)
  const val = a.values
  if (!val?.length) return null
  const label = [a.plan.field, ops[a.plan.op]].filter(Boolean).join(' · ')
  if (!a.plan.group)
    return (
      <button
        className="single-number"
        title={String(a.total.v ?? '无可用值') + ' · 打开明细'}
        onClick={() => select()}
      >
        {nfmt(a.total.v)}
      </button>
    )
  const limit = a.temporal ? 120 : 16,
    shown = a.temporal ? val.slice(-limit) : val.slice(0, limit)
  return (
    <div className="chart">
      <div className="chart-head">
        <strong>{label}</strong>
        <small className="ellipsis">按{a.plan.group}</small>
        <span className="grow" />
        <div className="switcher">
          <IconButton
            size={14}
            label="图表"
            active={!table}
            icon={a.temporal ? ChartLine : ChartBar}
            onClick={() => showTable(false)}
          />
          <IconButton
            size={14}
            label="表格"
            active={table}
            icon={Table2}
            onClick={() => showTable(true)}
          />
        </div>
      </div>
      {table ? (
        <div className="chart-grid-table scroll">
          <table className="records">
            <thead>
              <tr>
                <th>{a.plan.group}</th>
                <th>{label}</th>
                <th>匹配行数</th>
              </tr>
            </thead>
            <tbody>
              {val.map((v, i) => (
                <tr key={i} aria-selected={selected === v.label} onClick={() => select(v.label)}>
                  <td>
                    <button>{v.label ?? '（空值）'}</button>
                  </td>
                  <td>{nfmt(v.v)}</td>
                  <td>{nfmt(v.n)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : a.temporal && shown.length > 1 ? (
        <Trend values={shown} selected={selected} select={select} />
      ) : (
        <Bars values={shown} selected={selected} select={select} />
      )}
      {!table && val.length > limit && (
        <button className="text-btn more-values" onClick={() => showTable(true)}>
          仅显示{a.temporal ? '最近' : '前'} {limit} 组，查看全部 {val.length} 组
        </button>
      )}
    </div>
  )
}
function Summary({ answer: a }) {
  if (a.kind !== 'analysis') return <p>{a.summary}</p>
  if (a.total.v == null) return <p>匹配到 {a.matched} 行，所选字段没有可用数值。</p>
  if (!a.plan.group) return null
  const v = a.values,
    first = v[0],
    last = v.at(-1)
  if (v.length === 1)
    return (
      <p>
        {first.label ?? '空值'} 的{a.plan.op !== 'count' && a.plan.field}
        {ops[a.plan.op]}为 <strong>{nfmt(first.v)}</strong>。
      </p>
    )
  return (
    <p>
      共 {nfmt(v.length)} {a.temporal ? '个时间点' : '组'}，
      {a.temporal ? (
        <>
          {first.label} 为 {nfmt(first.v)}，{last.label} 为 {nfmt(last.v)}。
        </>
      ) : (
        <>
          {first.label ?? '空值'}的{ops[a.plan.op]}为 {nfmt(first.v)}。
        </>
      )}{' '}
      整体{ops[a.plan.op]} <strong>{nfmt(a.total.v)}</strong>。
    </p>
  )
}
export function Citations({ answer: a }) {
  const d = useData()
  return a.hits?.length ? (
    <div className="citations">
      {a.note && <small>{a.note}</small>}
      {a.hits.map((x, i) => (
        <button
          className="quote"
          key={i}
          onClick={() => side('source', { id: x.k, version: a.versions[x.k], locate: x.i })}
        >
          <span>{x.line}</span>
          <small>
            <Quote size={12} />
            {d.byId[x.k].name} · 第 {x.locator} 行<ChevronRight size={12} />
          </small>
        </button>
      ))}
    </div>
  ) : null
}
function Review({ answer: a }) {
  const d = useData()
  return (
    <details className="review">
      <summary>
        <ChevronRight size={13} />
        {a.kind === 'proposal'
          ? '已生成条件'
          : a.snapshot
            ? '成果快照'
            : a.kind === 'analysis'
              ? a.proof?.verified
                ? '已完成计算和复核'
                : '已完成计算'
              : '已读取资料'}{' '}
        · {a.used.length} 项资产
      </summary>
      <div className="review-inner">
        {a.used.map((k) => (
          <button
            key={k}
            onClick={() =>
              a.versions?.[k] && d.byId[k]?.version !== a.versions[k]
                ? side('source', { id: k, version: a.versions[k] })
                : side('details', { id: k })
            }
          >
            <Glyph type={d.byId[k]?.type} size={13} />
            {d.byId[k]?.name} · v{a.versions[k] || 1}
          </button>
        ))}
        {a.edge && (
          <div>
            关联 · {a.edge.key} ↔ {a.edge.rightKey} · {a.edge.cardinality} · {a.edge.matched}/
            {a.edge.total} 行匹配
          </div>
        )}
        {a.proof && (
          <div>
            <ShieldCheck size={13} />
            {a.proof.engine} · {nfmt(a.matched)} / {nfmt(a.overall)} 行
          </div>
        )}
        {a.proof?.query && (
          <>
            <p>在已按条件筛选的快照上执行</p>
            <code>{a.proof.query}</code>
            <div>
              {Object.entries(a.proof.columns)
                .map(([k, v]) => v + ' = ' + k)
                .join(' · ')}
            </div>
          </>
        )}
      </div>
    </details>
  )
}
export function ResponseCard({ turn: t, saved = false, preview = false }) {
  const d = useData(),
    a = t.answer
  const [copied, copy] = useState(false)
  const chat = a.kind === 'chat'
  const running = chat && a.status === 'running'
  const busy = useAppStore((s) => !!s.pending[t.task])
  const savedAsset = d.assets.find((x) => x.turn === t.id)
  const task = t.task
  const valid = ['analysis', 'profile', 'quotes'].includes(a.kind)
  const reading = ['reading', 'reading_question', 'reading_skipped', 'date_question'].includes(
    a.kind
  )
  const liveTask = useAppStore((s) => s.session?.task)
  const editable = !d.orca || liveTask === task
  const blocked = a.kind === 'blocked'
  const linked = a.link && a.used?.filter((k) => d.byId[k]?.type === 'table')
  const resume =
    linked &&
    a.resume &&
    !preview &&
    !a.stale &&
    d.links.some((e) => e.valid && linked.includes(e.a) && linked.includes(e.b))
  const select = (group) => side('proof', { turn: t.id, answer: a, preview, group })
  async function recalc() {
    openTab(task)
    const names = a.used
      .filter((k) => d.byId[k]?.type !== 'report')
      .map(refToken)
      .join(' ')
    await send(task, names + ' 使用最新版本重算', { replay: a.replay || t.id })
  }
  function adjust() {
    modal('conditions', {
      task,
      ids: a.ids || a.used?.filter((k) => d.byId[k]?.type === 'table'),
      plan: a.plan,
      used: a.used
    })
  }
  async function retry() {
    const pinned = a.versions || {}
    const keys = new Set([
      ...Object.keys(pinned),
      ...Array.from(t.question.matchAll(/⟪(\w+)⟫/g), (m) => m[1])
    ])
    for (const key of keys) {
      const asset = d.byId[key]
      if (!asset || asset.blocked || pinned[key] !== asset.version) {
        throw Error('资料已更新或不可用，请编辑原问题并重新引用。')
      }
    }
    if (!d.model.ready) return modal('settings')
    await send(task, t.question, { mode: 'chat', versions: pinned, focus: undefined })
  }
  async function copyText() {
    await navigator.clipboard.writeText(
      [
        !chat && plain(t.question),
        !chat && a.title,
        a.summary,
        a.formula,
        a.total ? '整体 ' + nfmt(a.total.v) : '',
        ...(a.values?.map((v) => [v.label, v.v, v.n].join('\t')) || []),
        ...(a.hits?.map((h) => d.byId[h.k].name + ' ' + h.locator + ' · ' + h.line) || [])
      ]
        .filter(Boolean)
        .join('\n')
    )
    copy(true)
    setTimeout(() => copy(false), 1300)
  }
  return (
    <article
      className={'response ' + (chat ? 'assistant' : a.kind)}
      data-turn={t.id}
      data-status={a.status}
    >
      {!reading && !chat && a.kind !== 'clarify' && !blocked && !preview && <Review answer={a} />}
      {!reading && !chat && <h3>{a.title}</h3>}
      {a.stale && valid && (
        <div className="stale">
          <History size={14} />
          来源或关系已变化。这里保留原结果。
          {!preview && <button onClick={() => guard(recalc)}>用最新版本重算</button>}
        </div>
      )}
      {chat ? (
        <>
          <AssistantText text={a.summary} />
          {a.status && a.status !== 'completed' && (
            <p className="chat-status" role="status">
              {a.error ||
                {
                  running: '正在回复…',
                  stopped: '已停止生成',
                  interrupted: '上次回复已中断',
                  failed: '本次回复未完成'
                }[a.status]}
            </p>
          )}
        </>
      ) : reading ? (
        <ReadingResponse turn={t} preview={preview} />
      ) : (
        <Summary answer={a} />
      )}
      {a.kind === 'analysis' && <AnalysisChart answer={a} turn={t.id} select={select} />}
      {a.dateBasis && <DateBasis answer={a} />}
      {a.table && <Table fields={a.table.h} rows={a.table.r} />}
      <Citations answer={a} />
      {a.notes && <p className="analysis-notes">{a.notes}</p>}
      {!blocked && (
        <div className="answer-actions">
          {a.kind === 'analysis' && (
            <button className="proof-btn" onClick={() => select()}>
              核对明细{' '}
              <small>
                {nfmt(a.matched)} / {nfmt(a.overall)} 行
              </small>
            </button>
          )}
          {!preview &&
            (['analysis', 'empty', 'proposal'].includes(a.kind) ||
              (a.kind === 'clarify' && a.used?.some((k) => d.byId[k]?.type === 'table'))) &&
            !a.link && (
              <button onClick={adjust}>{a.kind === 'proposal' ? '核对并运行' : '调整条件'}</button>
            )}
          {(a.modelIssue ||
            (chat &&
              !running &&
              (a.status === 'failed' || (!d.model.ready && a.status !== 'completed')))) &&
            !preview && (
              <button className="proof-btn" onClick={() => modal('settings')}>
                {d.model.ready ? '模型设置' : '配置模型'}
              </button>
            )}
          {chat && !running && !preview && a.status !== 'completed' && d.model.ready && (
            <button disabled={busy} onClick={() => guard(retry)}>
              重试
            </button>
          )}
          {resume ? (
            <button
              className="proof-btn"
              onClick={() => guard(() => send(task, t.question, a.resume))}
            >
              <RotateCcw size={14} />
              {a.resume.model ? '关联已确认，向模型获取条件' : '关联已确认，继续分析'}
            </button>
          ) : (
            linked && (
              <button
                className="proof-btn"
                onClick={() => modal('relation', { a: linked[0], b: linked[1] })}
              >
                <Link2 size={14} />
                核对关联
              </button>
            )
          )}
          {a.replay && !preview && (
            <button onClick={() => guard(recalc)}>
              <RotateCcw size={14} />
              使用最新版本重算
            </button>
          )}
          {valid && !preview && (
            <IconButton
              label="导出结果"
              hint
              icon={Download}
              onClick={() =>
                guard(() => request(d.id + '/proof/' + t.id + '?summary=true&export=true'))
              }
            />
          )}
        </div>
      )}
      {editable && a.kind === 'clarify' && a.choices && (
        <div className="choice-list">
          {!d.assets.length && (
            <button className="secondary" onClick={() => modal('import')}>
              导入资料
            </button>
          )}
          {d.assets
            .filter((asset) => !asset.blocked)
            .slice(0, 8)
            .map((asset) => (
              <button
                key={asset.id}
                onClick={() =>
                  set({
                    editorRequest: {
                      task,
                      text: refToken(asset.id) + ' ' + t.question.replace(/⟪\w+⟫/g, '')
                    }
                  })
                }
              >
                <Glyph type={asset.type} />@{asset.name}
              </button>
            ))}
        </div>
      )}
      {a.used?.length > 0 && !blocked && (
        <div className="answer-refs">
          {a.used.map((k) => (
            <button
              key={k}
              onClick={() =>
                a.versions?.[k] && d.byId[k]?.version !== a.versions[k]
                  ? side('source', { id: k, version: a.versions[k] })
                  : side('details', { id: k })
              }
            >
              <Glyph type={d.byId[k]?.type} size={13} />
              {d.byId[k]?.name}
              {a.versions[k] !== undefined && a.versions[k] !== d.byId[k]?.version
                ? ' · v' + a.versions[k]
                : ''}
            </button>
          ))}
          {valid && (
            <button onClick={() => graph({ ...a, turn: t.id, preview })}>
              查看引用路径
              <ChevronRight size={11} />
            </button>
          )}
        </div>
      )}
      {!preview && !blocked && !running && (
        <div className="response-footer">
          {(!chat || a.summary) && (
            <IconButton
              icon={copied ? CheckCheck : Copy}
              label="复制回答"
              hint
              onClick={() => guard(copyText)}
            />
          )}
          {chat && a.status === 'completed' && (
            <IconButton
              icon={RotateCcw}
              disabled={busy}
              label="重新生成"
              hint
              onClick={() => guard(retry)}
            />
          )}
          {editable && (
            <IconButton
              icon={CornerUpLeft}
              label="编辑原问题"
              hint
              onClick={() => {
                openTab(task)
                set({ editorRequest: { task, text: t.question } })
              }}
            />
          )}
          {t.live === 1 && (
            <span>
              <AudioLines size={13} />
              SkyLive · 已采用
            </span>
          )}
          {a.snapshot ? (
            <button onClick={() => openTab(a.snapshot)}>打开原成果</button>
          ) : (
            valid &&
            !saved && (
              <button
                onClick={() =>
                  savedAsset
                    ? openTab(savedAsset.id)
                    : modal('save', { turn: t.id, name: a.title.slice(0, 90) })
                }
              >
                {savedAsset ? '已保存' : '保存为成果'}
              </button>
            )
          )}
          <small>{clock(t.created)}</small>
          {chat && a.model && <small className="ellipsis">{a.model}</small>}
        </div>
      )}
    </article>
  )
}
