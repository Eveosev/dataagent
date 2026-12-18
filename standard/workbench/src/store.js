import { create } from 'zustand'
import { request, conversation } from './api'
import { installTabGroupScopedStateRetirement } from '@orca/lib/workspace/tabs/tab-group-scoped-state'
import {
  buildSplitNode,
  replaceLeaf,
  removeGroupLayoutLeaf,
  findSiblingGroupId,
  updateSplitRatio
} from '@shared/workspace-layout/tab-groups/tab-group-layout-tree'
import { directionalCloseIds } from '@orca/components/tab-group/workspace-model/directional-close-ids'

const id = () => crypto.randomUUID()
const leaf = (groupId) => ({ type: 'leaf', groupId })
const makeGroup = (tabs, active = tabs[0]) => ({ id: id(), tabOrder: tabs, activeTabId: active })
const uiDefaults = {
  left: true,
  right: true,
  leftWidth: 268,
  rightWidth: 315,
  drafts: {},
  positions: {},
  folded: {},
  pins: [],
  lastTask: null
}
export const useAppStore = create(() => ({
  data: null,
  settings: { nativeChatComposerSpellcheck: false },
  ui: uiDefaults,
  groupsByWorktree: {},
  layoutByWorktree: {},
  activeGroupIdByWorktree: {},
  unifiedTabsByWorktree: {},
  modal: null,
  side: { mode: 'assets' },
  toast: null,
  pending: {},
  drawer: '',
  timeline: [],
  cursor: -1,
  sourcePath: null,
  win: window.innerWidth,
  session: null,
  saving: false,
  error: null,
  editorRequest: null,
  previewDragActiveTab: ({ worktreeId, groupId, tabId }) => {
    if (project() === worktreeId) activateTab(groupId, tabId, false)
  },
  restoreDragActivationSnapshot: (pid, snapshot) => {
    if (pid !== project() || !snapshot) return
    const batch = panes()
    for (const g of batch.groups) {
      const previous = snapshot.activeTabIdByGroup[g.id]
      if (g.tabOrder.includes(previous)) g.activeTabId = previous
    }
    apply({ ...batch, focus: snapshot.activeGroupId })
  },
  restoreSourceGroupActiveTabAfterDrop: ({ worktreeId, sourceGroupId, snapshot }) => {
    if (worktreeId !== project()) return
    const batch = panes(),
      g = batch.groups.find((x) => x.id === sourceGroupId)
    const previous = snapshot.activeTabIdByGroup[sourceGroupId]
    if (g?.tabOrder.includes(previous)) {
      g.activeTabId = previous
      apply(batch)
    }
  }
}))
installTabGroupScopedStateRetirement(useAppStore)
export const get = useAppStore.getState,
  set = useAppStore.setState
export const project = () => get().data?.id
export const currentGroup = (s = get()) =>
  s.groupsByWorktree[s.data?.id]?.find((g) => g.id === s.activeGroupIdByWorktree[s.data?.id])
export const activeId = (s = get()) => currentGroup(s)?.activeTabId
export const useData = () => useAppStore((s) => s.data)
export const taskFor = (s = get()) =>
  s.data?.tasks.find((t) => t.id === activeId(s)) ||
  s.data?.tasks.find((t) => t.id === s.ui.lastTask && !t.archived)
export const refToken = (key) => '⟪' + key + '⟫'
export const plain = (text, data = get().data) =>
  text.replace(/⟪(\w+)⟫/g, (_, key) => '@' + (data.byId[key]?.name || '资料不可用'))
export const tabName = (key, d = get().data) =>
  key === 'graph'
    ? '数据关系画布'
    : d.byId[key]?.name || d.tasks.find((t) => t.id === key)?.name || '新对话'
export const validTab = (d, key) =>
  key === 'graph' ||
  (d.byId[key] && !d.byId[key].blocked) ||
  d.tasks.some((t) => t.id === key && !t.archived)
export const pathApi = (url, body, options) => request(project() + '/' + url, body, options)
export const modal = (type, props = {}) =>
  set({ modal: type ? { type, ...props } : null, drawer: '' })
