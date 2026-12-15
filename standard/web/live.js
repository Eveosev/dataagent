import { call } from './common.js'

const sessions = 'analysis/sessions'
const id = () => crypto.randomUUID()

// One controller per tab and parent analysis. A late HTTP response may never paint over
// a newer local input, even if the newer one has not reached the server yet.
export class Live {
  constructor(root, update, fail) {
    this.root = root
    this.update = update
    this.fail = fail
    this.turn = 0
    this.selections = new Map()
  }

  async start() {
    if (!this.opening) {
      this.opening = call(sessions, { run: this.root.id })
        .then((state) => {
          this.state = state
          this.path = sessions + '/' + state.session
        })
        .catch((e) => {
          this.opening = null
          throw e
        })
    }
    await this.opening
  }

  close() {
    this.closed = true
    this.pending?.cancel?.()
    this.pending = null
    if (this.opening)
      this.opening.then(() => fetch('/api/' + this.path, { method: 'DELETE' })).catch(() => {})
  }

  async select(label) {
    await this.start()
    const match = this.state.focus_refs.find((x) => x.label === label)
    if (!match) throw new Error('该分组不能单独引用，请重新选择。')
    this.focus = match
  }

  async submit(question, plan, review, collaboration, voiceRef) {
    const previous = this.pending || this.stopping
    previous?.cancel?.()
    const job = { op: id(), question, turn: ++this.turn }
    this.pending = job
    this.update('progress')
    try {
      await this.start()
      await this.dismissed
      if (this.pending !== job) return
      job.ticket = review
        ? call(this.path + '/reviews', {
            generation: this.state.generation,
            proposal_ref: review.proposal_ref,
            accept: true,
            question,
            plan,
          })
        : call(this.path + '/turns', {
            op_id: job.op,
            turn_seq: job.turn,
            base: this.state.base,
            question,
            plan,
            collaboration,
            voice_ref: voiceRef,
            focus_ref:
              collaboration || /这个|这一个|这里|这一项/.test(question) ? this.focus?.ref : undefined,
            replaces: previous?.op,
          })
      const ticket = await job.ticket
      if (this.pending !== job) return
      let state
      do {
        await this.wait(job, ticket)
        if (this.pending !== job) return
        state = await call(this.path)
        ticket.after = state.stream_seq
      } while (this.pending === job && state.status === 'pending')
      if (this.pending !== job) return
      if (ticket.generation !== state.generation) throw new Error('会话状态已变化，请重新核对。')
      await this.show(state, job)
      if (!this.closed && this.turn === job.turn && !state.error) return job.op
    } catch (error) {
      if (this.pending !== job) return
      if (error.status === 409 && this.path) {
        try {
          const state = await call(this.path)
          if (this.pending !== job) return
          if (state.status !== 'pending') await this.show(state, job)
        } catch {
          // The source or metric may have expired. Never replay the failed request.
        }
      }
      if (this.pending === job) {
        this.pending = null
        this.update('progress')
      }
      if (!this.closed && this.turn === job.turn) this.fail(error)
    }
  }

  wait(job, ticket) {
    return new Promise((done) => {
      const stream = new EventSource('/api/' + this.path + '/events?after=' + ticket.after)
      const finish = () => {
        stream.close()
        clearTimeout(timeout)
        done()
      }
      const timeout = setTimeout(finish, 10000)
      job.cancel = finish
      stream.onerror = finish // Reconcile with server state on reconnect, never resubmit.
      stream.onmessage = (event) => {
        const e = JSON.parse(event.data)
        if (
          e.type === 'refresh' ||
          (e.generation >= ticket.generation &&
            ['preview_ready', 'guided', 'error', 'interrupt', 'review', 'reverted', 'adopted'].includes(
              e.type,
            ))
        )
          finish()
      }
    })
  }

  async show(state, job) {
    const turn = this.turn
    const preview = state.preview_ref ? await call(this.path + '/results/' + state.preview_ref) : null
    if (this.closed || turn !== this.turn || (job && this.pending !== job)) return
    const before = this.preview || this.root
    const next = preview || this.root
    if (this.focus) this.selections.set(before.id, this.focus.label)
    else this.selections.delete(before.id)
    if (this.selections.size > 7) this.selections.delete(this.selections.keys().next().value)
    this.state = state
    this.preview = preview
    this.pending = null
    // A question about a control can interrupt a follow-up about a selected group.
    // A different view has fresh references and cannot inherit the old selection.
    const { label, anchor } = state.guidance || {}
    if (label != null) this.focus = state.focus_refs.find((item) => item.label === label)
    else if (
      next.id !== before.id ||
      ['interrupted', 'error', 'review'].includes(state.status) ||
      ['types', 'filters', 'evidence', 'adopt'].includes(anchor)
    )
      this.focus = state.focus_refs.find((item) => item.label === this.selections.get(next.id))
    else this.focus = null
    this.update(state.status, preview || this.root)
    if (state.error) this.fail(new Error(state.error))
  }

  async stop() {
    const job = this.pending
    if (!job) return
    this.stopping = job
    this.pending = null
    job.cancel?.()
    this.update('progress')
    try {
      if (!job.ticket) return
      const { generation } = await job.ticket
      if (this.closed) return
      const reply = await call(this.path + '/interrupt', { generation })
      if (reply.stopped && !this.closed && job.turn === this.turn) {
        const state = await call(this.path)
        if (!this.closed && job.turn === this.turn) await this.show(state)
      }
    } finally {
      if (this.stopping === job) this.stopping = null
    }
  }

  dismiss(review) {
    if (this.closed || this.state.review !== review || this.pending) return
    this.state.review = null
    this.dismissed = call(this.path + '/reviews', {
      generation: this.state.generation,
      proposal_ref: review.proposal_ref,
      accept: false,
    }).catch(this.fail)
  }

  async revert() {
    await this.dismissed
    const { generation, base } = this.state
    const state = await call(this.path + '/revert', { generation, base })
    await this.show(state)
  }

  async adopt() {
    await this.dismissed
    const { generation, base, preview_ref } = this.state
    this.saveKey ||= id()
    return call(this.path + '/adopt', { generation, base, preview_ref, op_id: this.saveKey })
  }
}
