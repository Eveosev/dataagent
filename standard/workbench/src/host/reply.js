import { createAgentSessionTextAppendReader } from '../../vendor/orca/src/shared/agent-session/view/live-read/agent-session-text-append.ts'

// Match one DataAgent request to one Orca journal epoch. A replacement adapter
// may replay receipts, but an out-of-order append must never corrupt the reply.
export function replyReader(requestId) {
  const read = createAgentSessionTextAppendReader({})
  let cursor = 0
  const item = {
    itemId: requestId,
    body: { kind: 'message', role: 'assistant', blocks: [{ type: 'text', text: '' }] }
  }
  read({ type: 'snapshot', page: { epoch: requestId, items: [item] } })
  return (event) => {
    if (event.requestId !== requestId) throw Error('回复不属于本次请求。')
    if (event.type === 'start' || event.replay) return event
    if (!Number.isSafeInteger(event.sequence)) throw Error('回复缺少序号。')
    if (event.sequence <= cursor) return null
    if (event.sequence !== cursor + 1) throw Error('回复不连续，请查看任务记录。')
    cursor = event.sequence
    if (event.type !== 'delta') return event
    const batch = read({
      type: 'batch',
      batch: {
        cursor: { epoch: requestId, sequence: cursor },
        items: [{ ...item, textAppend: { from: event.from, text: event.text } }],
        removedItemIds: []
      }
    })
    if (!batch) throw Error('回复位置已变化，请查看任务记录。')
    return { ...event, text: batch.batch.items[0].body.blocks[0].text }
  }
}