export const side = (mode = 'assets', extra = {}) => {
  set({ side: { mode, ...extra }, drawer: get().win < 1080 ? 'right' : '' })
  if (get().win >= 1080 && !get().ui.right) layout({ right: true })
}
let toastTimer
export function toast(text, error = false) {
  clearTimeout(toastTimer)
  set({ toast: { text, error } })
  toastTimer = setTimeout(() => set({ toast: null }), error ? 6000 : 3100)
}
export function guard(job) {
  return Promise.resolve()
    .then(job)
    .catch((err) => {
      toast(err.message || String(err), true)
      return null
    })
}
const augment = (d) => ({
  ...d,
  tasks: d.projects.find((x) => x.id === d.id)?.tasks || [],
  byId: Object.fromEntries(d.assets.map((a) => [a.id, a]))
})
function panes(s = get()) {
  const pid = s.data.id
  return {
    groups: s.groupsByWorktree[pid].map((g) => ({ ...g, tabOrder: g.tabOrder.slice() })),
    tree: s.layoutByWorktree[pid],
    focus: s.activeGroupIdByWorktree[pid]
  }
}
function toOrca(pid, batch) {
  let { groups, tree, focus } = batch
  if (!groups.some((g) => g.id === focus)) focus = groups[0].id
  const tabs = groups.flatMap((g) =>
    g.tabOrder.map((key) => ({ id: key, groupId: g.id, worktreeId: pid }))
  )
  return {
    groupsByWorktree: { [pid]: groups },
    layoutByWorktree: { [pid]: tree },
    activeGroupIdByWorktree: { [pid]: focus },
    unifiedTabsByWorktree: { [pid]: tabs }
  }
}
function tidy(d, batch) {
  let { tree, focus } = batch
  const groups = [],
    seen = new Set()
  for (const raw of batch.groups || []) {
    const order = raw.tabOrder.filter((k) => {
      if (!validTab(d, k) || seen.has(k)) return false
      seen.add(k)
      return true
    })
    if (order.length)
      groups.push({
        ...raw,
        tabOrder: order,
        activeTabId: order.includes(raw.activeTabId) ? raw.activeTabId : order[0]
      })
    else if (tree) {
      if (focus === raw.id) focus = findSiblingGroupId(tree, raw.id)
      tree = removeGroupLayoutLeaf(tree, raw.id)
    }
  }
  if (!groups.length || !tree) {
    const tabs = [batch.openTask, 'graph', batch.firstAsset].filter((k) => k && validTab(d, k))
    const g = makeGroup(tabs)
    return { groups: [g], tree: leaf(g.id), focus: g.id }
  }
  return { tree, focus, groups }
}
function apply(batch, record = false) {
  const s = get(),
    next = toOrca(project(), tidy(s.data, batch))
  const selected = activeId({ ...s, ...next })
  let history = {}
  if (record && s.timeline[s.cursor] !== selected) {
    const timeline = [...s.timeline.slice(0, s.cursor + 1), selected].slice(-80)
    history = { timeline, cursor: timeline.length - 1 }
  }
  const ui = selected?.startsWith('t') ? { ...s.ui, lastTask: selected } : s.ui
  set({ ...next, ...history, ui })
  queueSave()
}
export function layout(values) {
  set((s) => ({ ui: { ...s.ui, ...values } }))
  queueSave()
}
let saveTimer,
  saving = Promise.resolve(),
  dirty = false,
  revision = 0
function queueSave() {
  clearTimeout(saveTimer)
  dirty = true
  saveTimer = setTimeout(() => flush(), 200)
}
function snapshot() {
  return { ...panes(), ...get().ui }
}
export function flush(leaving = false) {
  clearTimeout(saveTimer)
  if (!dirty || !project()) return saving
  const pid = project(),
    body = snapshot(),
    seq = ++revision
  dirty = false
  const save = () =>
    request(pid + '/layout', body, { keepalive: leaving && JSON.stringify(body).length < 18000 })
  const work = leaving ? save() : saving.then(save)
  saving = work.catch((e) => {
    if (project() === pid && seq === revision) {
      dirty = true
      toast('布局未保存。' + e.message, true)
    }
  })
  return saving
}
let projectEpoch = 0,
  snapshotEpoch = 0
