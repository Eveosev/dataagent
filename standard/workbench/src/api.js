import { replyReader } from './host/reply'

const key = document.querySelector('meta[name="dataagent"]').content
async function response(url, body, options) {
  const res = await fetch('/api/' + url, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'X-DataAgent': key, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    ...options
  })
  if (!res.ok) {
    const problem = await res.json().catch(() => ({}))
    throw Object.assign(
      new Error(
        problem.error ||
          (res.status === 403 ? '本机连接已过期，请从启动入口重新打开。' : '无法完成操作，请重试。')
      ),
      { status: res.status, passwordRequired: problem.passwordRequired === true }
    )
  }
  return res
}

export async function conversation(pid, body, { onText, onAccepted, onStart }) {
  const readReply = replyReader(body.requestId)
  const res = await response(pid + '/conversation', body)
  // Receiving headers or a start event does not guarantee a durable turn.
  // A rejected analysis must leave the original draft and its references intact.
  let started = false,
    accepted = false
  // A UTF-8 character and a JSON line can both span HTTP chunks.
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      buffer += done ? '\n' : value
      const lines = buffer.split('\n')
      buffer = lines.pop()
      for (const line of lines) {
        if (!line.trim()) continue
        const event = readReply(JSON.parse(line))
        if (!event) continue
        if (event.type === 'error') throw Error(event.message || '未能完成回复。')
        if (!started && (event.type === 'start' || event.type === 'delta')) {
          started = true
          onStart()
        }
        if (!accepted && (event.type === 'done' || (event.type === 'delta' && event.text))) {
          accepted = true
          onAccepted?.()
        }
        if (event.type === 'done') return event
        if (event.type === 'delta' && typeof event.text === 'string') onText(event.text)
      }
      if (done) throw Error('连接中断，请查看任务记录。')
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}

export async function request(url, body, options = {}) {
  const res = await response(url, body, options)
  if (res.headers.get('content-type')?.includes('text/csv')) {
    const blob = await res.blob()
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = decodeURIComponent(
      res.headers.get('content-disposition')?.split("''")[1] || '明细.csv'
    )
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 2000)
    return
  }
  const data = await res.json()
  if (data?.modelIssue) throw Object.assign(new Error(data.error), { modelIssue: true })
  if (data?.passwordRequired) throw Object.assign(new Error(data.error), { passwordRequired: true })
  return data
}
export function params(data) {
  return new URLSearchParams(
    Object.entries(data).filter(([, v]) => v !== undefined && v !== null)
  ).toString()
}
export function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(new Error('无法读取该文件'))
    reader.readAsDataURL(file)
  })
}
