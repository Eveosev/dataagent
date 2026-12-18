import { Duplex } from '../../../web/duplex.js'
import { get, set, toast, project } from '../store'
import { liveAsk, patchLive } from './actions'
import { Sharing, hasVideo, focusFor, focusKey } from './frames'
import { Timeline } from './timeline'

const permissionError = (e) =>
  e?.name === 'NotAllowedError'
    ? '没有取得设备权限，已停止采集。可继续用文字预览。'
    : e?.name === 'NotFoundError'
      ? '找不到已选择的设备。'
      : e?.message || '无法开启音视频，请检查权限和设置。'

class TaskDuplex extends Duplex {
  constructor(task, mode, config, options) {
    const live = {
      path: project() + '/live/' + task,
      pending: false,
      start: () => this.sharing?.prepare()
    }
    const handlers = {
      state: (state, playing) =>
        this.update({ ready: !!this.ready, state, playing, muted: !!this.muted }),
      notice: (message) => this.update({ notice: message }),
      caption: (text) => {
        if (text) this.update({ caption: text })
      },
      echo: (text, id) => this.update({ echo: { text, id }, heard: text, from: '待确认的复述' }),
      reading: () => false,
      interrupt: () => this.update({ interrupted: true }),
      question: (text, id) => this.propose(text, id),
      error: (message) => {
        if (this.active()) {
          patchLive(task, {
            state: '文字预览',
            mode: 'text',
            call: null,
            ready: false,
            muted: false,
            playing: false,
            notice: message,
            echo: null,
            replaying: false
          })
          toast(message, true)
        }
      }
    }
    super(live, config, handlers, { video: hasVideo(mode), local_dictation: !!options.local })
    this.task = task
    this.mode = mode
    this.timeline = new Timeline(options.replay)
    this.speaker = true
    if (this.options.video)
      this.sharing = new Sharing(
        mode,
        () => focusFor(get().data, task, get().side),
        (message) => this.fail(message)
      )
  }
  active() {
    return get().session?.call === this
  }
  update(patch) {
    if (this.active() && !this.closed) patchLive(this.task, patch)
  }
  snapshot() {
    return focusKey(focusFor(get().data, this.task, get().side)) || this.task
  }
  async open() {
    try {
      // getDisplayMedia must be called during the click's transient user activation.
      await super.start()
    } catch (e) {
      this.fail(permissionError(e))
    }
  }
  async capture(message) {
    await super.capture(message)
    if (this.closed) return
    this.update({ since: Date.now(), notice: '' })
    // Expire samples even when the user hides the dock or mutes the microphone.
    this.pruneTimer = setInterval(() => {
      if (!this.closed) this.timeline.prune(this.context.currentTime)
    }, 400)
    if (this.sharing) this.videoTimer = setInterval(() => this.refreshChart(), 800)
  }
  refreshChart() {
    if (!this.ready || this.closed || !this.sharing || this.muted) return
    try {
      const data = this.sharing.jpeg()
      if (!data) {
        this.fail('共享内容已不可用，已停止音视频。')
        return
      }
      if (data === this.previous) return
      if (this.socket.bufferedAmount > 30000) return
      this.previous = data
      this.send({ type: 'image', data })
    } catch {
      this.fail('共享失败，已停止音视频。请检查来源或改用仅语音。')
    }
  }
  process(packet) {
    if (this.ready && !this.closed && !this.muted) this.timeline.input(packet)
    super.process(packet)
  }
  receive(m) {
    if (m.epoch === this.epoch && m.type === 'speech' && this.playback?.playing)
      this.timeline.cut(this.context.currentTime, '插话')
    if (
      m.type === 'question' &&
      m.epoch === this.epoch &&
      this.selection &&
      this.selection !== this.snapshot() &&
      /这组|这张图|这个结果/.test(m.text)
    ) {
      this.handlers.notice('说话时选区已变化，请重新选中后再问。')
      this.selection = null
      return
    }
    const last = this.playback?.until
    super.receive(m)
    if (
      m.type === 'audio' &&
      m.epoch === this.epoch &&
      this.playback?.playing &&
      last !== this.playback.until
    ) {
      const node = [...this.playback.sources].at(-1)
      if (node?.buffer)
        this.timeline.output(this.playback.until - node.buffer.duration, node.buffer)
    }
  }
  interrupt(reason = 'stop') {
    const wasPlaying = this.playback?.playing
    if (wasPlaying) {
      const label =
        reason === 'speech'
          ? '插话'
          : reason === 'input'
            ? '改问'
            : reason === 'mute'
              ? null
              : '打断'
      this.timeline.cut(this.context.currentTime, label)
      this.update({ interrupted: true })
    }
    super.interrupt(reason)
  }
  typed() {
    this.stopReview()
    if (this.playback?.playing || this.waiting) this.interrupt('input')
    this.update({ notice: '', caption: '', interrupted: false })
  }
  async propose(text, id) {
    if (!this.active()) return
    const repeat = this.config.protocol.startsWith('minicpm')
    this.update({
      heard: text,
      from: repeat ? '模型复述' : '语音',
      caption: '',
      notice: '',
      interrupted: false
    })
    try {
      return (await liveAsk(this.task, text, id))?.id
    } catch (e) {
      this.update({ notice: e.message })
      return null
    }
  }
  speakerToggle() {
    this.speaker = !this.speaker
    if (!this.speaker) {
      this.stopReview()
      if (this.playback?.playing) this.interrupt('stop')
    }
    this.handlers.narrate = !this.speaker
    this.update({ speaker: this.speaker })
  }
  review(at) {
    if (!this.timeline.allowReplay || !this.ready || !this.speaker || this.closed) return
    if (this.reviewing) this.stopReview()
    const end = Math.min(at + 2.2, this.context.currentTime)
    const clip = this.timeline.clip(this.context, Math.max(0, at - 2.2), end)
    const restore = !this.muted
    if (restore) this.mute()
    const node = this.context.createBufferSource()
    node.buffer = clip
    node.connect(this.context.destination)
    this.reviewing = { restore, node }
    node.onended = () => this.stopReview()
    this.update({ replaying: true })
    node.start()
  }
  stopReview() {
    if (!this.reviewing) return
    const { node, restore } = this.reviewing
    this.reviewing = null
    node.onended = null
    node.stop()
    node.disconnect()
    if (this.muted && restore && !this.closed) this.mute()
    this.update({ replaying: false })
  }
  close() {
    if (this.closed) return
    if (this.reviewing) this.reviewing.restore = false
    this.stopReview()
    clearInterval(this.videoTimer)
    clearInterval(this.pruneTimer)
    this.sharing?.close()
    this.previous = null
    this.timeline.clear()
    super.close()
  }
}

export function startSession(task, mode = 'text', options = {}) {
  const d = get().data
  const prior = get().session
  if (prior && prior.task !== task) return
  if (mode !== 'text' && !d.duplex.ready) throw Error('请先配置实时服务。')
  prior?.call?.close()
  const call = mode === 'text' ? null : new TaskDuplex(task, mode, d.duplex, options)
  set({
    session: {
      task,
      mode,
      call,
      speaker: true,
      state: call ? '正在连接' : '文字预览',
      since: Date.now(),
      compact: false,
      keyboard: !call,
      job: d.previews.find((t) => t.task === task)?.id
    },
    modal: null
  })
  if (call) void call.open()
}
