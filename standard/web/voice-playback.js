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
    const now = this.context.currentTime - (this.context.outputLatency || 0)
    return (
      Math.max(
        0,
        Math.floor(
          1000 *
            (this.finished +
              (this.queue || []).reduce(
                (sum, { at, duration }) => sum + Math.min(duration, Math.max(0, now - at)),
                0,
              )),
        ),
      ) || 0
    )
  }
  append({ response, seq, format, data }, rate) {
    if (this.id !== response) {
      this.stop()
      this.id = response
      this.seq = -1
      this.queue = []
      this.finished = 0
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
    const entry = { at, duration: buffer.duration }
    this.queue.push(entry)
    this.sources.add(source)
    source.onended = () => {
      if (!this.sources.delete(source)) return
      source.disconnect()
      this.finished += entry.duration
      this.queue = this.queue.filter((item) => item !== entry)
      this.ack(response, this.played)
      if (!this.playing) this.change()
    }
    source.start(at)
    this.change()
  }
  stop() {
    const ms = this.played
    for (const node of this.sources) {
      node.onended = null
      node.stop()
      node.disconnect()
    }
    this.sources.clear()
    this.queue = []
    this.finished = this.until = 0
    this.id = null
    return ms
  }
}
