import { useRef, useState } from 'react'
import { AppShellLeftColumn } from '@orca/app-shell/chrome/AppShellLeftColumn'
import { SidebarSectionHeader } from '@orca/components/sidebar/SidebarSectionHeader'
import { SidebarContentViewport } from '@orca/components/sidebar/SidebarContentViewport'
import { SidebarToggleIcon } from '@orca/components/icons/SidebarToggleIcon'
import { RightSidebarResizeHandle } from '@orca/components/right-sidebar/layout/right-sidebar-resize-handle'
import {
  clampRightSidebarPanelWidth,
  computeMaxRightSidebarPanelWidth
} from '@orca/components/right-sidebar/layout/right-sidebar-width'
import { setSidebarLiveWidth } from '@orca/components/sidebar/chrome/sidebar-live-width'
import {
  ArrowLeft,
  ArrowRight,
  Search,
  Plus,
  ChevronDown,
  ChevronRight,
  Archive,
  SquarePen,
  Ellipsis,
  Workflow
} from 'lucide-react'
import { Glyph, IconButton, Menu, ago } from '../ui'
import {
  get,
  useAppStore,
  useData,
  layout,
  toggleLeft,
  modal,
  go,
  openTab,
  graph,
  load,
  guard,
  mutate,
  activeId,
  newTask
} from '../store'

export function widthOf(s) {
  const w = s.win
  const left =
    w < 850
      ? s.drawer === 'left'
        ? Math.min(w - 40, 300)
        : 0
      : s.ui.left
        ? Math.max(210, Math.min(s.ui.leftWidth, 420, w - 440))
        : 0
  const right =
    w < 1080
      ? s.drawer === 'right'
        ? Math.min(w - 26, 420)
        : 0
      : s.ui.right
        ? clampRightSidebarPanelWidth(s.ui.rightWidth, w, left + 80)
        : 0
  return { left, right, max: computeMaxRightSidebarPanelWidth(w, left + 80) }
}
export function Resize({ right = false }) {
  const ref = useRef(null),
    [drag, setDrag] = useState(false)
  const { left, right: width, max } = widthOf(get())
  function start(e) {
    if (e.button !== 0) return
    e.preventDefault()
    const pos = e.clientX
    setDrag(true)
    const root = document.documentElement
    const prop = right ? '--right-size' : '--left-size'
    const old = right ? width : left
    let value = old
    const update = (e) => {
      const next = old + (e.clientX - pos) * (right ? -1 : 1)
      value = right
        ? Math.max(220, Math.min(max, next))
        : Math.max(210, Math.min(420, innerWidth - 440, next))
      root.style.setProperty(prop, value + 'px')
      if (!right) setSidebarLiveWidth(value)
    }
    const finish = () => {
      setDrag(false)
      layout({ [right ? 'rightWidth' : 'leftWidth']: value })
      root.style.removeProperty(prop)
      root.classList.remove('resizing')
      window.removeEventListener('mousemove', update)
      window.removeEventListener('mouseup', finish)
      window.removeEventListener('blur', finish)
    }
    root.classList.add('resizing')
    window.addEventListener('mousemove', update)
    window.addEventListener('mouseup', finish)
    window.addEventListener('blur', finish)
  }
  if (right)
    return (
      <RightSidebarResizeHandle
        handleRef={ref}
        isResizing={drag}
        width={width}
        maxWidth={max}
        onResizeStart={start}
        onWidthChange={(w) => layout({ rightWidth: w })}
      />
    )
  return (
    <div
      className="left-sash"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整项目栏"
      tabIndex={0}
      onMouseDown={start}
      onDoubleClick={() => layout({ leftWidth: 268 })}
      onKeyDown={(e) => {
        if (['ArrowRight', 'ArrowLeft'].includes(e.key))
          layout({
            leftWidth: Math.min(420, Math.max(210, left + (e.key === 'ArrowRight' ? 12 : -12)))
          })
      }}
    />
  )
}

