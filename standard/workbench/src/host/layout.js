import { moveTab, orderTabs, setRatio, project, flush } from '../store'

export const appStoreActions = {
  dropUnifiedTab: moveTab,
  setTabGroupSplitRatio: setRatio,
  recordFeatureInteraction(name) {
    performance.mark('workspace:' + name)
  }
}
export const setGroupRatioThroughLayoutOwner = setRatio
export const reorderTabInGroup = orderTabs
export function dropTabThroughLayoutOwner(pid, { tabId, direction, groupId }) {
  return pid === project() && moveTab(tabId, { groupId, splitDirection: direction })
}
export const displayedTabOrder = (order, visible) => [
  ...new Set([...order, ...visible.map((t) => t.id)])
]
export function moveTabToGroup({ worktreeId, unifiedTabId, groupId, index }, drop) {
  return worktreeId === project() && drop(unifiedTabId, { groupId, index })
}
export const mirrorWebRuntimeTabMove = () => flush()
