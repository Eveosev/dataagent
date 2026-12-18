import { useEffect } from 'react'
import { create } from 'zustand'
import { get, guard, taskFor, newTask, openTab, set, toast, useData, useAppStore } from '../store'
import { inspectImport, previewImport, retryImport, useIngestion } from '../ingestion'
import { Question } from './Response'

// A file that has not been read or granted is not a project asset. Recovery
// messages and drafts stay in this window and never enter analysis history.
const useRecovery = create(() => ({ byTask: {} }))
const current = (task) => useRecovery.getState().byTask[task]
function write(task, value) {
  useRecovery.setState((s) => ({ byTask: { ...s.byTask, [task]: value } }))
}
export function startRecovery(job) {
  return guard(async () => {
    if (job.pid !== get().data.id) return
    let task = taskFor()?.id
    if (!task || task === get().session?.task || get().pending[task]) task = await newTask()
    if (!task || get().data.id !== job.pid) return
    openTab(task)
    if (current(task)?.id === job.id) return
    write(task, {
      id: job.id,
      pid: job.pid,
      name: job.name,
      reason: job.error,
      replies: [],
      draft: ''
    })
  })
}
const prompts = ['按换行读取', '按竖线分隔', '按制表符分隔', '按逗号分隔']

export function useImportHelp(task, live) {
  const d = useData()
  const entry = useRecovery((s) => s.byTask[task])
  const job = useIngestion((s) => s.jobs.find((j) => j.id === entry?.id && j.pid === d.id))
  const request = useAppStore((s) => s.editorRequest)
  const asking = useAppStore((s) => s.pending[task])
  const restoring =
    request?.task === task && (request.ids?.length || request.text || request.prefix)
  useEffect(() => {
    if (entry && (asking || restoring)) write(task, null)
  }, [entry, task, asking, restoring])
  if (live || entry?.pid !== d.id || asking || restoring) return null
  const waiting = job?.status === 'reading' || entry.pending
  const active = waiting || (job?.file && ['failed', 'permission'].includes(job.status))
  const ready = entry.ids?.filter((id) => d.byId[id] && !d.byId[id].blocked)
  function close() {
    if (current(task) === entry) write(task, null)
  }
  function draft(text) {
    const previous = current(task)
    if (previous?.id === entry.id && !previous.pending && previous.draft !== text)
      write(task, { ...previous, draft: text })
  }
  async function retry(text) {
    const previous = current(task)
    if (!text.trim() || !job || waiting || previous?.id !== entry.id || previous.pending) return
    if ([...text].length > 480) return toast('请把读取方式缩短到 480 字以内。', true)
    const sent = {
      ...previous,
      pending: true,
      draft: '',
      replies: [...previous.replies, { text, error: '' }]
    }
    write(task, sent)
    try {
      const value = await retryImport(job.id, text.trim())
      if (current(task) === sent)
        write(task, {
          ...sent,
          pending: false,
          ids: value.ids,
          replies: [...previous.replies, { text, error: value.error }]
        })
    } finally {
      if (current(task) === sent) write(task, { ...sent, pending: false })
    }
  }
  return { entry, job, task, ready, waiting, active, retry, close, draft }
}

export function ImportHelp({ help }) {
  const d = useData()
  const { entry, job, task, ready, waiting, active, retry, close } = help
  return (
    <div className="exchange recovery">
      <article className="response">
        <h3>{entry.name}</h3>
        <p>{entry.reason}</p>
      </article>
      {entry.replies.map(({ text, error }, i) => (
        <div key={i} className="recovery-turn">
          <Question text={text} />
          {i < entry.replies.length - 1 && (
            <article className="response">
              <p>{error || '未能按这种方式读取。'}</p>
            </article>
          )}
        </div>
      ))}
      <article className="response" aria-live="polite">
        {waiting ? (
          <p role="status">正在本机重试…</p>
        ) : ready?.length ? (
          <>
            <p>已读出 {ready.length} 项资料，可以继续分析。</p>
            <div className="decision-actions">
              {ready.map((id) => (
                <button
                  key={id}
                  onClick={() => {
                    close()
                    openTab(task)
                    set({ editorRequest: { task, ids: [id] } })
                  }}
                >
                  @{d.byId[id].name}
                </button>
              ))}
            </div>
          </>
        ) : active ? (
          <>
            {entry.replies.length > 0 && <p>{job.error || '未能按这种方式读取。'}</p>}
            <p>如果是文本文件，可以告诉我每行怎么分列，或把每行作为一段原文读取。</p>
            <div className="decision-actions">
              {prompts.map((text) => (
                <button key={text} onClick={() => guard(() => retry(text))}>
                  {text}
                </button>
              ))}
            </div>
          </>
        ) : job?.status === 'preview' ? (
          <>
            <p>文件已读出，预览并确认后就能在对话里使用。</p>
            <button
              className="text-btn"
              onClick={() => {
                close()
                previewImport(job.id)
              }}
            >
              预览资料
            </button>
          </>
        ) : job ? (
          <>
            <p>
              {job.status === 'scope'
                ? '已识别文件结构，请确认允许项目使用的字段。'
                : '请回到资料栏核对来源和读取权限。'}
            </p>
            <button
              className="text-btn"
              onClick={() => {
                close()
                inspectImport(job.id)
              }}
            >
              查看资料
            </button>
          </>
        ) : (
          <p>请回到项目资产查看当前资料。</p>
        )}
      </article>
    </div>
  )
}
