import { useEffect, useState, useRef } from 'react'
import {
  AudioLines,
  Check,
  LoaderCircle,
  PhoneOff,
  X,
  Volume2,
  VolumeX,
  Mic,
  MicOff,
  Keyboard,
  Square,
  ChevronDown,
  ArrowUpRight,
  History,
  Pause,
  Play,
  Bookmark,
  Maximize2,
  Minimize2,
  TriangleAlert
} from 'lucide-react'
import {
  useAppStore,
  get,
  set,
  refresh,
  side,
  guard,
  modal,
  useData,
  openTab,
  toast
} from '../store'
import { IconButton } from '../ui'
import { ResponseCard, Question } from '../views/Response'
import { adoptJob, cancelJob, eligible, patchLive, endSession } from './actions'
import { sourceNames, focusFor, needsResult } from './frames'

export function LiveProvider() {
  const d = useData(),
    session = useAppStore((s) => s.session)
  const pending = d.previews.some((p) => p.status === 'running')
  useEffect(() => {
    if (!pending) return
    let locked = false
    const id = setInterval(() => {
      if (locked) return
      locked = true
      guard(() => refresh().finally(() => (locked = false)))
    }, 500)
    return () => clearInterval(id)
  }, [pending, d.id])
  useEffect(() => {
    if (!session) return
    const task = d.tasks.find((t) => t.id === session.task)
    if (
      !task ||
      task.archived ||
      (session.call?.config.revision && session.call.config.revision !== d.duplex.revision)
    ) {
      endSession()
      toast('任务或实时配置已变更，SkyLive 已结束。')
      return
    }
    if (session.call?.sharing) session.call.refreshChart()
  }, [d, session?.call])
  useEffect(() => {
    const release = () => get().session?.call?.close()
    window.addEventListener('pagehide', release)
    return () => window.removeEventListener('pagehide', release)
  }, [])
  return null
}
export function Preview({ job }) {
  const p = useData().previews.find((x) => x.id === job)
  return (
    <div className="details-view scroll sky-preview">
      {!p ? (
        <p>未找到活动的预览。</p>
      ) : (
        <>
          <small className="sky-key">
            <AudioLines size={13} />
            SkyLive · 尚未写入对话
          </small>
          <Question text={p.question} />
          {p.status === 'ready' ? (
            <ResponseCard turn={p} preview />
          ) : (
            <p>{p.status === 'running' ? '正在计算…' : '分析中断，请重新提问。'}</p>
          )}
          <div className="detail-actions">
            {eligible(p) && (
              <button className="primary" onClick={() => guard(() => adoptJob(p))}>
                <Check size={14} />
                采用到任务
              </button>
            )}
            <button className="secondary" onClick={() => guard(() => cancelJob(p.id))}>
              {p.status === 'running' ? '停止分析' : '丢弃预览'}
            </button>
          </div>
          <p className="muted">采用后，问题、计算条件和证据保存在原任务中。</p>
        </>
      )}
    </div>
  )
}
const stamp = (n) =>
  [Math.floor(n / 60), Math.floor(n % 60)].map((i) => String(i).padStart(2, '0')).join(':')
