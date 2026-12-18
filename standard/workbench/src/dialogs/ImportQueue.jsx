import { useEffect, useRef, useState } from 'react'
import { File, LoaderCircle, X } from 'lucide-react'
import { modal, useData } from '../store'
import {
  useIngestion,
  approveImport,
  previewImport,
  dismissImport,
  retryImport,
  unlockImport,
  importConflicts,
  grantImport,
  localOnly
} from '../ingestion'
import { PasswordEntry, SampleApproval } from './ReaderReview'

const states = {
  reading: '正在读取',
  failed: '读取失败',
  permission: '确认授权',
  preview: '等待预览',
  conflict: '同名资料',
  password: '输入密码',
  review: '部分已加入',
  scope: '确认范围'
}

function Conflict({ job }) {
  const [modes, choose] = useState({})
  const conflicts = job.items.filter((item) => item.match && !item.match.same)
  return (
    <>
      {conflicts.map((item) => (
        <div className="import-conflict" key={item.token}>
          <p>
            {item.match.name} 已有 v{item.match.version}，内容不同。
          </p>
          <div className="import-links">
            {[
              ['replace', '更新版本'],
              ['copy', '另存一份']
            ].map(([v, label]) => (
              <button
                key={v}
                aria-pressed={modes[item.token] === v}
                onClick={() => choose({ ...modes, [item.token]: v })}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      ))}
      <div className="import-links">
        <button
          disabled={!conflicts.every((x) => modes[x.token])}
          onClick={() => importConflicts(job.id, modes)}
        >
          确认加入
        </button>
      </div>
    </>
  )
}
function Scope({ job }) {
  const [fields, set] = useState(
    () => job.selection || Object.fromEntries(job.items.map((x) => [x.ticket, x.fields]))
  )
  const valid =
    Object.keys(fields).length &&
    job.items.every((x) => !fields[x.ticket] || !x.fields.length || fields[x.ticket].length)
  return (
    <>
      <p>选择允许本项目使用的资料和字段。</p>
      {job.items.map((x) => {
        const selected = fields[x.ticket]
        return (
          <div className="retry-scope" key={x.ticket}>
            <label>
              <input
                type="checkbox"
                checked={!!selected}
                onChange={(e) => {
                  const next = { ...fields }
                  if (e.target.checked) next[x.ticket] = x.fields
                  else delete next[x.ticket]
                  set(next)
                }}
              />
              {x.name}
            </label>
            {selected &&
              x.fields.map((f) => (
                <label key={f}>
                  <input
                    type="checkbox"
                    checked={selected.includes(f)}
                    onChange={(e) =>
                      set({
                        ...fields,
                        [x.ticket]: e.target.checked
                          ? [...selected, f]
                          : selected.filter((k) => k !== f)
                      })
                    }
                  />
                  {f}
                </label>
              ))}
          </div>
        )
      })}
      {job.error && <p>{job.error}</p>}
      <div className="import-links">
        <button disabled={!valid} onClick={() => grantImport(job.id, fields)}>
          授权并加入
        </button>
      </div>
    </>
  )
}
function Actions({ job, model, onChat }) {
  const { status, id, reader, error } = job
  const [confirm, ask] = useState(status === 'permission')
  const permission = confirm && reader && model.ready
  const failed = status === 'failed' || status === 'permission'
  return (
    <div className="file-action">
      {status === 'password' && (
        <>
          <p>{error || '文件已加密，密码仅用于本次解锁。'}</p>
          <PasswordEntry onSubmit={(v) => unlockImport(id, v)} />
        </>
      )}
      {status === 'conflict' && <Conflict job={job} />}
      {status === 'scope' && <Scope job={job} />}
      {status === 'review' && <p>{error}</p>}
      {status === 'preview' && (
        <button className="text-btn" onClick={() => previewImport(id)}>
          预览后加入
        </button>
      )}
      {failed &&
        (permission ? (
          <SampleApproval
            model={model}
            reader={reader}
            onApprove={(v) => approveImport(id, v)}
            onLocal={() => {
              ask(false)
              localOnly(id)
            }}
          />
        ) : (
          <>
            <p>{error}</p>
            <div className="import-links">
              {job.modelIssue ? (
                <button onClick={() => modal('settings')}>模型设置</button>
              ) : (
                <button onClick={() => retryImport(id)}>重试</button>
              )}
              {!onChat && job.file && !job.ticket && (
                <details className="local-options">
                  <summary>指定读取方式</summary>
                  <div className="import-links">
                    {[
                      '按换行读取',
                      '按逗号分隔',
                      '按制表符分隔',
                      '按竖线分隔',
                      '按分号分隔',
                      '按空格分隔',
                      '按冒号分隔'
                    ].map((hint) => (
                      <button key={hint} onClick={() => retryImport(id, hint)}>
                        {hint}
                      </button>
                    ))}
                  </div>
                </details>
              )}
              {onChat && job.file && !job.ticket && (
                <button onClick={() => onChat(job)}>在对话中处理</button>
              )}
              {reader &&
                (model.ready ? (
                  <button onClick={() => ask(true)}>
                    {job.modelIssue ? '重新授权' : '确认授权'}
                  </button>
                ) : (
                  <button onClick={() => modal('settings')}>模型设置</button>
                ))}
            </div>
          </>
        ))}
      {status === 'review' && (
        <div className="import-links">
          <button onClick={() => dismissImport(id)}>知道了</button>
        </div>
      )}
    </div>
  )
}
function QueueRow({ job, model, onChat }) {
  const { id, status, name } = job
  const reading = status === 'reading'
  const selected = useIngestion((s) => s.selected === id)
  const ref = useRef(null)
  useEffect(() => {
    if (selected && !reading) ref.current?.scrollIntoView({ block: 'nearest' })
  }, [selected, reading])
  return (
    <div
      ref={ref}
      className={'import-job ' + status + (selected && !reading ? ' expanded' : '')}
      data-import-id={id}
    >
      <div className="import-job-heading">
        <button
          className="job-main"
          title={name}
          disabled={reading}
          aria-expanded={selected && !reading}
          onClick={() => useIngestion.setState({ selected: selected ? null : id })}
        >
          {reading ? <LoaderCircle size={14} className="animate-spin" /> : <File size={14} />}
          <span className="ellipsis">{name}</span>
          <small>{job.modelIssue ? '模型请求失败' : states[status]}</small>
        </button>
        {selected && !reading && status !== 'review' && (
          <button
            className="dismiss-import"
            aria-label="移除"
            title="从本次导入中移除"
            onClick={() => dismissImport(id)}
          >
            <X size={13} />
          </button>
        )}
      </div>
      {selected && !reading && <Actions key={status} job={job} model={model} onChat={onChat} />}
    </div>
  )
}
export function ImportQueue({ onChat }) {
  const d = useData()
  const { jobs, selected } = useIngestion()
  const list = jobs.filter((j) => j.pid === d.id)
  const pending = list.find((j) => j.status !== 'reading')
  useEffect(() => {
    if (pending && !list.some((j) => j.id === selected))
      useIngestion.setState({ selected: pending.id })
  }, [pending?.id, d.id])
  if (!list.length) return null
  return (
    <div className="import-queue">
      <div className="job-header" role="status">
        本次导入 <span>{list.length}</span>
      </div>
      {list.map((job) => (
        <QueueRow key={job.id} job={job} model={d.model} onChat={d.orca ? undefined : onChat} />
      ))}
    </div>
  )
}
