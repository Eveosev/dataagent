// Only the parent which loaded this particular document can initialize it.
// No token is accepted from a URL, cookies, a sibling frame or persisted state.
let capability
let chats = []
let id = 0
const pending = new Map()
const notify = (message) => window.parent.postMessage({ channel: 'dataagent', ...message }, '*')
let ready
export const initialized = new Promise((resolve) => {
  ready = resolve
})

function request(kind, picks) {
  const call = ++id
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      pending.delete(call)
      reject(Error('操作已超时，请重试。'))
    }, 180000)
    pending.set(call, (message) => {
      clearTimeout(timeout)
      if (message.error) reject(Error(message.error))
      else resolve(message.result)
    })
    notify({ kind, call, picks })
  })
}

function syncTheme({ dark, tokens }) {
  const root = document.documentElement
  root.classList.toggle('dark', !!dark)
  root.style.colorScheme = dark ? 'dark' : 'light'
  for (const [name, value] of Object.entries(tokens ?? {})) {
    if (
      /^--[\w-]+$/.test(name) &&
      typeof value === 'string' &&
      value.length < 160 &&
      CSS.supports('color', value)
    )
      root.style.setProperty(name, value)
  }
}

window.addEventListener('message', ({ data, source, origin }) => {
  if (
    source !== window.parent ||
    window.parent === window ||
    !['file://', 'null'].includes(origin) ||
    data?.channel !== 'dataagent'
  )
    return
  if (data.kind === 'initialize' && !capability && /^[a-zA-Z0-9_-]{43}$/.test(data.key)) {
    capability = data.key
    syncTheme(data)
    ready()
    return
  }
  if (!capability) return
  if (data.kind === 'theme') syncTheme(data)
  if (data.kind === 'chats' && Array.isArray(data.chats)) {
    chats = data.chats
    window.dispatchEvent(new Event('workspace-chats'))
  }
  if (data.kind === 'label' && typeof data.name === 'string') {
    window.dispatchEvent(new CustomEvent('host-label', { detail: data.name }))
  }
  if (data.kind === 'response') {
    pending.get(data.call)?.(data)
    pending.delete(data.call)
  }
  if (data.kind === 'visibility')
    window.dispatchEvent(new CustomEvent('host-visibility', { detail: data.visible }))
})
window.dataagent = Object.freeze({
  authorization: () => {
    if (!capability) throw Error('请从所属项目重新打开标签。')
    return 'Bearer ' + capability
  },
  voice: (url) => {
    if (!capability || url.host !== location.host || url.protocol !== 'ws:')
      throw Error('实时连接已失效。')
    return new WebSocket(url, 'da.' + capability)
  },
  openChats: () => chats,
  resume: (id) => request('resume', id),
  openChat: (picks = []) => request('chat', picks),
  chooseRegistry: () => request('registry')
})
export const announce = () => notify({ kind: 'ready' })
export const mounted = () => notify({ kind: 'loaded' })

// Only navigation chords may cross the editor boundary. Editing and IME stay local.
window.addEventListener('keydown', (event) => {
  if (!capability || event.defaultPrevented || event.isComposing || !event.isTrusted) return
  const code = event.code
  if (
    code === 'Tab'
      ? !event.ctrlKey || event.metaKey || event.altKey
      : !event.metaKey ||
        event.ctrlKey ||
        !/^(BracketLeft|BracketRight|Digit[1-9]|Key[BTWPJ])$/.test(code)
  )
    return
  if (code === 'KeyW' && (event.shiftKey || event.altKey)) return
  if (code === 'KeyB' && event.target.closest?.('input,textarea,[contenteditable=true]')) return
  event.preventDefault()
  notify({ kind: 'shortcut', code, shifted: event.shiftKey, alt: event.altKey })
})
