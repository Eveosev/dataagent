// Both tracks use AudioContext time. Only samples the user opted into retaining can be replayed.
export class Timeline {
  constructor(allowReplay) {
    this.allowReplay = allowReplay
    this.rows = [[], []]
    this.marks = []
    this.elapsed = 0
  }
  prune(now) {
    this.elapsed = now
    const limit = this.allowReplay ? 45 : 18
    for (const row of this.rows)
      while (row.length && row[0].at + row[0].duration < now - limit) row.shift()
    this.marks = this.marks.filter((m) => m.at >= now - limit).slice(-20)
  }
  input({ time, rms, bytes }) {
    const data = this.allowReplay
      ? Float32Array.from(new Int16Array(bytes, 8), (x) => x / 32768)
      : null
    this.rows[0].push({
      at: Math.max(0, time - 0.02),
      rate: (bytes.byteLength - 8) * 25,
      duration: 0.02,
      data,
      rms
    })
    this.prune(time)
  }
  output(at, buffer) {
    const signal = buffer.getChannelData(0),
      rate = buffer.sampleRate
    const step = Math.round(0.02 * rate)
    for (let i = 0; i < signal.length; i += step) {
      const part = signal.subarray(i, i + step)
      let power = 0
      for (const sample of part) power += sample * sample
      this.rows[1].push({
        at: at + i / rate,
        rate,
        duration: part.length / rate,
        rms: Math.sqrt(power / part.length),
        data: this.allowReplay ? part.slice() : null
      })
    }
  }
  cut(at, which) {
    const playing = this.rows[1]
    while (playing.length && playing.at(-1).at >= at) playing.pop()
    const last = playing.at(-1)
    if (last && last.at + last.duration > at) {
      last.duration = Math.max(0, at - last.at)
      if (last.data) last.data = last.data.slice(0, Math.floor(last.duration * last.rate))
    }
    if (which && (!this.marks.length || at - this.marks.at(-1).at > 0.3))
      this.marks.push({ at, which })
  }
  envelope(index, start, end, bins) {
    const values = new Float32Array(bins)
    for (const item of this.rows[index]) {
      if (item.at < start || item.at >= end) continue
      const i = Math.min(bins - 1, Math.floor(((item.at - start) / (end - start)) * bins))
      values[i] = Math.max(values[i], item.rms)
    }
    return values
  }
  clip(context, start, end) {
    const rate = 24000
    const duration = Math.max(0.05, Math.min(7, end - start))
    const clip = context.createBuffer(1, Math.ceil(duration * rate), rate)
    const dest = clip.getChannelData(0)
    for (const row of this.rows)
      for (const packet of row) {
        if (packet.at > end || packet.at + packet.duration < start || !packet.data) continue
        const offset = Math.round((packet.at - start) * rate),
          size = Math.round(packet.duration * rate)
        for (let i = 0; i < size; i++) {
          if (i + offset < 0 || i + offset >= dest.length) continue
          dest[i + offset] += 0.55 * (packet.data[Math.floor((i * packet.rate) / rate)] || 0)
        }
      }
    return clip
  }
  clear() {
    this.rows = [[], []]
    this.marks = []
  }
}
