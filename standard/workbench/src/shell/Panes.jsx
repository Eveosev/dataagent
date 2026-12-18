import { useState } from 'react'
import { useDroppable } from '@dnd-kit/core'
import {
  Pin,
  PanelLeftClose,
  PanelRightClose,
  Columns2,
  Rows2,
  Plus,
  Ellipsis,
  ChevronLeft,
  ChevronRight,
  Copy,
  SquarePen,
  X,
  PanelsTopLeft,
  Workflow,
  PanelLeftOpen,
  PanelRightOpen,
  FilePlus2
} from 'lucide-react'
import { PaneCard } from '@orca/components/tab-group/panel/PaneCard'
import { getTabPaneBodyDroppableId } from '@orca/components/tab-group/drag/useTabDragSplit'
import TabGroupDropOverlay from '@orca/components/tab-group/drag/TabGroupDropOverlay'
import { WindowedTabStrip } from '@orca/components/tab-bar/strip/WindowedTabStrip'
import { useTabStripSlotProps } from '@orca/components/tab-bar/strip/use-tab-strip-slot-props'
import { useTabStripActivation } from '@orca/components/tab-bar/strip/tab-strip-activation'
import { useTabStripOverflowNavigation } from '@orca/components/tab-bar/strip/tab-strip-overflow-navigation'
import { useTabStripScrollMemory } from '@orca/components/tab-bar/strip/tab-strip-scroll-memory'
import { useTabStripDragScrollHandlers } from '@orca/components/tab-bar/strip/tab-strip-drag-scroll'
import { TabStripScrollIndicator } from '@orca/components/tab-bar/strip/TabStripScrollIndicator'
import { TabStripTooltipProvider } from '@orca/components/tab-bar/strip/TabStripTooltipProvider'
import { preventMiddleButtonDefault } from '@orca/components/tab-bar/strip/middle-button-default-guard'
import {
  getDropIndicatorClasses,
  getTabRootStateClasses
} from '@orca/components/tab-bar/strip/drop-indicator'
import { useSortableTabDrag } from '@orca/components/tab-bar/terminal-tabs/use-sortable-tab-drag'
import { SortableTabCloseButton } from '@orca/components/tab-bar/terminal-tabs/SortableTabCloseButton'
import { TabRenameInput } from '@orca/components/tab-bar/strip/TabRenameInput'
import { Glyph, IconButton, iconType, Menu } from '../ui'
import {
  useAppStore,
  useData,
  focus,
  activateTab,
  closeTabs,
  newTask,
  split,
  merge,
  modal,
  mutate,
  layout,
  guard,
  openTab,
  toggleLeft,
  toggleRight
} from '../store'
import { Graph } from '../views/Graph'
import { AssetPage } from '../views/AssetPage'
import { Chat } from '../views/Chat'

