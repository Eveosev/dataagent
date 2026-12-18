import { create } from 'zustand'
import { readBase64, request } from './api'
import { get, modal, refresh, side, toast } from './store'

// Unfinished imports are local to this running client. Files and consent challenges
// do not belong in task drafts, the persisted workspace layout, or @ suggestions.
export const useIngestion = create(() => ({ jobs: [], selected: null }))
const find = (id) => useIngestion.getState().jobs.find((x) => x.id === id)
function patch(id, delta) {
  useIngestion.setState((s) => ({
    jobs: s.jobs.map((x) => (x.id === id ? { ...x, ...delta } : x))
  }))
  return find(id)
}
export function inspectImport(id) {
  const job = find(id)
  if (!job || job.pid !== get().data?.id) return
  useIngestion.setState({ selected: id })
  side('assets')
}
export function discardTickets(pid, tickets) {
  if (tickets.length) request(pid + '/discard', tickets).catch(() => {})
}
function release(job) {
  const tickets = [job.ticket, ...(job.items || []).map((x) => x.token || x.ticket)].filter(Boolean)
  discardTickets(job.pid, tickets)
}
function remove(job) {
  release(job)
  useIngestion.setState((s) => ({
    jobs: s.jobs.filter((x) => x.id !== job.id),
    selected: s.selected === job.id ? null : s.selected
  }))
}
export function dismissImport(id) {
  const job = find(id)
  if (job && job.status !== 'reading') remove(job)
}
export function readerStatus(model, reader) {
  return reader && model?.ready ? 'permission' : 'failed'
}
export async function prepareFile(pid, origin, file, { reader, password, localHint } = {}) {
  if (!file.size) throw Error('文件为空，请检查源文件。')
  if (file.size > 16 * 1024 * 1024) throw Error('文件超过 16 MB，请拆分后重试。')
  const result = await request(pid + '/prepare', {
    name: file.name,
    data: await readBase64(file),
    reader,
    password,
    localHint: localHint?.slice(0, 480) || undefined,
    relative: origin === 'fde' ? file.webkitRelativePath || '' : '',
    origin
  })
  if (result.unreadable) throw Error(result.unreadable)
  return result
}

export function readSource(pid, item, purpose) {
  if (item.ticket)
    return request(pid + '/grant-local', { ticket: item.ticket, fields: item.allowed, purpose })
  return request(pid + '/read', {
    source_id: item.card.source_id,
    revision: item.card.revision,
    fields: item.allowed
  })
}
async function persist(job, items, modes = {}) {
  const changes = items.filter((x) => x.match && !x.match.same)
  if (changes.some((x) => !modes[x.token])) {
    return patch(job.id, { status: 'conflict', items })
  }
  const result = await request(
    job.pid + '/import',
    items.map((x) => ({ token: x.token, mode: modes[x.token] || 'add', expected: x.match }))
  )
  if (job.pid === get().data?.id) {
    try {
      await refresh(job.pid)
    } catch {
      if (job.pid === get().data?.id) toast('资料已加入，列表刷新失败。请重新打开项目。', true)
    }
    if (job.pid === get().data?.id && result.every((x) => x.status === 'duplicate'))
      toast(job.name + ' 已在项目中')
  }
  const current = find(job.id)
  if (current.skipped?.length) {
    release(current)
    patch(job.id, {
      status: 'review',
      error: '已跳过工作表 · ' + current.skipped.join('、'),
      items: [],
      file: null,
      ticket: null,
      reader: null
    })
  } else remove(current)
  return { status: 'ready', ids: result.map((x) => x.id) }
}

