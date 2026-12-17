import { Voice } from './voice.js'
import { Playback } from './voice-playback.js'
import { captureChart } from './voice-chart.js'

// Only the same-origin session socket is visible to the browser. Its server-side
// counterpart negotiates the protocol and authenticates with the chosen provider.
export class Duplex {
  constructor(live, config, handlers, options = {}) {
    this.live = live
    this.config = config
    this.handlers = handlers
    this.options = options
    this.seq = this.epoch = this.speech = this.quiet = 0
    this.noise = 0.003
  }

  state() {
    if (this.closed) return
    const playing = this.playback?.playing
    const label = !this.ready
      ? '正在连接'
      : this.muted
        ? '麦克风已静音'
        : playing
          ? '正在回答'
          : this.options.video
            ? '聆听中 · 已共享图表'
            : '正在聆听'
    this.handlers.state(label, !!playing)
  }

  send(message) {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(message))
  }

  async start() {
    this.state()
    if (
      !window.isSecureContext ||
      !navigator.mediaDevices?.getUserMedia ||
      !window.AudioContext ||
      !window.AudioWorkletNode
    )
      return this.fail('请使用本机地址或 HTTPS，并使用支持麦克风和 Web Audio 的浏览器。')
    const context = (this.context = new AudioContext({ latencyHint: 'interactive' }))
    this.playback = new Playback(
      context,
      (response, played_ms, phase) => this.send({ type: 'ack', response, played_ms, phase }),
      () => this.state(),
    )
    await Promise.all([
      this.live.start(),
      context.resume(),
      context.audioWorklet.addModule('/web/voice-capture.js'),
    ])
    if (this.closed) return
    if (context.state !== 'running') return this.fail('浏览器已暂停声音，请重新点击麦克风。')
    const url = new URL('/api/' + this.live.path + '/voice', location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    const socket = (this.socket = new WebSocket(url))
    socket.onopen = () => this.send({ type: 'start', revision: this.config.revision, ...this.options })
    socket.onmessage = ({ data }) => {
      if (this.closed) return
      try {
        const message = JSON.parse(data)
        this.receive(message)
      } catch {
        this.fail('收到了不兼容的语音片段，请检查实时服务。')
      }
    }
    socket.onclose = () => this.fail('语音连接已关闭，可重新连接或改用文字。', true)
    socket.onerror = () => this.fail('实时连接已断开，请检查网络。', true)
    const timeout = ['agentcpm-o5', 'o5-realtime'].includes(this.config.protocol) ? 162000 : 32000
    this.timeout = setTimeout(() => this.fail('连接超时，请检查服务地址与协议。'), timeout)
  }

  async capture({ input_rate, output_rate }) {
    clearTimeout(this.timeout)
    this.rate = output_rate
    const mic = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
      video: false,
    })
    if (this.closed) {
      mic.getTracks().forEach((t) => t.stop())
      return
    }
    this.stream = mic
    for (const track of mic.getAudioTracks())
      track.onended = () => this.fail('麦克风已断开，请检查设备和权限。')
    const node = (this.captureNode = new AudioWorkletNode(this.context, 'da-capture', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
      processorOptions: { rate: input_rate },
    }))
    node.port.onmessage = ({ data }) => this.process(data)
    this.source = this.context.createMediaStreamSource(mic)
    this.source.connect(node)
    // The processor writes only to its MessagePort. Keep its silent output in the render graph.
    node.connect(this.context.destination)
    this.ready = true
    if (this.options.sidecar) {
      this.dictation = new Voice({
        partial: () => {},
        change: () => {},
        interrupt: () => {},
        submit: (text) => {
          if (this.closed || this.muted || document.hidden) return
          if (text.length > 500) return this.handlers.notice('听写超过 500 字，请分段说。')
          this.send({ type: 'dictation', text, epoch: this.epoch })
        },
        error: (msg) => this.fail(msg),
      })
      this.dictation.start()
    }
    this.refreshChart()
    this.state()
  }

  async refreshChart() {
    if (!this.options.video || !this.ready || this.closed || this.muted) return
    const revision = (this.lastChart = Symbol())
    try {
      const data = await captureChart()
      if (revision === this.lastChart && !this.closed && !this.muted) this.send({ type: 'image', data })
    } catch {
      this.fail('无法共享当前图表。请切回柱状图或折线图，或关闭图表共享。')
    }
  }

  snapshot() {
    return [this.live.state.base.view_revision, this.live.focus?.ref].join('/')
  }

  process({ bytes, rms, time }) {
    if (this.closed || this.muted || !this.ready || this.socket.readyState !== WebSocket.OPEN) return
    if (this.socket.bufferedAmount > 64 * 1024 || this.context.currentTime - time > 1)
      return this.fail('音频发送延迟过高，已停麦。请检查网络后重试。')
    const header = new DataView(bytes)
    header.setUint32(0, ++this.seq, true)
    header.setUint32(4, Math.round(time * 1000), true)
    const voiced = rms > Math.max(0.017, this.noise * 3.5)
    if (voiced) {
      this.quiet = 0
      if (++this.speech === 3) {
        this.selection = this.snapshot()
        if (this.playback.playing || this.handlers.reading() || this.live.pending || this.waiting)
          this.interrupt('speech')
      }
    } else {
      if (++this.quiet > 12) this.speech = 0
      this.noise = 0.96 * this.noise + 0.04 * rms
    }
    this.socket.send(bytes)
  }

  receive(message) {
    if (message.type === 'error') return this.fail(message.message, true)
    if (message.epoch !== this.epoch) return
    switch (message.type) {
      case 'ready':
        if (!this.ready)
          this.capture(message).catch(() => this.fail('无法打开麦克风，请检查设备和浏览器权限。'))
        break
      case 'notice':
        this.handlers.notice(message.message)
        break
      case 'caption':
        if (this.ready && !this.muted) this.handlers.caption(message.text)
        break
      case 'echo':
        if (this.ready && !this.muted && !document.hidden) this.handlers.echo(message.text, message.id)
        break
      case 'speech':
        this.selection = this.snapshot()
        this.waiting = false
        if (this.playback.playing || this.live.pending) {
          const response = this.playback.id
          const played_ms = this.playback.stop()
          if (message.cut && response === message.cut) this.send({ type: 'cut', response, played_ms })
          this.handlers.interrupt()
          this.state()
        }
        break
      case 'audio':
        // When requested, let the browser read the checked result instead of
        // playing a native model's echo on top of the narration.
        if (this.ready && !this.muted && !this.handlers.narrate) {
          this.waiting = false
          this.playback.append(message, this.rate)
        }
        break
      case 'question':
        this.question(message.text, message.id)
        break
    }
  }

  async question(text, id) {
    if (this.closed || this.muted || !this.ready || document.hidden) return
    if (this.selection && this.selection !== this.snapshot() && /这个|这里|这一|选中/.test(text))
      return this.handlers.notice('说话时选区已变化，请确认选区后再问。')
    this.selection = null
    const epoch = this.epoch
    const op = await this.handlers.question(text, id)
    if (op && id && !this.closed && !this.muted && epoch === this.epoch) {
      this.waiting = this.config.protocol === 'openai'
      this.send({ type: 'resolved', id, op_id: op })
    }
  }

  interrupt(reason = 'stop') {
    if (this.closed) return
    this.handlers.caption('')
    const response = this.playback?.id
    const played_ms = this.playback?.stop() || 0
    this.waiting = false
    if (this.ready) this.send({ type: 'interrupt', response, reason, played_ms, epoch: ++this.epoch })
    if (reason === 'speech') this.handlers.interrupt()
    this.state()
  }

  mute() {
    if (!this.ready || this.closed) return
    this.muted = !this.muted
    for (const track of this.stream.getAudioTracks()) track.enabled = !this.muted
    this.captureNode.port.postMessage({ muted: this.muted })
    this.speech = this.quiet = 0
    if (this.muted) {
      this.dictation?.close()
      this.interrupt('mute')
    }
    this.send({ type: 'mute', muted: this.muted })
    if (!this.muted) {
      this.dictation?.start()
      this.refreshChart()
    }
    this.state()
  }

  fail(message, reconnect = false) {
    if (this.closed) return
    this.close()
    this.handlers.error(message, reconnect && this.ready && !document.hidden)
  }

  close() {
    if (this.closed) return
    this.closed = true
    clearTimeout(this.timeout)
    this.dictation?.close()
    this.playback?.stop(true)
    for (const track of this.stream?.getTracks() || []) track.stop()
    if (this.captureNode) {
      this.captureNode.port.onmessage = null
      this.captureNode.port.close()
      this.captureNode.disconnect()
    }
    this.source?.disconnect()
    this.context?.close().catch(() => {})
    this.send({ type: 'close' })
    this.socket?.close()
  }
}
