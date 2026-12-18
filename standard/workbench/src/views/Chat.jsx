import { useEffect, useRef, useLayoutEffect } from 'react'
import { FileInput, ScanSearch, AtSign, LoaderCircle } from 'lucide-react'
import { Composer } from './Composer'
import { ResponseCard, Question } from './Response'
import { Glyph, info } from '../ui'
import { set, useAppStore, useData, useStreams, modal, refresh } from '../store'
import { AssistantText } from './AssistantText'
import { ImportHelp, useImportHelp } from './ImportHelp'
import { LiveDock } from '../live/LiveProvider'

function EmptyChat({ task }) {
  const d = useData(),
    available = d.assets.filter((a) => !a.blocked)
  const list = available.slice(0, 6)
  return (
    <div className="empty-chat">
      <img width="34" height="34" src="/static/icon.svg" alt="" />
      <h2>想从哪里开始？</h2>
      <p>
        {available.length
          ? '直接提问，或用 @ 引用项目资料。'
          : '可以先聊聊思路，也可以添加资料一起分析。'}
      </p>
      {!available.length ? (
        <div className="empty-actions">
          <button className="primary" onClick={() => modal('import')}>
            <FileInput size={15} />
            导入资料
          </button>
          <button className="secondary" onClick={() => modal('discover')}>
            <ScanSearch size={15} />
            FDE 探查
          </button>
        </div>
      ) : (
        <div className="scope-list">
          {list.map((a) => (
            <button key={a.id} onClick={() => set({ editorRequest: { task, ids: [a.id] } })}>
              <Glyph type={a.type} />
              <span className="ellipsis">{a.name}</span>
              <small>{info(a)}</small>
              <AtSign size={13} />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
function PendingReply({ pending }) {
  const text = useStreams((s) => s[pending.requestId])
  return (
    <div className="exchange">
      <Question text={pending.question} versions={pending.versions} />
      {text ? (
        <article className="response streaming" aria-busy="true">
          <AssistantText text={text} />
        </article>
      ) : (
        <div className="thinking" role="status">
          <LoaderCircle size={15} className="animate-spin" />
          正在处理…
        </div>
      )}
    </div>
  )
}

export function Chat({ task }) {
  const d = useData(),
    turns = d.turns.filter((t) => t.task === task)
  const pending = useAppStore((s) => s.pending[task]),
    session = useAppStore((s) => s.session)
  const scroll = useRef(null),
    pinned = useRef(true),
    last = turns.at(-1)
  // A layout or project refresh may expose the turn while the stream is
  // still active. Render only one copy and recover its status after reload.
  const stored = pending && turns.find((t) => t.answer.requestId === pending.requestId)
  const recovering =
    !pending && turns.find((t) => t.answer.kind === 'chat' && t.answer.status === 'running')?.answer
  // A revoked turn keeps its request ID but no longer carries content.
  // Hide our local stream immediately, even if the remote model stalls.
  const revoked = stored?.answer.kind === 'blocked'
  const active = pending?.started && pending.mode !== 'data' && !revoked ? pending : recovering
  useEffect(() => {
    if (!recovering) return
    let disposed = false,
      timer
    async function poll() {
      try {
        await refresh(d.id)
      } catch {
        // Keep the transcript visible through temporary service interruptions.
      }
      if (!disposed) timer = setTimeout(poll, 1500)
    }
    timer = setTimeout(poll, 900)
    return () => {
      disposed = true
      clearTimeout(timer)
    }
  }, [d.id, recovering?.requestId])
  const live = task === session?.task
  const help = useImportHelp(task, live)
  const showEditor = !live || !session.call || session.keyboard
  useLayoutEffect(() => {
    if (pending) pinned.current = true
    if (scroll.current && pinned.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [last?.id, pending, session?.task, showEditor, help?.entry.replies, help?.waiting])
  useLayoutEffect(() => {
    const el = scroll.current
    const observer = new ResizeObserver(() => {
      if (pinned.current) el.scrollTop = el.scrollHeight
    })
    observer.observe(el)
    observer.observe(el.firstElementChild)
    return () => observer.disconnect()
  }, [])
  return (
    <div className={'chat ' + (live ? 'live-chat' : '')}>
      <div
        className="conversation scroll"
        ref={scroll}
        onScroll={(e) => {
          const el = e.currentTarget
          pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 35
        }}
      >
        <div className="chat-width">
          {!turns.length && !pending && !help ? (
            <EmptyChat task={task} />
          ) : (
            turns.map((t) =>
              t === stored && !revoked && t.answer.status === 'running' ? (
                <PendingReply pending={pending} key={t.id} />
              ) : (
                <div className="exchange" key={t.id}>
                  {t.question && <Question text={t.question} versions={t.answer.versions} />}
                  <ResponseCard turn={t} />
                </div>
              )
            )
          )}
          {help && <ImportHelp help={help} />}
          {pending && !stored && <PendingReply pending={pending} />}
        </div>
      </div>
      <div className="chat-width dock">
        <LiveDock task={task} />
        {showEditor && (
          <Composer
            key={help?.active ? help.entry.id : task}
            task={task}
            previous={last?.answer}
            activeRequest={active?.requestId}
            recovery={help?.active ? help : null}
          />
        )}
      </div>
    </div>
  )
}
