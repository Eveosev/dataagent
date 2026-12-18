const glossary = {
  'Close tab {{value0}}': '关闭标签 {{value0}}',
  'Resize sidebar': '调整右栏宽度',
  'Resize panes': '调整分屏比例',
  'Split left': '在左侧分屏',
  'Split right': '在右侧分屏',
  'Split up': '在上方分屏',
  'Split down': '在下方分屏',
  Close: '关闭',
  'Move tab here': '移动到这里',
  'Drop here': '放到这里'
}
export function translate(key, fallback, values = {}) {
  return (glossary[fallback] ?? fallback ?? key).replace(
    /\{\{(\w+)\}\}/g,
    (_, k) => values[k] ?? ''
  )
}
export const useTranslate = () => translate
export const sameStringArray = (a, b) =>
  a === b || (a.length === b.length && a.every((s, i) => s === b[i]))
// The browser and desktop render the same local project, without any server-rendered or guest tabs.
export const isDesktopCreatedTabInFrameDrawnServerWorkspace = () => false
export const serverTabCount = (_pid, tabs) => tabs.length
export const webviewRegistry = new Map()
export const findBrowserClientPageWebview = (id) =>
  document.querySelector('webview[data-id="' + CSS.escape(id) + '"]')
let held = 0
export function acquireWebviewsDragPassthrough() {
  let live = true
  if (++held === 1) document.documentElement.toggleAttribute('data-dragging', true)
  return () => {
    if (!live) return
    live = false
    if (--held === 0) document.documentElement.removeAttribute('data-dragging')
  }
}
