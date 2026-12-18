import { useState, useRef, useLayoutEffect } from 'react'
import {
  AudioLines,
  ChartNoAxesCombined,
  Monitor,
  Camera,
  Layers,
  Mic,
  ShieldCheck,
  Keyboard,
  ChevronRight
} from 'lucide-react'
import { useAppStore, useData, modal, tabName, guard } from '../store'
import { Modal } from '../ui'
import { focusFor, resultFrame, sourceNames, needsResult, hasVideo } from './frames'
import { endSession } from './actions'
import { startSession } from './call'

const sources = [
  ['audio', Mic],
  ['current', ChartNoAxesCombined],
  ['window', Monitor],
  ['camera', Camera],
  ['mix', Layers]
]
const describes = {
  audio: '只向实时服务发送麦克风声音。',
  current: '选中图表分组时只共享该组摘要。其他时候跟随本任务的结果，其他标签与原始明细不会入画。',
  window: '在系统选择器里指定一个窗口。该窗口内的全部可见内容都会被共享，请先关闭敏感信息。',
  camera: '会请求摄像头权限。共享范围仅限摄像头取景框。',
  mix: '共享本任务的选中分组或结果摘要，并在右下角显示摄像头画面。'
}
export function SkyDialog({ task, type }) {
  const d = useData(),
    s = useAppStore((v) => v.session)
  const liveTask = task || s?.task
  const selection = useAppStore((v) => v.side)
  const current = focusFor(d, liveTask, selection),
    config = d.duplex
  const pending =
    d.previews.some((p) => p.task === liveTask && p.status === 'running') || s?.submitting
  const [mode, choose] = useState(s?.call ? s.mode : 'audio'),
    [replay, allow] = useState(false),
    [local, dictate] = useState(false)
  const canvas = useRef()
  useLayoutEffect(() => {
    if (current && canvas.current) resultFrame(canvas.current, current)
  }, [mode, current])
  const canVideo = ['minicpm', 'minicpm-legacy'].includes(config.protocol)
  const reason = !config.ready
    ? '请先连接实时服务。'
    : hasVideo(mode) && !canVideo
      ? '当前协议仅支持声音。视频可选择 MiniCPM 实时协议。'
      : needsResult(mode) && !current
        ? '请先在本任务中完成一次分析，或选择仅语音。'
        : ''
  const start = (kind) => guard(() => startSession(liveTask, kind, { replay, local }))
  if (type === 'endSky')
    return (
      <Modal
        title="结束 SkyLive"
        subtitle={
          pending
            ? '会话结束后，可以回到这条任务查看后台结果。'
            : '已完成的预览留在这条任务里。选择「采用」后才会进入对话记录。'
        }
      >
        {s?.call && <p className="end-notice">结束时立即停止采集和播放，并清空本次回听缓存。</p>}
        <div className="dialog-foot">
          <button className="secondary" onClick={() => modal(null)}>
            继续对话
          </button>
          {pending && (
            <button className="secondary danger" onClick={() => endSession(true)}>
              停止后台分析
            </button>
          )}
          <button className="primary" onClick={() => endSession(false)}>
            {pending ? '让后台做完' : '结束会话'}
          </button>
        </div>
      </Modal>
    )
  const Icon = sources.find((v) => v[0] === mode)[1]
  return (
    <Modal
      title={s?.call ? '切换共享内容' : 'SkyLive 视频对话'}
      width={588}
      subtitle={tabName(liveTask) + ' · ' + d.name}
    >
      <div className="sky-setup scroll">
        <div className="setup-label">
          共享范围
          <span className="grow" />
          <span>{config.ready ? config.host + ' · ' + config.protocol : '尚未连接实时模型'}</span>
        </div>
        <div className="source-choices">
          {sources.map(([kind, Symbol]) => (
            <button key={kind} aria-pressed={kind === mode} onClick={() => choose(kind)}>
              <Symbol size={19} />
              {kind === 'mix' ? '组合画面' : sourceNames[kind]}
            </button>
          ))}
        </div>
        <div className="source-preview">
          {needsResult(mode) && current ? (
            <canvas ref={canvas} aria-label="待共享的内容" />
          ) : (
            <div>
              <Icon size={31} />
            </div>
          )}
          <section>
            <b>{sourceNames[mode]}</b>
            <p>{describes[mode]}</p>
          </section>
        </div>
        <label className="checkline">
          <input type="checkbox" checked={replay} onChange={(e) => allow(e.target.checked)} />
          允许在本次通话中回听最近 45 秒
        </label>
        {config.local_dictation && (
          <label className="checkline">
            <input type="checkbox" checked={local} onChange={(e) => dictate(e.target.checked)} />
            启用本机中文听写
          </label>
        )}
        <p className="privacy-note">
          <ShieldCheck size={15} />
          <span>
            开始后将声音{hasVideo(mode) ? '和所选画面' : ''}
            发送到配置的服务。本机不保存音视频文件。计算只生成预览，由你决定是否采用。
          </span>
        </p>
        {reason && (
          <div className="setup-note">
            <span>{reason}</span>
            <button onClick={() => modal('settings', { tab: 'duplex' })}>
              配置实时服务
              <ChevronRight size={13} />
            </button>
          </div>
        )}
      </div>
      <div className="dialog-foot">
        <button
          className={'secondary ' + (!config.ready ? 'prompt-choice' : '')}
          onClick={() => start('text')}
        >
          <Keyboard size={15} />
          开启文字预览
        </button>
        <button className="primary" disabled={!!reason} onClick={() => start(mode)}>
          <AudioLines size={16} />
          {s?.call ? '确认切换' : '开始对话'}
        </button>
      </div>
    </Modal>
  )
}
