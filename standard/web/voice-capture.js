// Worklet input is the device's AudioContext rate, including 44.1 kHz. Integrate
// fractional sample intervals across render quanta, preserving audio-clock timing.
class Capture extends AudioWorkletProcessor {
  constructor({ processorOptions: { rate } }) {
    super()
    this.step = sampleRate / rate
    this.size = rate / 50
    this.reset()
    this.port.onmessage = ({ data }) => {
      this.muted = data.muted
      this.reset()
    }
  }

  reset() {
    this.left = this.step
    this.sum = 0
    this.start()
  }

  start() {
    this.block = new DataView(new ArrayBuffer(this.size * 2 + 8))
    this.index = 0
    this.power = 0
  }

  process([channels]) {
    const signal = channels[0]
    if (!signal || this.muted) return true
    for (let i = 0; i < signal.length; i++) {
      const x = Math.max(-1, Math.min(1, signal[i]))
      let duration = 1
      while (duration > 1e-8) {
        const take = Math.min(duration, this.left)
        this.sum += x * take
        duration -= take
        this.left -= take
        if (this.left > 1e-8) break
        const sample = this.sum / this.step
        this.sum = 0
        this.left = this.step
        this.block.setInt16(8 + this.index * 2, Math.round(sample * (sample < 0 ? 32768 : 32767)), true)
        this.power += sample * sample
        if (++this.index === this.size) {
          const bytes = this.block.buffer
          this.port.postMessage({ bytes, rms: Math.sqrt(this.power / this.size), time: currentTime }, [bytes])
          this.start()
        }
      }
    }
    return true
  }
}
registerProcessor('da-capture', Capture)
