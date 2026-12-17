// Acknowledgements use the Web Audio playback clock, never bytes received.
export class Playback {
  constructor(context, ack, change) {
    this.context = context
    this.ack = ack
    this.change = change
    this.sources = new Set()
    this.until = 0
    this.seq = -1
  }
  get playing() {
    return this.sources.size > 0
  }
  get played() {
    if (!this.rate) return 0
    const now = this.context.currentTime - (this.context.outputLatency || 0)
    // Sum completed samples as integers. Adding fractional seconds per chunk
    // can lose the final millisecond and leave a fully played answer unfinished.
    const played = this.queue.reduce(
      (sum, { at, samples }) => sum + Math.min(samples, Math.max(0, (now - at) * this.rate)),
      this.finishedSamples,
    )
    return Math.floor((played * 1000) / this.rate)
  }
  append({ response, seq, format, data }, rate) {
    if (this.id !== response) {
      this.stop(true)
      this.id = response
      this.seq = -1
      this.queue = []
      this.rate = rate
      this.finishedSamples = 0
    }
    if (seq <= this.seq) return
    this.seq = seq
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0))
    const width = format === 'f32' ? 4 : 2
    const samples = bytes.byteLength / width
    const view = new DataView(bytes.buffer)
    const buffer = this.context.createBuffer(1, samples, rate)
    const channel = buffer.getChannelData(0)
    for (let i = 0; i < samples; i++) {
      const sample = width === 4 ? view.getFloat32(i * 4, true) : view.getInt16(i * 2, true) / 32768
      channel[i] = Number.isFinite(sample) ? Math.min(1, Math.max(-1, sample)) : 0
    }
    const at = Math.max(this.context.currentTime + 0.012, this.until)
    if (at - this.context.currentTime > 12) throw new Error('语音播放积压，请重新连接。')
    const source = this.context.createBufferSource()
    source.buffer = buffer
    source.connect(this.context.destination)
    this.until = at + buffer.duration
    const entry = { at, samples }
    this.queue.push(entry)
    this.sources.add(source)
    source.onended = () => {
      if (!this.sources.delete(source)) return
      source.disconnect()
      this.finishedSamples += entry.samples
      this.queue = this.queue.filter((item) => item !== entry)
      this.ack(response, this.played)
      if (!this.playing) this.change()
    }
    source.start(at)
    if (this.queue.length === 1 && !this.finishedSamples) {
      // Scheduling a buffer does not prove it has played. Observe the output clock
      // while the first node is live, with onended as the fallback for short clips.
      const started = () => {
        if (!this.sources.has(source)) return
        if (this.context.state === 'running' && this.played > 0)
          this.ack(response, this.played, 'started')
        else this.startCheck = requestAnimationFrame(started)
      }
      this.startCheck = requestAnimationFrame(started)
    }
    this.change()
  }
  stop(report = false) {
    if (this.startCheck) cancelAnimationFrame(this.startCheck)
    this.startCheck = null
    const ms = this.played
    for (const node of this.sources) {
      node.onended = null
      node.stop()
      node.disconnect()
    }
    if (report && this.playing) this.ack(this.id, ms, 'stopped')
    this.sources.clear()
    this.queue = []
    this.finishedSamples = this.until = this.rate = 0
    this.id = null
    return ms
  }
}
