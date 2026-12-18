// Editor content only. All project/tree/tab/shortcut ownership stays with Orca.
import { createRoot } from 'react-dom/client'
import { useEffect, useState } from 'react'
import { TooltipProvider } from '@orca/components/ui/tooltip'
import { DialogHost } from './dialogs/DialogHost'
import { LiveProvider } from './live/LiveProvider'
import { endSession } from './live/actions'
import { OrcaTools } from './views/OrcaTools'
import { useAppStore, get, set, guard, load, refresh, modal, flush, toast, mutate } from './store'
import { announce, initialized, mounted } from './desktop-context'

function DataEditor() {
  const [dragging, setDragging] = useState(false)
  const data = useAppStore((s) => s.data)
  const error = useAppStore((s) => s.error)
  const notice = useAppStore((s) => s.toast)
  useEffect(() => {
    let visible = true
    let running = false
    const sync = () => {
      if (visible && !running && !document.hidden && get().data?.registry) {
        running = true
        guard(() =>
          refresh().finally(() => {
            running = false
          })
        )
      }
    }
    const updateName = (event) => {
      const d = get().data
      const name = event.detail
        .replace(/[\s\x00-\x1f]+/g, ' ')
        .trim()
        .slice(0, 100)
      if (!d?.id || !name || name === d.name) return
      guard(async () => {
        await mutate('rename/' + d.id, { name })
        document.title = name + ' · DataAgent'
      })
    }
    const visibility = (event) => {
      visible = !!event.detail
      if (visible) sync()
      else {
        setDragging(false)
        if (get().session?.call) {
          endSession()
          toast('切换标签后已停止 SkyLive 采集。')
        }
        void flush()
      }
    }
    const escape = (event) => {
      if (event.key === 'Escape' && !get().modal) {
        if (get().drawer) set({ drawer: '' })
        else if (get().sourcePath) set({ sourcePath: null })
      }
    }
    const timer = setInterval(sync, 12_000)
    window.addEventListener('host-label', updateName)
    window.addEventListener('host-visibility', visibility)
    window.addEventListener('focus', sync)
    window.addEventListener('keydown', escape)
    return () => {
      clearInterval(timer)
      window.removeEventListener('host-label', updateName)
      window.removeEventListener('host-visibility', visibility)
      window.removeEventListener('focus', sync)
      window.removeEventListener('keydown', escape)
    }
  }, [])
  if (!data) return <div className="boot">{error ?? '正在打开项目资料…'}</div>
  const isFile = (e) => [...e.dataTransfer.types].includes('Files')
  return (
    <div
      className="app orca-hosted"
      onDragOver={(e) => {
        if (isFile(e)) {
          e.preventDefault()
          if (!get().modal) setDragging(true)
        }
      }}
      onDragLeave={(e) => {
        if (!e.relatedTarget) setDragging(false)
      }}
      onDrop={(e) => {
        if (!isFile(e)) return
        e.preventDefault()
        setDragging(false)
        if (!get().modal) modal('import', { files: [...e.dataTransfer.files] })
      }}
      onPaste={(e) => {
        if (get().modal || e.target.closest('input,textarea,[contenteditable=true]')) return
        const value = e.clipboardData.getData('text/plain')
        if (value && /[\t,\n]/.test(value)) {
          e.preventDefault()
          modal('import', { paste: value })
        }
      }}
    >
      <OrcaTools />
      {dragging && <div className="drop-mask">松开以选择加入「{data.name}」的资料</div>}
      <LiveProvider />
      <DialogHost />
      {notice && (
        <div
          className={'notice ' + (notice.error ? 'negative' : '')}
          role="status"
          onClick={() => set({ toast: null })}
        >
          {notice.text}
        </div>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')).render(
  <TooltipProvider delayDuration={450}>
    <DataEditor />
  </TooltipProvider>
)
announce()
initialized.then(async () => {
  try {
    await load()
  } catch (error) {
    set({ error: error.message })
  } finally {
    mounted()
  }
})