function Brand() {
  const cursor = useAppStore((s) => s.cursor),
    total = useAppStore((s) => s.timeline.length)
  return (
    <header className="brand">
      <img src="/static/icon.svg" width="18" height="18" alt="" />
      <strong>DataAgent</strong>
      <IconButton label="收起项目栏" onClick={toggleLeft} hint="项目栏  ⌘B">
        <SidebarToggleIcon side="left" />
      </IconButton>
      <span className="grow" />
      <IconButton label="后退" icon={ArrowLeft} disabled={cursor <= 0} onClick={() => go(-1)} />
      <IconButton
        label="前进"
        icon={ArrowRight}
        disabled={cursor >= total - 1}
        onClick={() => go(1)}
      />
    </header>
  )
}
function Section({ name, code, actions, children }) {
  const folded = useAppStore((s) => s.ui.folded),
    collapsed = !!folded[code]
  return (
    <div className="sidebar-section">
      <SidebarSectionHeader
        title={name}
        sectionId={code}
        fold={{
          collapsed,
          label: (collapsed ? '展开' : '收起') + name,
          onToggle: () => layout({ folded: { ...folded, [code]: !collapsed } })
        }}
        actions={actions}
      />
      {!collapsed && children}
    </div>
  )
}
function Project({ item }) {
  const d = useData(),
    active = useAppStore(activeId),
    mine = d.id === item.id
  const pending = useAppStore((s) => s.pending),
    folded = useAppStore((s) => s.ui.folded)
  const visible = mine ? !folded[item.id] : !!folded['show' + item.id]
  const open = async (tab) => {
    if (!mine) await load(item.id, tab)
    else if (tab === 'graph') graph()
    else if (tab) openTab(tab)
    else layout({ folded: { ...folded, [item.id]: visible } })
  }
  const add = () =>
    guard(async () => {
      if (!mine) await load(item.id)
      await newTask()
    })
  const menus = [
    ['新建对话', SquarePen, add],
    ['打开项目资产', Workflow, () => open('graph')],
    [
      '重命名项目',
      SquarePen,
      async () => {
        if (!mine) await load(item.id)
        modal('rename', { id: item.id, name: item.name })
      }
    ]
  ]
  return (
    <div className={'project ' + (mine ? 'chosen' : '')}>
      <Menu items={menus} context>
        <div className="project-row hover-row">
          <button
            className="line project-name"
            title={item.name}
            onClick={() => guard(() => open())}
            aria-expanded={visible}
          >
            {visible ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            <b className="ellipsis">{item.name}</b>
            {item.example !== null && <small>示例</small>}
          </button>
          <Menu items={menus} align="start">
            <IconButton label={item.name + '菜单'} className="on-hover" icon={Ellipsis} />
          </Menu>
          <IconButton
            icon={SquarePen}
            className="on-hover"
            label={'在' + item.name + '新建对话'}
            onClick={add}
            hint="新建对话"
          />
        </div>
      </Menu>
      {visible && (
        <div className="project-rows">
          <button
            className={'line project-assets ' + (mine && active === 'graph' ? 'active' : '')}
            onClick={() => guard(() => open('graph'))}
          >
            <Glyph type="graph" />
            项目资产
            <span className="grow" />
            <small>{mine ? d.assets.filter((a) => !a.blocked).length : ''}</small>
          </button>
          {item.tasks
            .filter((t) => !t.archived)
            .map((t) => {
              const actions = [
                ['重命名任务', SquarePen, () => modal('rename', { id: t.id, name: t.name })],
                [
                  '归档任务',
                  Archive,
                  () => mutate('archive/' + t.id),
                  { disabled: get().session?.task === t.id }
                ]
              ]
              return (
                <Menu key={t.id} items={actions} context>
                  <div
                    className={'hover-row task-row ' + (mine && active === t.id ? 'active' : '')}
                  >
                    <button
                      className="line"
                      title={t.name}
                      aria-current={mine && active === t.id ? 'page' : undefined}
                      onClick={() => guard(() => open(t.id))}
                    >
                      <span className="ellipsis">{t.name}</span>
                      <span className="grow" />
                      {pending[t.id] ? (
                        <small className="running">分析中</small>
                      ) : (
                        <small>{ago(t.updated)}</small>
                      )}
                    </button>
                    <Menu items={actions}>
                      <IconButton label={t.name + '菜单'} className="on-hover" icon={Ellipsis} />
                    </Menu>
                  </div>
                </Menu>
              )
            })}
        </div>
      )}
    </div>
  )
}
function ListView({ compact }) {
  const d = useData(),
    archived = d.tasks.filter((t) => t.archived)
  return (
    <aside className="sidebar-list">
      <div className="sidebar-fixed">
        <button className="search-open" onClick={() => modal('search')}>
          <Search size={15} />
          搜索
          <span className="grow" />
          <kbd>⌘ K</kbd>
        </button>
        <button className="line" aria-label="新建任务" onClick={() => guard(() => newTask())}>
          新建任务
          <span className="grow" />
          <kbd>⌘ N</kbd>
        </button>
        <button className="line" aria-label="导入项目资料" onClick={() => modal('import')}>
          导入资料
          <span className="grow" />
          <kbd>⌘ O</kbd>
        </button>
        <button
          className="line"
          aria-label="探查资料 · FDE Harness"
          onClick={() => modal('discover')}
        >
          探查资料
          <span className="grow" />
          <small>{d.fde ? 'FDE Harness' : 'FDE Harness 未安装'}</small>
        </button>
      </div>
      <SidebarContentViewport>
        <Section
          name="项目"
          code="projects"
          actions={
            <div className="inline-icons">
              <button
                className="sidebar-link"
                aria-label="打开示例项目"
                onClick={() => modal('examples')}
              >
                示例
              </button>
              <IconButton icon={Plus} label="新建项目" hint onClick={() => modal('project')} />
            </div>
          }
        >
          {d.projects.map((item) => (
            <Project key={item.id} item={item} />
          ))}
        </Section>
      </SidebarContentViewport>
      {archived.length > 0 && (
        <div className="sidebar-foot">
          <button className="line archive" onClick={() => modal('search', { scope: 'archive' })}>
            已归档任务
            <span className="grow" />
            {archived.length}
          </button>
        </div>
      )}
      {!compact && <Resize />}
    </aside>
  )
}
export function Sidebar({ width, compact }) {
  return (
    <div
      className={'left-pane ' + (compact ? 'drawer' : '')}
      style={{ width: 'var(--left-size, ' + width + 'px)' }}
    >
      <AppShellLeftColumn
        layout={{
          appRailVisible: false,
          showSidebar: true,
          sidebarOpen: true,
          listHiddenByRailPage: false,
          leftTitlebarChromeLayout: { shouldMount: true, isFloating: false }
        }}
        titlebarLeftControls={<Brand />}
        list={<ListView compact={compact} />}
      />
    </div>
  )
}