export function TabLeadingIcon({ spec }) {
  return spec.type === 'task' ? null : <Glyph type={spec.type} size={14} />
}
export const resolveTabDragLeadingIconSpec = (drag) => drag.leadingIcon
function Tab({ item, group, insert }) {
  const d = useData(),
    pid = d.id,
    groupId = group.id,
    active = item === group.activeTabId
  const type = iconType(item, d),
    title =
      type === 'graph'
        ? '数据关系画布'
        : d.byId[item]?.name || d.tasks.find((t) => t.id === item)?.name || '新对话'
  const pins = useAppStore((s) => s.ui.pins),
    pinned = pins.includes(item)
  const [edit, setEdit] = useState(false)
  const slot = useTabStripSlotProps(item, active)
  const { attributes, listeners, setNodeRef } = useSortableTabDrag(item, {
    kind: 'tab',
    worktreeId: pid,
    groupId,
    unifiedTabId: item,
    visibleTabId: item,
    tabType: type === 'task' ? 'agent-session' : 'editor',
    label: title,
    leadingIcon: { type }
  })
  const act = useTabStripActivation({
    onActivate: () => activateTab(groupId, item),
    disabled: edit
  })
  const close = (how) => closeTabs(groupId, item, how)
  const menu = [
    type !== 'graph' && ['重命名', SquarePen, () => setEdit(true)],
    [
      pinned ? '取消固定' : '固定标签',
      Pin,
      () => layout({ pins: pinned ? pins.filter((x) => x !== item) : [...pins, item] })
    ],
    ['复制名称', Copy, () => navigator.clipboard.writeText(title)],
    '-',
    ['向右分屏', Columns2, () => split(groupId, item)],
    ['向下分屏', Rows2, () => split(groupId, item, 'down')],
    '-',
    ['关闭标签', X, () => close('one'), { shortcut: '⌘W' }],
    ['关闭其他标签', PanelsTopLeft, () => close('others')],
    ['关闭左侧标签', PanelLeftClose, () => close('left')],
    ['关闭右侧标签', PanelRightClose, () => close('right')]
  ]
  const rename = (value) => {
    setEdit(false)
    if (value.trim() && value.trim() !== title)
      guard(() => mutate('rename/' + item, { name: value.trim() }))
  }
  return (
    <div {...slot}>
      <Menu context items={menu}>
        <div
          ref={setNodeRef}
          {...attributes}
          {...listeners}
          aria-label={title}
          aria-selected={active}
          role="tab"
          data-tab-id={item}
          className={
            'da-tab group/tab relative ' +
            getTabRootStateClasses(active) +
            ' ' +
            getDropIndicatorClasses(insert?.visibleTabId === item ? insert.side : null)
          }
          onPointerDown={(e) => {
            if (!edit) act.onPointerDown(e, listeners?.onPointerDown)
          }}
          onClick={(e) => {
            if (e.detail === 0 && !edit) activateTab(groupId, item)
          }}
          onKeyDown={(e) => {
            if (!edit) act.onKeyDown(e)
          }}
          onMouseDown={preventMiddleButtonDefault}
          onMouseUp={preventMiddleButtonDefault}
          onAuxClick={(e) => {
            preventMiddleButtonDefault(e)
            if (e.button === 1) close('one')
          }}
          onDoubleClick={() => type !== 'graph' && setEdit(true)}
        >
          <TabLeadingIcon spec={{ type }} />
          {edit ? (
            <TabRenameInput
              autoFocus
              defaultValue={title}
              onFocus={(e) => e.target.select()}
              onKeyDown={(e) => {
                e.stopPropagation()
                if (e.nativeEvent.isComposing) return
                if (e.key === 'Escape') {
                  e.currentTarget.value = title
                  setEdit(false)
                }
                if (e.key === 'Enter') e.currentTarget.blur()
              }}
              onBlur={(e) => rename(e.target.value)}
            />
          ) : (
            <span className="tab-label" title={title}>
              {title}
            </span>
          )}
          {pinned ? (
            <Pin size={12} />
          ) : (
            <SortableTabCloseButton
              tabTitle={title}
              isActive={active}
              onClose={() => close('one')}
            />
          )}
        </div>
      </Menu>
    </div>
  )
}

function Strip({ group, pid, focused, insert }) {
  const order = group.tabOrder,
    active = group.activeTabId
  const {
    tabStripRef,
    tabStripOverflowState: overflow,
    scrollTabStrip,
    subscribeToStripResize
  } = useTabStripOverflowNavigation({
    activeVisibleTabId: active,
    activeDockSlotId: active,
    isFocused: focused,
    layoutKey: order.join('/'),
    slotIds: order,
    worktreeId: pid
  })
  useTabStripScrollMemory(group.id, pid, tabStripRef, active)
  const drag = useTabStripDragScrollHandlers(scrollTabStrip, {
    start: overflow.canScrollStart,
    end: overflow.canScrollEnd
  })
  const arrow = (start) => (
    <IconButton
      icon={start ? ChevronLeft : ChevronRight}
      label={start ? '向左滚动' : '向右滚动'}
      disabled={start ? !overflow.canScrollStart : !overflow.canScrollEnd}
      onMouseEnter={start ? drag.onDragScrollStartEnter : drag.onDragScrollEndEnter}
      onMouseLeave={drag.onDragScrollLeave}
      onClick={() => scrollTabStrip(start ? 'start' : 'end')}
    />
  )
  return (
    <TabStripTooltipProvider>
      {overflow.hasOverflow && arrow(true)}
      <div className="strip-viewport">
        <WindowedTabStrip
          stripRef={tabStripRef}
          subscribeToStripResize={subscribeToStripResize}
          sortableIds={order}
          activeVisibleTabId={active}
          renderStrip={(segments) => (
            <div
              data-tab-strip-scroller=""
              ref={tabStripRef}
              className="terminal-tab-strip"
              role="tablist"
            >
              {segments.map((seg) =>
                seg.kind === 'gap' ? (
                  <span
                    key={'gap' + seg.start}
                    style={{ flex: '0 0 ' + ((seg.end - seg.start) * 94 - 6) + 'px' }}
                  />
                ) : (
                  order
                    .slice(seg.start, seg.end)
                    .map((k) => <Tab key={k} item={k} group={group} insert={insert} />)
                )
              )}
            </div>
          )}
        />
        <TabStripScrollIndicator
          hasOverflow={overflow.hasOverflow}
          scrollContainerRef={tabStripRef}
          subscribeToStripResize={subscribeToStripResize}
          disabled={drag.isTabDragActive}
        />
      </div>
      {overflow.hasOverflow && arrow(false)}
    </TabStripTooltipProvider>
  )
}