function Counter({ since }) {
  const [t, clock] = useState(Date.now)
  useEffect(() => {
    const id = setInterval(() => clock(Date.now()), 500)
    return () => clearInterval(id)
  }, [since])
  return <time>{stamp(Math.max(0, t - since) / 1000)}</time>
}
function ShareThumb({ call }) {
  const canvas = useRef()
  useEffect(() => {
    if (!call.sharing) return
    const draw = () => {
      const src = call.sharing.canvas
      if (src.width && canvas.current)
        canvas.current.getContext('2d').drawImage(src, 0, 0, 224, 126)
    }
    draw()
    const id = setInterval(draw, 550)
    return () => clearInterval(id)
  }, [call])
  return <canvas width={224} height={126} ref={canvas} aria-label="当前发送的画面" />
}
function Track({ data, y, color }) {
  return (
    <g>
      <path d={`M0 ${y}H360`} stroke="#424c59" strokeDasharray="2 3" />
      {data.map((v, i) => {
        const h = Math.min(14, Math.pow(v, 0.62) * 30)
        if (h < 1.25) return null
        return (
          <line
            key={i}
            x1={i * 4 + 2}
            x2={i * 4 + 2}
            y1={y - h}
            y2={y + h}
            stroke={color}
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        )
      })}
    </g>
  )
}
function Sound({ s }) {
  const { call, ready } = s
  const [time, tick] = useState(0)
  useEffect(() => {
    if (!call || !ready) return
    const timer = setInterval(() => {
      if (call.closed) return
      const t = call.context.currentTime
      call.timeline.prune(t)
      tick(t)
    }, 90)
    return () => clearInterval(timer)
  }, [call, ready])
  const seconds = s.browseReplay ? Math.min(45, Math.max(7, time)) : 7
  const end = Math.max(time, seconds),
    start = end - seconds
  const values = (i) =>
    Array.from(call.timeline.envelope(i, start, end, 90)).map((v, n) =>
      start + (seconds * n) / 90 > time ? 0 : v
    )
  const marks = call.timeline.marks.filter((m) => m.at > start)
  const replay = call.timeline.allowReplay && s.speaker
  const select = (e) => {
    if (!replay || !ready) return
    const rect = e.currentTarget.getBoundingClientRect()
    const at = start + ((e.clientX - rect.x) * seconds) / rect.width
    if (at <= time) call.review(at)
  }
  const latest = call.timeline.marks.at(-1)
  const pending = s.submitting || s.playing
  const response = s.replaying
    ? '正在回听，麦克风暂时关闭'
    : s.interrupted
      ? '讲解已停止，分析不受影响'
      : s.caption ||
        (s.playing
          ? '正在回应…'
          : s.job
            ? '分析结果可在预览中核对'
            : pending
              ? '正在分析…'
              : s.notice || '等待提问')
  const [seek, seekTo] = useState(2)
  return (
    <>
      <div className="duet">
        <div className="duet-labels">
          <strong>
            <Mic size={14} />你
          </strong>
          <strong>
            <AudioLines size={14} />
            SkyLive
          </strong>
        </div>
        <div className={'wave-field ' + (replay ? 'wave-seek' : '')} data-wave>
          <svg
            viewBox="0 0 360 88"
            preserveAspectRatio="none"
            aria-label="你和 SkyLive 的实际音量"
            role="img"
            onClick={select}
          >
            <Track data={values(0)} y={20} color="#c0a8f1" />
            <Track data={values(1)} y={68} color="#71d1bf" />
            {ready && (
              <line
                x1={Math.min((time / seconds) * 359, 359)}
                x2={Math.min((time / seconds) * 359, 359)}
                y1="9"
                y2="79"
                stroke="#cbd3de55"
                strokeDasharray="1.5 2.5"
              />
            )}
          </svg>
          {marks.map((m) => (
            <div
              key={m.at}
              className="track-marker"
              style={{ left: (100 * (m.at - start)) / seconds + '%' }}
            />
          ))}
          {latest && latest.at > start && (
            <button
              className="latest-marker"
              style={{
                left: `clamp(22px, ${(100 * (latest.at - start)) / seconds}%, calc(100% - 22px))`
              }}
              disabled={!replay}
              aria-label={'回听' + latest.which}
              title={replay ? '回听前后片段' : '本次未开启回听'}
              onClick={() => call.review(latest.at)}
            >
              {replay && <Play size={9} fill="currentColor" />}
              {latest.which}
            </button>
          )}
        </div>
        <div className="duet-copy">
          <div title={s.heard || ''}>
            <span className={'ellipsis ' + (!s.heard ? 'muted' : '')}>
              {s.heard ||
                (s.muted ? '麦克风已关闭' : ready ? '可以直接提问，或随时插话' : '等待连接…')}
            </span>
            {s.heard && <small>{s.from}</small>}
          </div>
          <div title={response}>
            <span
              className={
                'ellipsis ' +
                (s.interrupted && !s.replaying ? 'warning' : !s.caption ? 'muted' : '')
              }
            >
              {response}
            </span>
          </div>
        </div>
      </div>
      {s.browseReplay && replay && (
        <div className="seek-history">
          <span>最近 {Math.max(1, Math.floor(Math.min(time, 45)))} 秒</span>
          <input
            type="range"
            aria-label="选择回听位置"
            min={-Math.max(1, Math.floor(Math.min(time, 45)))}
            step="0.5"
            max="0"
            value={-Math.min(seek, Math.floor(time))}
            onChange={(e) => seekTo(-Number(e.target.value))}
          />
          <button onClick={() => call.review(Math.max(0, time - seek))} disabled={!ready}>
            <Play size={12} />
            回听 {Math.min(seek, Math.floor(time))} 秒前
          </button>
        </div>
      )}
    </>
  )
}
function JobStrip({ p, s }) {
  const adopted = useData().turns.find((t) => t.id === s?.adopted)
  const saved = useData().assets.find(
    (a) => adopted && a.turn === adopted.id && a.type === 'report'
  )
  if (!p && adopted)
    return (
      <div className="job-line adopted-line">
        <Check size={15} />
        <span className="ellipsis">{adopted.answer.title} · 已采用</span>
        <span className="grow" />
        {['analysis', 'quotes', 'profile'].includes(adopted.answer.kind) &&
          !adopted.answer.snapshot && (
            <button
              onClick={() =>
                saved
                  ? openTab(saved.id)
                  : modal('save', { turn: adopted.id, name: adopted.answer.title.slice(0, 90) })
              }
            >
              <Bookmark size={13} />
              {saved ? '已保存' : '保存为成果'}
            </button>
          )}
      </div>
    )
  if (!p) return null
  const waiting = p.status === 'running'
  return (
    <div className="job-line">
      {waiting ? (
        <LoaderCircle size={15} className="animate-spin" />
      ) : eligible(p) ? (
        <Check size={15} />
      ) : (
        <TriangleAlert size={15} />
      )}
      <button className="job-link" onClick={() => side('preview', { job: p.id })}>
        <span className="ellipsis">{p.answer?.title || (waiting ? '正在分析…' : '分析中断')}</span>
        <span>
          预览
          <ArrowUpRight size={12} />
        </span>
      </button>
      <span className="grow" />
      {eligible(p) && (
        <button className="job-adopt" onClick={() => guard(() => adoptJob(p))}>
          <Check size={13} />
          采用
        </button>
      )}
      {waiting ? (
        <button className="danger" onClick={() => guard(() => cancelJob(p.id))}>
          <Square size={12} />
          停止分析
        </button>
      ) : (
        <IconButton
          label="丢弃预览"
          icon={X}
          size={14}
          onClick={() => guard(() => cancelJob(p.id))}
        />
      )}
    </div>
  )
}
function LiveControls({ s }) {
  const { call, task, ready } = s
  const keyboard = () => patchLive(task, { keyboard: !s.keyboard })
  return (
    <div className="sky-controls">
      <IconButton
        hint
        icon={s.muted ? MicOff : Mic}
        label={s.muted ? '打开麦克风' : '麦克风静音'}
        disabled={!ready || s.replaying}
        active={s.muted}
        onClick={() => call.mute()}
        size={16}
      />
      <IconButton
        hint
        icon={s.speaker ? Volume2 : VolumeX}
        label={s.speaker ? '关闭扬声器' : '打开扬声器'}
        disabled={!ready}
        active={!s.speaker}
        onClick={() => call.speakerToggle()}
        size={16}
      />
      <IconButton
        hint
        icon={Keyboard}
        label={s.keyboard ? '收起文字输入' : '文字输入'}
        active={s.keyboard}
        onClick={keyboard}
        size={16}
      />
      {call.timeline.allowReplay && (
        <IconButton
          size={16}
          hint
          icon={s.replaying ? Pause : Play}
          label={s.replaying ? '停止回听' : '回听最近片段'}
          disabled={!ready || !s.speaker}
          onClick={() => (s.replaying ? call.stopReview() : call.review(call.context.currentTime))}
        />
      )}
      {call.timeline.allowReplay && (
        <IconButton
          size={16}
          hint
          icon={History}
          active={s.browseReplay}
          label={s.browseReplay ? '收起回听范围' : '选择回听范围'}
          disabled={!ready || !s.speaker}
          onClick={() => patchLive(task, { browseReplay: !s.browseReplay })}
        />
      )}
      <span className="grow" />
      <button
        className="speech-stop"
        disabled={!ready || !s.playing}
        onClick={() => call.interrupt('stop')}
        title="只打断声音，后台分析继续"
      >
        <Square size={12} />
        打断讲解
      </button>
      <button className="call-end" onClick={() => modal('endSky')}>
        <PhoneOff size={15} />
        结束
      </button>
    </div>
  )
}
export function LiveDock({ task }) {
  const d = useData(),
    session = useAppStore((s) => s.session)
  const p = d.previews.find((x) => x.task === task),
    s = session?.task === task ? session : null
  const selection = useAppStore((v) => v.side)
  const result = focusFor(d, task, selection)
  const call = s?.call
  const change = () => modal('sky', { task })
  if (!s) return <JobStrip p={p} />
  return (
    <>
      <JobStrip p={p} s={s} />
      <div
        className={'live-dock ' + (!call ? 'live-text' : '') + (s.compact ? ' live-small' : '')}
        data-live={s.mode}
      >
        <div className="sky-heading">
          <b>
            <AudioLines size={17} />
            SkyLive
          </b>
          <Counter since={s.since} />
          <i />
          <button onClick={change} className="source-btn">
            {call?.sharing && <ShareThumb call={call} />}
            {sourceNames[s.mode]}
            <ChevronDown size={12} />
          </button>
          <span className="grow" />
          {call && !s.compact && (
            <small className="sky-state ellipsis">
              {s.replaying
                ? '正在回听'
                : s.playing
                  ? '正在回应'
                  : s.muted
                    ? '已静音'
                    : s.ready
                      ? '正在聆听'
                      : s.state}
            </small>
          )}
          {call && (
            <IconButton
              icon={s.compact ? Maximize2 : Minimize2}
              size={14}
              label={s.compact ? '展开音轨' : '收起音轨'}
              onClick={() => patchLive(task, { compact: !s.compact })}
            />
          )}
          {!call && (
            <button className="call-end" onClick={() => modal('endSky')}>
              <PhoneOff size={14} />
              结束
            </button>
          )}
        </div>
        {call && needsResult(s.mode) && result && !s.compact && (
          <small className="share-summary ellipsis">
            正在共享 ·{' '}
            {result.selected
              ? result.answer.plan.group + ' = ' + (result.selected.label ?? '空值')
              : result.answer.title}
          </small>
        )}
        {call && !s.compact && <Sound s={s} />}
        {s.echo && (
          <div className="echo-confirm">
            <span className="ellipsis">请核对复述 · {s.echo.text}</span>
            <button
              className="text-btn"
              onClick={() => {
                set({ editorRequest: { task, text: s.echo.text } })
                patchLive(task, { keyboard: true, echo: null })
              }}
            >
              修改
            </button>
            <button
              className="text-btn"
              onClick={() => {
                patchLive(task, { echo: null })
                void call.question(s.echo.text, s.echo.id)
              }}
            >
              生成预览
            </button>
          </div>
        )}
        {s.notice && (
          <div className="sky-notice">
            <span>{s.notice}</span>
            <IconButton
              icon={X}
              size={13}
              label="关闭提示"
              onClick={() => patchLive(task, { notice: '' })}
            />
          </div>
        )}
        {call && <LiveControls s={s} />}
      </div>
    </>
  )
}