export async function load(pid, tab) {
  const epoch = ++projectEpoch
  if (get().session) throw Error('请先结束当前项目的 SkyLive 会话。')
  await flush()
  if (pid) await request(pid + '/activate', {})
  const d = augment(await request('state' + (pid ? '?project=' + encodeURIComponent(pid) : '')))
  if (epoch !== projectEpoch) return
  if (d.orca) d.layout = { right: d.layout.right ?? true, rightWidth: d.layout.rightWidth || 315 }
  const next = toOrca(d.id, tidy(d, d.layout))
  const ui = { ...d.layout }
  for (const k of ['tree', 'groups', 'focus', 'openTask', 'firstAsset']) delete ui[k]
  const current = activeId({ ...next, data: d })
  set({
    ...next,
    data: d,
    ui: { ...uiDefaults, ...ui, lastTask: current?.startsWith('t') ? current : ui.lastTask },
    timeline: [current],
    cursor: 0,
    drawer: '',
    modal: null,
    side: { mode: 'assets' },
    sourcePath: null,
    error: null,
    editorRequest: null
  })
  document.title = d.name + ' · DataAgent'
  if (tab) openTab(tab)
}
export async function refresh(pid = project()) {
  const epoch = ++snapshotEpoch,
    projectAt = projectEpoch
  const d = augment(await request('state?project=' + encodeURIComponent(pid)))
  if (pid !== project() || projectAt !== projectEpoch || epoch !== snapshotEpoch) return false
  const next = toOrca(pid, tidy(d, panes()))
  const blocked = d.assets.some((a) => a.blocked && !get().data.byId[a.id]?.blocked)
  const sideState = get().side
  const missingProof = sideState.mode === 'proof' && !activeProof(d, sideState)
  set({
    data: d,
    ...next,
    ...(blocked || missingProof ? { side: { mode: 'assets' }, modal: null, sourcePath: null } : {})
  })
  return true
}
export async function mutate(url, body = {}) {
  const pid = project(),
    result = await pathApi(url, body)
  if (project() === pid) await refresh(pid)
  return result
}
export async function newProject(args) {
  if (get().session) throw Error('请先结束 SkyLive。')
  const { id } = await request('projects', args)
  await load(id)
}
export function focus(groupId) {
  const batch = panes()
  if (groupId && batch.focus !== groupId) {
    batch.focus = groupId
    apply(batch)
  }
}
export function activateTab(groupId, key, record = true) {
  const batch = panes(),
    g = batch.groups.find((g) => g.id === groupId)
  if (!g || !g.tabOrder.includes(key)) return
  g.activeTabId = key
  batch.focus = groupId
  apply(batch, record)
  if (record) set({ drawer: '' })
}
export function openTab(key, groupId, record = true) {
  if (!validTab(get().data, key)) {
    toast('该项目资料或任务不可用。', true)
    return
  }
  const batch = panes()
  const existing = batch.groups.find((g) => g.tabOrder.includes(key))
  if (existing) return activateTab(existing.id, key, record)
  const g = batch.groups.find((g) => g.id === (groupId || batch.focus)) || batch.groups[0]
  g.tabOrder.push(key)
  g.activeTabId = key
  batch.focus = g.id
  apply(batch, record)
  set({ drawer: '' })
}
export function go(step) {
  const s = get()
  let i = s.cursor + step
  while (i >= 0 && i < s.timeline.length) {
    const tab = s.timeline[i]
    if (validTab(s.data, tab) && tab !== activeId(s)) {
      set({ cursor: i })
      openTab(tab, null, false)
      return
    }
    i += step
  }
}
export function closeTabs(groupId, tab, how = 'one') {
  const batch = panes(),
    g = batch.groups.find((g) => g.id === groupId)
  if (!g) return
  const pins = get().ui.pins
  const ids =
    how === 'one'
      ? [tab]
      : how === 'others'
        ? g.tabOrder.filter((k) => k !== tab && !pins.includes(k))
        : directionalCloseIds(
            g.tabOrder,
            g.tabOrder.map((id) => ({ id, isPinned: pins.includes(id) })),
            tab,
            how
          )
  const active = g.tabOrder.indexOf(g.activeTabId)
  g.tabOrder = g.tabOrder.filter((k) => !ids.includes(k))
  if (ids.includes(g.activeTabId))
    g.activeTabId = g.tabOrder[Math.min(active, g.tabOrder.length - 1)]
  apply(batch, true)
}
export function moveTab(tab, { groupId, splitDirection, index }) {
  const batch = panes(),
    src = batch.groups.find((g) => g.tabOrder.includes(tab)),
    target = batch.groups.find((g) => g.id === groupId)
  if (!src || !target) return false
  if (splitDirection && src === target && src.tabOrder.length === 1) return false
  if (splitDirection && batch.groups.length >= 6) {
    toast('当前已打开 6 个分屏。')
    return false
  }
  const i = src.tabOrder.indexOf(tab)
  src.tabOrder.splice(i, 1)
  if (src.activeTabId === tab) src.activeTabId = src.tabOrder[Math.min(i, src.tabOrder.length - 1)]
  if (splitDirection) {
    const fresh = makeGroup([tab])
    const direction = ['left', 'right'].includes(splitDirection) ? 'horizontal' : 'vertical'
    const position = ['left', 'up'].includes(splitDirection) ? 'first' : 'second'
    batch.tree = replaceLeaf(
      batch.tree,
      target.id,
      buildSplitNode(target.id, fresh.id, direction, position)
    )
    batch.groups.push(fresh)
    batch.focus = fresh.id
  } else {
    target.tabOrder.splice(index ?? target.tabOrder.length, 0, tab)
    target.activeTabId = tab
    batch.focus = target.id
  }
  apply(batch, true)
  return true
}
export function split(groupId, tab, direction = 'right') {
  const g = get().groupsByWorktree[project()].find((g) => g.id === groupId)
  if (!g) return
  if (g.tabOrder.length === 1) {
    const choices = [
      'graph',
      ...get()
        .data.tasks.filter((t) => !t.archived)
        .map((t) => t.id),
      ...get()
        .data.assets.filter((a) => !a.blocked)
        .map((a) => a.id)
    ]
    const next = choices.find(
      (k) => !get().unifiedTabsByWorktree[project()].some((t) => t.id === k)
    )
    if (!next)
      return guard(async () => {
        const task = await newTask([], groupId)
        if (task) moveTab(task, { groupId, splitDirection: direction })
      })
    openTab(next, groupId)
    activateTab(groupId, tab)
  }
  return moveTab(tab, { groupId, splitDirection: direction })
}
export function merge() {
  const batch = panes()
  const one = makeGroup(
    batch.groups.flatMap((g) => g.tabOrder),
    activeId()
  )
  apply({ groups: [one], tree: leaf(one.id), focus: one.id })
}
export function setRatio(pid, path, ratio) {
  if (pid !== project()) return
  const batch = panes()
  batch.tree = updateSplitRatio(batch.tree, path ? path.split('.') : [], ratio)
  apply(batch)
}
export function orderTabs(pid, { groupId, tabOrder }) {
  if (pid !== project()) return false
  const batch = panes(),
    g = batch.groups.find((g) => g.id === groupId)
  if (!g || g.tabOrder.length !== tabOrder.length || g.tabOrder.some((k) => !tabOrder.includes(k)))
    return false
  g.tabOrder = tabOrder
  apply(batch)
  return true
}
export async function openNativeChat() {
  if (!get().data.orca) return newTask()
  const answer = await pathApi('orca-chat', {})
  if (answer.surface !== 'structured') toast('当前提供方已在 Orca 终端中打开。')
}
async function copyNativeReference(ids) {
  const assets = ids.map((id) => get().data.byId[id])
  if (assets.some((a) => !a || a.blocked)) throw Error('资料不可用，请检查授权。')
  const text = assets
    .map((a) => {
      const file = get().data.references?.[a.id]
      return (file ? '@' + file + ' ' : '') + '[DataAgent ' + a.id + ' v' + a.version + ']'
    })
    .join(' ')
  await navigator.clipboard.writeText(text)
  toast('已复制资料引用，粘贴到 Orca 对话中即可。')
}
export async function newTask(ids = [], groupId) {
  if (get().data.orca && ids.length) {
    await copyNativeReference(ids)
    return openNativeChat()
  }
  const pid = project(),
    { id } = await mutate('tasks')
  if (pid !== project()) return
  openTab(id, groupId)
  set({ modal: null, editorRequest: { task: id, ids, nonce: Date.now() } })
  return id
}
export function reference(asset) {
  if (get().data.orca && !get().session) return guard(() => copyNativeReference([asset]))
  const task = taskFor()
  if (!task) return guard(() => newTask([asset]))
  openTab(task.id)
  if (get().session?.task === task.id) set((s) => ({ session: { ...s.session, keyboard: true } }))
  set({
    editorRequest: { task: task.id, ids: [asset], nonce: Date.now() },
    modal: null,
    drawer: ''
  })
}
export function graph(answer = null) {
  openTab('graph')
  set({ sourcePath: answer })
}
export function activeProof(d, s, task) {
  if (s.mode !== 'proof') return
  const turn = (s.preview ? d.previews : d.turns).find((t) => t.id === s.turn)
  if (!turn || turn.answer?.kind !== 'analysis' || (task && turn.task !== task)) return
  return turn
}
export function focusedRequest(task) {
  const { data: d, side: s } = get()
  if (!activeProof(d, s, task)) return
  return { turn: s.turn, preview: !!s.preview, grouped: s.group !== undefined, group: s.group }
}
// Delta updates have their own subscriptions so the workspace and editor
// do not re-render for each token. The server owns the completed transcript.
export const useStreams = create(() => ({}))