export default function DataPane({
  groupId,
  worktreeId: pid,
  isFocused,
  hoveredTabInsertion,
  hasSplitGroups,
  outerEdges,
  isTabDragActive
}) {
  const d = useData(),
    groups = useAppStore((s) => s.groupsByWorktree[pid])
  const group = groups?.find((g) => g.id === groupId)
  const win = useAppStore((s) => s.win),
    ui = useAppStore((s) => s.ui)
  const { setNodeRef, isOver } = useDroppable({
    id: getTabPaneBodyDroppableId(groupId),
    data: { kind: 'pane-body', worktreeId: pid, groupId }
  })
  if (!group) return null
  const tab = group.activeTabId,
    asset = d.byId[tab]
  const left = outerEdges.left && outerEdges.top && (!ui.left || win < 850)
  const right = outerEdges.right && outerEdges.top && (!ui.right || win < 1080)
  const actions = [
    ['新建对话', SquarePen, () => newTask([], groupId), { shortcut: '⌘N' }],
    ['打开关系画布', Workflow, () => openTab('graph', groupId)],
    ['导入资料', FilePlus2, () => modal('import')],
    '-',
    ['向右分屏', Columns2, () => split(groupId, tab), { shortcut: '⌘\\' }],
    ['向下分屏', Rows2, () => split(groupId, tab, 'down')],
    hasSplitGroups && ['合并所有分屏', PanelsTopLeft, merge],
    '-',
    ['关闭当前标签', X, () => closeTabs(groupId, tab)]
  ]
  return (
    <section
      className="da-pane"
      data-group-id={groupId}
      data-unfocused-split-group={!isFocused ? '' : undefined}
      onPointerDownCapture={(e) => {
        if (!isTabDragActive && !e.target.closest('[role=tab]')) focus(groupId)
      }}
      onFocusCapture={() => {
        if (!isTabDragActive && !isFocused) focus(groupId)
      }}
    >
      <header className={'da-strip ' + (left ? 'left-restore' : '')} data-tab-group-strip="">
        {left && <IconButton label="显示项目栏" icon={PanelLeftOpen} onClick={toggleLeft} />}
        <Strip group={group} pid={pid} focused={isFocused} insert={hoveredTabInsertion} />
        <IconButton
          icon={Plus}
          label="新建对话"
          hint="新建对话  ⌘N"
          onClick={() => guard(() => newTask([], groupId))}
        />
        <Menu items={actions} align="end">
          <IconButton icon={Ellipsis} label="标签与分屏" />
        </Menu>
        {right && <IconButton icon={PanelRightOpen} label="显示资料栏" onClick={toggleRight} />}
      </header>
      <div
        ref={setNodeRef}
        data-tab-group-body-id={groupId}
        data-worktree-id={pid}
        className="pane-slot"
      >
        <PaneCard active={isFocused} surfaceClassName="da-surface">
          {tab === 'graph' ? (
            <Graph />
          ) : asset ? (
            <AssetPage key={tab} asset={asset} />
          ) : (
            <Chat key={tab} task={tab} focused={isFocused} />
          )}
        </PaneCard>
        {isOver && isTabDragActive && <TabGroupDropOverlay zone="center" />}
      </div>
    </section>
  )
}
