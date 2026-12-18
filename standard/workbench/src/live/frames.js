// A project frame is re-drawn from a single task's result. Never capture the whole browser.
export const sourceNames = {
  text: '文字预览',
  audio: '仅语音',
  current: '当前内容',
  camera: '摄像头',
  window: '窗口',
  mix: '当前内容与摄像头'
}
export const hasVideo = (mode) => ['current', 'camera', 'window', 'mix'].includes(mode)
export const needsResult = (mode) => ['current', 'mix'].includes(mode)
export const focusKey = (t) =>
  t ? JSON.stringify([t.id, t.selected?.label, t.selected !== undefined]) : ''
export function focusFor(d, task, side) {
  const shareable = (t) =>
    t.task === task &&
    ['analysis', 'profile', 'quotes'].includes(t.answer?.kind) &&
    !t.answer.stale &&
    t.answer.used.every((id) => d.byId[id] && !d.byId[id].blocked)
  if (side?.mode === 'proof') {
    const turn = (side.preview ? d.previews : d.turns).find(
      (t) => t.id === side.turn && t.task === task
    )
    if (turn) {
      if (!shareable(turn)) return
      const selected =
        side.group === undefined
          ? undefined
          : turn.answer.values?.find((v) => v.label === side.group)
      if (selected) return { ...turn, selected }
      return turn
    }
  }
  return d.previews.find((t) => t.status === 'ready' && shareable(t)) || d.turns.findLast(shareable)
}
const width = 768,
  height = 432
import { nfmt as num } from '../numbers.js'

export function resultFrame(canvas, turn) {
  if (!canvas || !turn) return
  const a = turn.answer
  canvas.width = width
  canvas.height = height
  const c = canvas.getContext('2d')
  c.fillStyle = '#181d24'
  c.fillRect(0, 0, width, height)
  const text = (str, x, y, size, color = '#e4edf7', max = 680) => {
    c.fillStyle = color
    c.font = `${size}px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif`
    let label = String(str)
    if (label.length > 130) label = label.slice(0, 130) + '…'
    if (c.measureText(label).width > max) {
      while (label && c.measureText(label + '…').width > max) label = label.slice(0, -1)
      label += '…'
    }
    c.fillText(label, x, y)
  }
  text(a.title, 32, 47, 25)
  if (a.kind === 'analysis') {
    if (turn.selected) {
      text(
        '选中分组 · ' + a.plan.group + ' = ' + (turn.selected.label ?? '空值'),
        32,
        100,
        23,
        '#94c6f3'
      )
      text(num(turn.selected.v), 32, 255, 70, '#94c6f3')
      text('匹配 ' + num(turn.selected.n) + ' 行', 32, 320, 21, '#aec4d9')
      return
    }
    text(
      `整体 ${num(a.total.v)}  ·  ${num(a.matched)} / ${num(a.overall)} 行`,
      32,
      85,
      20,
      '#aec4d9'
    )
    if (!a.plan.group) {
      text(num(a.total.v), 40, 252, 70, '#94c6f3')
      return
    }
    const rows = a.temporal ? a.values.slice(-7) : a.values.slice(0, 7)
    const hi = Math.max(0, ...rows.map((v) => v.v)),
      lo = Math.min(0, ...rows.map((v) => v.v))
    const scale = 370 / (hi - lo || 1),
      zero = 187 - scale * lo
    rows.forEach((r, i) => {
      const y = 126 + 39 * i
      text(r.label ?? '空值', 32, y + 6, 18, '#c9d6e6', 143)
      c.fillStyle = '#26313e'
      c.fillRect(187, y - 9, 370, 18)
      c.fillStyle = r.v < 0 ? '#e0b477' : '#86b8ec'
      c.fillRect(zero, y - 9, r.v * scale, 18)
      text(num(r.v), 574, y + 6, 18, '#e4edf7', 154)
    })
    text(
      `按${a.plan.group} · 共 ${a.values.length} 组` +
        (rows.length < a.values.length ? (a.temporal ? ' · 最近 7 组' : ' · 前 7 组') : ''),
      32,
      412,
      16,
      '#9caec1'
    )
  } else {
    text(a.summary || '', 32, 85, 19, '#acc0d8')
    const lines =
      a.hits?.map((h) => h.locator + '   ' + h.line) ?? a.table?.r?.map((r) => r.join('   ')) ?? []
    lines.slice(0, 7).forEach((line, i) => text(line, 32, 130 + 39 * i, 19))
  }
}

export class Sharing {
  constructor(mode, resolve, onEnded) {
    this.mode = mode
    this.resolve = resolve
    this.onEnded = onEnded
    this.canvas = document.createElement('canvas')
    this.canvas.width = width
    this.canvas.height = height
  }
  async prepare() {
    const mode = this.mode
    if (needsResult(mode) && !this.resolve()) throw Error('当前任务还没有可共享的结果。')
    if (['window', 'camera', 'mix'].includes(mode)) {
      const devices = navigator.mediaDevices
      const stream =
        mode === 'window'
          ? await devices.getDisplayMedia({
              video: { displaySurface: 'window' },
              audio: false,
              monitorTypeSurfaces: 'exclude',
              selfBrowserSurface: 'exclude'
            })
          : await devices.getUserMedia({
              audio: false,
              video: { width: { ideal: 960 }, height: { ideal: 540 }, facingMode: 'user' }
            })
      const track = stream.getVideoTracks()[0]
      if (this.closed) {
        stream.getTracks().forEach((t) => t.stop())
        return
      }
      this.stream = stream
      if (mode === 'window' && track.getSettings().displaySurface === 'monitor') {
        this.close()
        throw Error('为缩小共享范围，请选择一个窗口。')
      }
      track.onended = () => this.onEnded('共享已停止，语音和视频通道已关闭。')
      this.video = document.createElement('video')
      this.video.muted = true
      this.video.playsInline = true
      this.video.srcObject = stream
      await this.video.play()
    }
    this.draw()
  }
  draw() {
    if (this.closed) return false
    const c = this.canvas.getContext('2d')
    if (needsResult(this.mode)) {
      const focus = this.resolve()
      if (!focus) return false
      if (this.video || this.focus !== focusKey(focus)) resultFrame(this.canvas, focus)
      this.focus = focusKey(focus)
    }
    if (this.video) {
      if (this.video.readyState < 2 || !this.video.videoWidth) return false
      const pip = this.mode === 'mix',
        w = pip ? 134 : width,
        h = pip ? 78 : height
      const x = pip ? width - w - 12 : 0,
        y = pip ? height - h - 10 : 0
      const scale = Math.min(w / this.video.videoWidth, h / this.video.videoHeight)
      const dw = this.video.videoWidth * scale,
        dh = this.video.videoHeight * scale
      c.fillStyle = '#0c1117'
      c.fillRect(x, y, w, h)
      c.drawImage(this.video, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)
    }
    return true
  }
  jpeg() {
    if (!this.draw()) return null
    for (const quality of [0.8, 0.62, 0.44, 0.24]) {
      const bytes = this.canvas.toDataURL('image/jpeg', quality).split(',')[1]
      if (bytes?.length > 0 && bytes.length < 164000) return bytes
    }
    throw Error('画面过大，请切换为仅语音。')
  }
  close() {
    this.closed = true
    if (this.video) {
      this.video.pause()
      this.video.srcObject = null
    }
    this.stream?.getTracks().forEach((t) => {
      t.onended = null
      t.stop()
    })
    this.canvas.width = 0
  }
}