export async function stopReply(pid, requestId) {
  return request(pid + '/conversation/' + encodeURIComponent(requestId) + '/cancel', {})
}

export async function send(task, question, extra = {}, onAccepted) {
  const { data, pending } = get()
  const pid = data.id
  if (pending[task]) return
  const versions = Object.fromEntries(data.assets.map((a) => [a.id, a.version]))
  const requestId = id()
  const body = {
    task,
    question,
    versions,
    focus: focusedRequest(task),
    mode: 'data', // explicit actions such as recalculation and condition edits
    ...extra,
    requestId
  }
  set((s) => ({
    pending: {
      ...s.pending,
      [task]: { requestId, question, versions: body.versions, mode: body.mode }
    }
  }))
  try {
    return await conversation(pid, body, {
      onStart() {
        set((s) => ({
          pending: { ...s.pending, [task]: { ...s.pending[task], started: true } }
        }))
      },
      onText(reply) {
        useStreams.setState({ [requestId]: reply })
      },
      onAccepted
    })
  } catch (error) {
    if (project() === pid) throw error
  } finally {
    try {
      if (project() === pid) await refresh(pid)
    } finally {
      useStreams.setState((s) => {
        const next = { ...s }
        delete next[requestId]
        return next
      }, true)
      set((s) => {
        const pending = { ...s.pending }
        delete pending[task]
        return { pending }
      })
    }
  }
}
export function toggleLeft() {
  if (get().win < 850) set({ drawer: get().drawer === 'left' ? '' : 'left' })
  else layout({ left: !get().ui.left })
}
export function toggleRight() {
  if (get().win < 1080) set({ drawer: get().drawer === 'right' ? '' : 'right' })
  else layout({ right: !get().ui.right })
}
window.addEventListener('resize', () => set({ win: innerWidth, drawer: '' }))
window.addEventListener('pagehide', () => flush(true))
