import { createRoot } from 'react-dom/client'
import { useState, useEffect } from 'react'
import { TriangleAlert, LoaderCircle } from 'lucide-react'
import { TooltipProvider } from '@orca/components/ui/tooltip'
import TabGroupSplitLayout from '@orca/components/tab-group/TabGroupSplitLayout'
import { Sidebar, widthOf } from './shell/Sidebar'
import { Inspector } from './shell/Inspector'
import { DialogHost } from './dialogs/DialogHost'
import {
  get,
  set,
  useAppStore,
  modal,
  guard,
  load,
  openTab,
  go,
  newTask,
  split,
  merge,
  closeTabs,
  currentGroup,
  toggleLeft,
  toggleRight,
  flush,
  refresh
} from './store'
import { OrcaTools } from './views/OrcaTools'
import { LiveProvider } from './live/LiveProvider'

function hotkey(e) {
  const s = get()
  if (e.defaultPrevented || e.isComposing || !s.data) return
  if (e.key === 'Escape' && !s.modal) {
    if (s.drawer) set({ drawer: '' })
    else if (s.sourcePath) set({ sourcePath: null })
    return
  }
  if (s.data.orca) return
  if (s.modal || !(e.metaKey || e.ctrlKey) || e.altKey) return
  const key = e.key.toLowerCase(),
    g = currentGroup(),
    tab = g.activeTabId
  const actions = {
    k: () => modal('search'),
    n: () => newTask(),
    b: e.shiftKey ? toggleRight : toggleLeft,
    o: () => modal('import'),
    w: () => closeTabs(g.id, tab),
    '\\': () => split(g.id, tab, e.shiftKey ? 'down' : 'right'),
    '[': () => go(-1),
    ']': () => go(1),
    ',': () => modal('settings'),
    0: () => openTab('graph')
  }
  const handle =
    actions[key] ||
    (/^[1-9]$/.test(key) && g.tabOrder[Number(key) - 1]
      ? () => openTab(g.tabOrder[Number(key) - 1])
      : null)
  if (handle) {
    e.preventDefault()
    guard(handle)
  }
}
function desktopAction(action) {
  const s = get()
  if (!s.data || s.modal) return
  const g = currentGroup()
  const command = {
    new: () => newTask(),
    close: () => closeTabs(g.id, g.activeTabId),
    graph: () => openTab('graph'),
    left: toggleLeft,
    right: toggleRight,
    merge
  }[action]
  if (command) guard(command)
  else if (
    ['settings', 'project', 'import', 'discover', 'search', 'help', 'licenses'].includes(action)
  )
    modal(action)
}
function Shell() {
  const s = useAppStore(),
    d = s.data
  const [drop, setDrop] = useState(false)
  useEffect(() => {
    load().catch((e) => set({ error: e.message }))
    window.addEventListener('keydown', hotkey)
    const unlisten = window.dataagent?.onAction?.(desktopAction)
    const unsub = window.dataagent?.onQuit?.(() =>
      flush().finally(() => window.dataagent.quitReady())
    )
    const onFocus = () => {
      if (get().data?.registry) guard(() => refresh())
    }
    window.addEventListener('focus', onFocus)
    const timer = setInterval(() => {
      if (!document.hidden && get().data?.registry) guard(() => refresh())
    }, 12000)
    return () => {
      clearInterval(timer)
      window.removeEventListener('keydown', hotkey)
      window.removeEventListener('focus', onFocus)
      unsub?.()
      unlisten?.()
    }
  }, [])
  if (!d)
    return (
      <div className="boot">
        {s.error ? (
          <>
            <TriangleAlert />
            {s.error}
            <button onClick={() => location.reload()}>重试</button>
          </>
        ) : (
          <>
            <LoaderCircle className="animate-spin" /> 正在打开 DataAgent
          </>
        )}
      </div>
    )
  const { left, right } = widthOf(s),
    pid = d.id
  const focus = s.activeGroupIdByWorktree[pid]
  const narrow = s.win < 700 && s.groupsByWorktree[pid].length > 1
  const fileDrag = (e) => [...e.dataTransfer.types].includes('Files')
  const wide = s.win >= 1080
  const assets = d.assets.filter((a) => !a.blocked)
  return (
    <div
      className={d.orca ? 'app orca-hosted' : 'app'}
      data-desktop={window.dataagent?.platform}
      onDragOver={(e) => {
        if (fileDrag(e)) {
          e.preventDefault()
          if (!s.modal) setDrop(true)
        }
      }}
      onDragLeave={(e) => {
        if (!e.relatedTarget) setDrop(false)
      }}
      onDrop={(e) => {
        if (fileDrag(e)) {
          e.preventDefault()
          setDrop(false)
          if (!s.modal) modal('import', { files: [...e.dataTransfer.files] })
        }
      }}
      onPaste={(e) => {
        if (s.modal || e.target.closest('input,textarea,[contenteditable=true]')) return
        const value = e.clipboardData.getData('text/plain')
        if (value && /[\t,\n]/.test(value)) {
          e.preventDefault()
          modal('import', { paste: value })
        }
      }}
    >
      {d.orca ? (
        <>
          <OrcaTools />
          {drop && <div className="drop-mask">松开以选择加入「{d.name}」的资料</div>}
        </>
      ) : (
        <>
          <div className="workspace">
            {s.drawer && (
              <button
                className="drawer-back"
                aria-label="收起侧栏"
                onClick={() => set({ drawer: '' })}
              />
            )}
            {left > 0 && <Sidebar width={left} compact={s.win < 850} />}
            <main className="project-view">
              {narrow && (
                <div className="compact-panes">
                  {s.groupsByWorktree[pid].map((g, i) => (
                    <button
                      className={g.id === focus ? 'current' : ''}
                      key={g.id}
                      onClick={() => openTab(g.activeTabId)}
                    >
                      分屏 {i + 1}
                    </button>
                  ))}
                  <button onClick={merge}>合并</button>
                </div>
              )}
              <TabGroupSplitLayout
                key={pid}
                layout={narrow ? { type: 'leaf', groupId: focus } : s.layoutByWorktree[pid]}
                worktreeId={pid}
                focusedGroupId={focus}
                isWorktreeActive
              />
            </main>
            {right > 0 && <Inspector width={right} compact={!wide} />}
            {drop && <div className="drop-mask">松开以选择加入「{d.name}」的资料</div>}
          </div>
          <footer className="status-bar">
            <span className="ellipsis" title={d.name}>
              {d.name}
            </span>
            <button title="项目资产" onClick={() => openTab('graph')}>
              {assets.length} 项资产
            </button>
            <button title="任务列表" onClick={() => modal('search', { scope: 'tasks' })}>
              {d.tasks.filter((t) => !t.archived).length} 个任务
            </button>
            <span className="grow" />
            <button className="storage-link" onClick={() => modal('settings', { tab: 'local' })}>
              本地存储
            </button>
            <button onClick={() => modal('settings')}>设置</button>
            <button title="使用帮助和快捷键" aria-label="使用帮助" onClick={() => modal('help')}>
              帮助
            </button>
          </footer>
        </>
      )}
      <LiveProvider />
      <DialogHost />
      {s.toast && (
        <div
          className={'notice ' + (s.toast.error ? 'negative' : '')}
          role="status"
          onClick={() => set({ toast: null })}
        >
          {s.toast.text}
        </div>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(
  <TooltipProvider delayDuration={450}>
    <Shell />
  </TooltipProvider>
)