async function perform(job, { reader, password, localHint, modes, fields }) {
  if (modes) return persist(job, job.items, modes)
  if (fields) {
    // Files unlocked or recovered after the initial FDE scope selection
    // require a second explicit grant over the newly discovered fields.
    const items = []
    try {
      for (const source of job.items) {
        if (!fields[source.ticket]) continue
        items.push(
          ...(await readSource(job.pid, { ...source, allowed: fields[source.ticket] }, job.purpose))
        )
      }
    } catch (e) {
      discardTickets(
        job.pid,
        items.map((x) => x.token)
      )
      throw e
    }
    if (!items.length) throw Error('请先选择要授权的资料。')
    discardTickets(
      job.pid,
      job.items.map((x) => x.ticket)
    )
    patch(job.id, { items })
    return persist(job, items)
  }
  if (job.card || job.ticket) {
    const items = await readSource(job.pid, job, job.purpose)
    patch(job.id, { items })
    return persist(job, items)
  }
  const result = await prepareFile(job.pid, job.origin, job.file, { reader, password, localHint })
  if (!result.items.length) {
    const model = get().data?.model
    const challenge =
      result.reader?.fingerprint && result.reader.fingerprint === job.reader?.fingerprint
        ? job.reader
        : result.reader
    return patch(job.id, {
      status: job.localOnly ? 'failed' : readerStatus(model, challenge),
      reader: challenge,
      error: result.reader?.reason || '没有读出可用的记录。'
    })
  }
  patch(job.id, { items: result.items, skipped: result.skipped })
  if (job.origin === 'fde') return patch(job.id, { status: 'scope', reader: null })
  if (job.preview) return patch(job.id, { status: 'preview', reader: null })
  return persist(job, result.items)
}

async function run(id, opts = {}) {
  const job = find(id)
  if (!job) return { status: 'failed', error: '文件已移除，请重新选择。' }
  if (job.status === 'reading' && !opts.initial) return job
  patch(id, {
    status: 'reading',
    error: '',
    modelIssue: false,
    ...(opts.reader
      ? {
          reader: { ...job.reader, sample: opts.reader.sample, hint: opts.reader.hint },
          localOnly: false
        }
      : {})
  })
  try {
    return await perform(job, opts)
  } catch (e) {
    const current = find(id)
    if (opts.fields && current.items?.every((x) => x.ticket))
      return patch(id, { status: 'scope', error: e.message, selection: opts.fields })
    if (current.items?.length) {
      discardTickets(job.pid, current.items.map((x) => x.token || x.ticket).filter(Boolean))
    }
    return patch(id, {
      status: e.passwordRequired ? 'password' : 'failed',
      error: e.message,
      modelIssue: !!e.modelIssue,
      attemptedRevision: opts.reader?.revision,
      items: []
    })
  }
}

// Serialize each batch to bound peak memory. Capture the pid once, before the
// first await, so switching projects never redirects queued work.
export function enqueueImports(pid, entries) {
  const jobs = entries.map((x) => ({
    ...x,
    pid,
    id: crypto.randomUUID(),
    status: x.status || 'reading',
    error: x.error || ''
  }))
  useIngestion.setState((s) => ({ jobs: [...jobs, ...s.jobs] }))
  async function drain() {
    for (const job of jobs) if (job.status === 'reading') await run(job.id, { initial: true })
  }
  void drain()
  return jobs
}
export function previewImport(id) {
  const job = find(id)
  if (!job || job.status !== 'preview' || job.pid !== get().data.id || get().modal) return
  // The preview dialog now owns the staged tokens, including cleanup on cancel.
  modal('import', { recovered: job })
  remove({ ...job, items: [] })
}
export function reopenApprovals(revision) {
  // A new configuration invalidates both the last failure and the old approval.
  // Show the reviewed sample again. Only a new explicit click can send it.
  useIngestion.setState((s) => ({
    jobs: s.jobs.map((job) =>
      job.modelIssue && job.reader && job.attemptedRevision !== revision && job.status === 'failed'
        ? { ...job, status: 'permission', modelIssue: false, error: '请核对新模型与本次发送范围。' }
        : job
    )
  }))
}
export function retryImport(id, localHint = '') {
  return run(id, { localHint })
}
export function unlockImport(id, password) {
  return run(id, { password })
}
export function approveImport(id, reader) {
  return run(id, { reader })
}
export function importConflicts(id, modes) {
  return run(id, { modes })
}
export function grantImport(id, fields) {
  return run(id, { fields })
}
export function localOnly(id) {
  const job = find(id)
  if (job?.reader) patch(id, { status: 'failed', localOnly: true })
}
