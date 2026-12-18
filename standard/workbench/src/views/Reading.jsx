import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { guard, mutate, side, useData, useAppStore, send } from '../store'

const names = { counter: '累计读数', period: '时段用量' }
const basis = {
  project: '沿用项目口径',
  confirmed: '已保存项目口径',
  question: '本次指定',
  header: '依据字段名称'
}

function Definition({ asset, field, method }) {
  const [editing, edit] = useState(false)
  const [busy, setBusy] = useState(false)
  const other = method === 'counter' ? 'period' : 'counter'
  async function apply(value) {
    setBusy(true)
    try {
      await mutate('reading-rule/' + asset.id, {
        version: asset.version,
        field,
        method: value,
        expected: method
      })
      edit(false)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="reading-definition">
      <div>
        <b className="ellipsis" title={field}>
          {field}
        </b>
        <span>{names[method]}</span>
        <button className="text-btn" onClick={() => edit(!editing)} disabled={busy}>
          {editing ? '取消' : '修改'}
        </button>
      </div>
      {editing && (
        <>
          <p>只影响之后的计算。清除后，下次需要时会重新询问。</p>
          <div className="decision-actions">
            <button disabled={busy} onClick={() => guard(() => apply(other))}>
              改为{names[other]}
            </button>
            <button disabled={busy} onClick={() => guard(() => apply(null))}>
              清除口径
            </button>
          </div>
        </>
      )}
    </div>
  )
}
export function ReadingRules({ asset }) {
  const rules = Object.entries(asset.readingRules || {})
  if (!rules.length && !asset.dateField) return null
  return (
    <section className="reading-rules">
      <h4>项目口径</h4>
      {asset.dateField && (
        <DateRule key={asset.id + asset.version + asset.dateField} asset={asset} />
      )}
      {rules.map(([field, method]) => (
        <Definition
          key={JSON.stringify([asset.id, asset.version, field, method])}
          field={field}
          method={method}
          asset={asset}
        />
      ))}
    </section>
  )
}

export function ReadingResponse({ turn, preview = false }) {
  const d = useData()
  const a = turn.answer
  const key = a.used[0],
    asset = d.byId[key],
    version = a.versions[key]
  const latest = d.turns.findLast((t) => t.task === turn.task)?.id === turn.id
  const pending = useAppStore((s) => s.pending[turn.task])
  const date = a.kind === 'date_question'
  const known = date ? asset.dateField : asset.readingRules?.[a.field]
  const options = date ? a.options.map((s) => [s, s]) : Object.entries(names)
  const showPoint = (point) => (
    <button
      onClick={() => side('source', { id: key, version, locate: point.index })}
      title={'查看源记录 · ' + point.row}
    >
      <span>{point.time}</span>
      <b>
        {point.value} <small>{a.unit}</small>
      </b>
    </button>
  )
  const decide = (choice) =>
    guard(() =>
      send(turn.task, choice ? (date ? '按「' + choice + '」' : names[choice]) : '先不算', {
        reply_to: turn.id
      })
    )
  if (a.kind === 'reading_skipped') return <p>{a.summary}</p>
  if (date || a.kind === 'reading_question')
    return (
      <section className="reading-question">
        <p>{a.summary}</p>
        {date ? (
          <div className="date-examples">
            {a.options.slice(0, 4).map((f) => {
              const col = asset.columns?.find((c) => c.name === f)
              return !a.stale && col ? (
                <span key={f}>
                  {f} · {col.min} 至 {col.max}
                </span>
              ) : null
            })}
          </div>
        ) : (
          <div className="reading-pair">
            {showPoint(a.start)}
            <ArrowRight size={17} />
            {showPoint(a.end)}
          </div>
        )}
        {a.stale ? (
          <p className="rule-tip">资料已更新，请引用当前版本重新提问。</p>
        ) : preview ? (
          <p className="rule-tip">请在任务对话中确认计算口径。</p>
        ) : (
          latest && (
            <>
              <div className="decision-actions">
                {known ? (
                  <button disabled={!!pending} onClick={() => decide(known)}>
                    沿用{date ? known : names[known]}
                  </button>
                ) : (
                  options.map(([method, label]) => (
                    <button disabled={!!pending} key={method} onClick={() => decide(method)}>
                      {label}
                    </button>
                  ))
                )}
                <button className="skip" disabled={!!pending} onClick={() => decide(null)}>
                  先不算
                </button>
              </div>
              <p className="rule-tip">确认后，项目中的其他任务也会沿用这列的口径。</p>
            </>
          )
        )}
      </section>
    )
  return (
    <section className="reading-result">
      <p>{a.summary}</p>
      <div className="reading-formula">{a.formula}</div>
      <div className="reading-basis">
        {basis[a.basis]}「{names[a.method]}」
        {a.stale ? (
          <span>资料已更新，保留原结果</span>
        ) : (
          ['confirmed', 'project'].includes(a.basis) && (
            <>
              {known !== a.method && <span>{known ? '当前口径已更改' : '当前口径已清除'}</span>}
              <button onClick={() => side('details', { id: key })}>查看口径</button>
            </>
          )
        )}
        <details>
          <summary>核对读数</summary>
          <div className="reading-pair">
            {showPoint(a.start)}
            <ArrowRight size={17} />
            {showPoint(a.end)}
          </div>
        </details>
      </div>
    </section>
  )
}

function DateRule({ asset }) {
  const [edit, toggle] = useState(false),
    [busy, disable] = useState(false)
  const dates = asset.columns.filter((c) => c.kind === 'date' && c.name !== asset.dateField)
  async function change(field) {
    disable(true)
    try {
      await mutate('date-rule/' + asset.id, {
        expected: asset.dateField,
        version: asset.version,
        field
      })
    } finally {
      disable(false)
    }
  }
  return (
    <div className="reading-definition">
      <div>
        <b>按时间分组</b>
        <span>{asset.dateField}</span>
        <button className="text-btn" disabled={busy} onClick={() => toggle(!edit)}>
          {edit ? '取消' : '修改'}
        </button>
      </div>
      {edit && (
        <>
          <p>更改默认日期不会改写历史结果。</p>
          <div className="decision-actions">
            {dates.map((c) => (
              <button disabled={busy} key={c.name} onClick={() => guard(() => change(c.name))}>
                改为{c.name}
              </button>
            ))}
            <button disabled={busy} onClick={() => guard(() => change(null))}>
              清除口径
            </button>
          </div>
        </>
      )}
    </div>
  )
}
export function DateBasis({ answer }) {
  const d = useData()
  const key = answer.used.find((k) => d.byId[k]?.type === 'table')
  const { basis: source, field } = answer.dateBasis
  if (!key) return null
  return (
    <div className="reading-basis">
      {basis[source]}「{field}」
      {!answer.stale && (
        <>
          {' '}
          {field !== d.byId[key].dateField && <span>当前口径已变更</span>}
          <button onClick={() => side('details', { id: key })}>查看口径</button>
        </>
      )}
    </div>
  )
}
