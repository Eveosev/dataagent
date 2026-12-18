import {
  get,
  set,
  project,
  pathApi,
  refresh,
  side,
  toast,
  openTab,
  mutate,
  plain,
  guard,
  focusedRequest
} from '../store'

// Serialise creation (not computation) so that an earlier network reply cannot steal a newer preview.
const orders = new Map(),
  queues = new Map()
const bump = (task) => {
  const n = (orders.get(task) || 0) + 1
  orders.set(task, n)
  return n
}
export const eligible = (p) =>
  p?.status === 'ready' &&
  ['analysis', 'quotes', 'profile', 'empty'].includes(p.answer?.kind) &&
  (!p.answer.stale || p.answer.snapshot)

export function patchLive(task, update) {
  if (get().session?.task === task) set((s) => ({ session: { ...s.session, ...update } }))
}
export async function liveAsk(task, question, voice = null, extras = {}) {
  const d = get().data,
    pid = d.id,
    sequence = bump(task)
  const session = get().session?.task === task ? get().session : null
  if (!voice) {
    session?.call?.typed()
    patchLive(task, { heard: plain(question), from: '文字', echo: null })
  }
  const focus = focusedRequest(task)
  const versions = Object.fromEntries(d.assets.map((a) => [a.id, a.version]))
  const queue = (queues.get(task) || Promise.resolve())
    .catch(() => {})
    .then(() => {
      if (project() !== pid || orders.get(task) !== sequence) return
      return pathApi('preview', { task, question, versions, voice, focus, ...extras })
    })
  queues.set(task, queue)
  patchLive(task, { submitting: true })
  try {
    const result = await queue
    if (!result || project() !== pid || orders.get(task) !== sequence) return
    patchLive(task, { job: result.id, adopted: null, echo: null })
    await refresh(pid)
    if (orders.get(task) !== sequence || project() !== pid) return
    if (get().session?.task === task && get().win >= 1080) side('preview', { job: result.id })
    if (voice) {
      // The gateway only acknowledges an operation with a checked, ready answer.
      for (let i = 0; i < 65; i++) {
        const p = get().data.previews.find((x) => x.id === result.id)
        if (!p || p.status !== 'running' || orders.get(task) !== sequence) break
        await new Promise((resolve) => setTimeout(resolve, 130))
        if (i % 4 === 3 && project() === pid) await refresh(pid)
      }
      if (!get().data.previews.some((p) => p.id === result.id && p.status === 'ready')) return
    }
    get().session?.call?.refreshChart()
    return result
  } finally {
    if (queues.get(task) === queue) {
      queues.delete(task)
      patchLive(task, { submitting: false })
    }
  }
}
export async function cancelJob(job) {
  const task = get().data.previews.find((p) => p.id === job)?.task
  if (task) {
    bump(task)
    patchLive(task, { job: null, submitting: false })
  }
  await mutate('cancel/' + job)
  if (get().side.job === job) set({ side: { mode: 'assets' }, drawer: '' })
}
export async function adoptJob(p) {
  if (!eligible(p)) return
  const turn = await mutate('adopt/' + p.id)
  patchLive(p.task, { adopted: turn.id, job: null })
  openTab(p.task)
  set({ side: { mode: 'assets' }, drawer: '' })
  toast('已采用，问题和依据已保留在原任务。')
  return turn
}
export function endSession(cancel = false) {
  const s = get().session
  if (!s) return
  s.call?.close()
  set({ session: null, modal: null })
  if (cancel) {
    bump(s.task)
    const job = get().data.previews.find((x) => x.task === s.task)?.id
    const queue = queues.get(s.task)
    guard(async () => {
      let queued
      if (queue) queued = (await queue.catch(() => {}))?.id
      if (queued || job) await cancelJob(queued || job)
    })
  }
}
