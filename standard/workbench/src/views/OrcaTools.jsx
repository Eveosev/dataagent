import { useState } from 'react'
import { ArrowLeft, AudioLines, ChartColumn, PanelRight, Settings2, SquarePen } from 'lucide-react'
import { Inspector } from '../shell/Inspector'
import { widthOf } from '../shell/Sidebar'
import { LiveDock } from '../live/LiveProvider'
import { IconButton } from '../ui'
import {
  activeId,
  get,
  graph,
  guard,
  modal,
  mutate,
  openNativeChat,
  openTab,
  plain,
  set,
  toggleRight,
  useAppStore,
  useData
} from '../store'
import { AssetPage } from './AssetPage'
import { Composer } from './Composer'
import { Graph } from './Graph'
import { ResponseCard } from './Response'

function Results({ turns, pending }) {
  return (
    <div className="tool-results scroll">
      {pending && (
        <p role="status" className="muted">
          正在计算…
        </p>
      )}
      {turns.toReversed().map((t) => (
        <section key={t.id}>
          {t.question && <p className="tool-query">{plain(t.question)}</p>}
          <ResponseCard turn={t} />
        </section>
      ))}
    </div>
  )
}

// Orca owns the chat and window navigation. This page only presents project
// data, calculations, and the controls for an explicitly started live session.
export function OrcaTools() {
  const d = useData()
  const active = useAppStore(activeId)
  const win = useAppStore((s) => s.win)
  const drawer = useAppStore((s) => s.drawer)
  const ui = useAppStore((s) => s.ui)
  const session = useAppStore((s) => s.session)
  const pending = useAppStore((s) => s.pending[active])
  const [starting, setStarting] = useState(false)
  const { right } = widthOf({ win, drawer, ui })
  const compact = win < 1080
  const asset = d.byId[active]
  const task = d.tasks.find((t) => t.id === active && !t.archived)
  const turns = task ? d.turns.filter((t) => t.task === active) : []
  const results = !!(turns.length || pending)
  const table = d.assets.some((a) => !a.blocked && a.type === 'table')
  const lastLive = session && d.turns.findLast((t) => t.task === session.task)

  async function startLive() {
    if (starting) return
    if (session) return openTab(session.task)
    setStarting(true)
    try {
      const reportTask =
        asset?.type === 'report' && d.tasks.find((t) => t.id === asset.task && !t.archived)
      const empty = d.tasks.find(
        (t) =>
          !t.archived &&
          t.name === '新对话' &&
          !d.turns.some((x) => x.task === t.id) &&
          !d.previews.some((x) => x.task === t.id)
      )
      const owner = task || reportTask || empty || (await mutate('tasks'))
      if (get().data?.id === d.id && !get().session) modal('sky', { task: owner.id })
    } finally {
      setStarting(false)
    }
  }

  return (
    <div className="workspace orca-tools">
      <main className="project-view">
        <header className="tools-heading">
          {(asset || results) && (
            <IconButton icon={ArrowLeft} label="返回关系画布" hint onClick={() => graph()} />
          )}
          <strong className="ellipsis" title={d.name}>
            {d.name}
          </strong>
          <span className="grow" />
          {table && (
            <IconButton
              icon={ChartColumn}
              label="分析条件"
              hint
              onClick={() =>
                modal('conditions', {
                  task: session?.task || task?.id,
                  ids: asset?.type === 'table' ? [asset.id] : []
                })
              }
            >
              <span>分析</span>
            </IconButton>
          )}
          {!session && (
            <button
              disabled={starting}
              className="sky-entry"
              aria-label="SkyLive 视频对话"
              onClick={() => guard(startLive)}
            >
              <AudioLines size={15} /> SkyLive
            </button>
          )}
          <IconButton
            icon={SquarePen}
            label="新对话"
            hint="在 Orca 中新建对话"
            onClick={() => guard(openNativeChat)}
          >
            <span>新对话</span>
          </IconButton>
          <IconButton icon={Settings2} label="设置" hint onClick={() => modal('settings')} />
          {!right && <IconButton icon={PanelRight} label="显示资料栏" hint onClick={toggleRight} />}
        </header>
        <div className="tools-surface">
          {asset && !asset.blocked ? (
            <AssetPage key={asset.id} asset={asset} />
          ) : results ? (
            <Results key={turns.at(-1)?.id || active} turns={turns} pending={pending} />
          ) : (
            <Graph key={d.id} />
          )}
        </div>
        {session && (
          <div className="tools-live">
            <div className="chat-width dock">
              <LiveDock task={session.task} />
              {(!session.call || session.keyboard) && (
                <Composer key={session.task} task={session.task} previous={lastLive?.answer} />
              )}
            </div>
          </div>
        )}
      </main>
      {compact && !!right && (
        <button className="drawer-back" aria-label="收起侧栏" onClick={() => set({ drawer: '' })} />
      )}
      {right > 0 && <Inspector width={right} compact={compact} />}
    </div>
  )
}
