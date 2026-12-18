import { get, layout, flush } from '../store'

// A stable object per task lets the upstream editor hold its selection in a WeakMap.
const emptyDrafts = new Map(),
  listeners = new Map()
export const nativeChatDraftPositions = new WeakMap()
export const ephemeralDrafts = new Map()
export const isNativeChatEditDraft = (scope) => scope.startsWith('edit:')
export const currentDraftScope = (scope) => scope
export function readNativeChatComposerDraft(scope) {
  const saved = get().ui.drafts[scope]
  if (saved) return saved
  if (!emptyDrafts.has(scope)) emptyDrafts.set(scope, { text: '' })
  return emptyDrafts.get(scope)
}
export function readNativeChatDraftSnapshot(scope, value) {
  const draft = readNativeChatComposerDraft(scope)
  return draft.text === value ? draft : null
}
export function subscribeToNativeChatComposerDraft(scope, fn) {
  if (!listeners.has(scope)) listeners.set(scope, new Set())
  listeners.get(scope).add(fn)
  return () => {
    const list = listeners.get(scope)
    list?.delete(fn)
    if (!list?.size) listeners.delete(scope)
  }
}
export function notifyScope(scope) {
  for (const fn of listeners.get(scope) ?? []) fn()
}
export function updateNativeChatComposerDraft(scope, changes) {
  if (!scope.startsWith(get().data.id + '-')) return
  const prior = readNativeChatComposerDraft(scope)
  const next = typeof changes === 'function' ? changes(prior) : { ...prior, ...changes }
  const drafts = { ...get().ui.drafts }
  if (!next?.text) delete drafts[scope]
  else {
    const versions = {}
    for (const [, id] of next.text.matchAll(/⟪(\w+)⟫/g)) {
      versions[id] = prior.versions?.[id] ?? get().data.byId[id]?.version
    }
    drafts[scope] = { ...next, versions }
  }
  layout({ drafts })
  notifyScope(scope)
}
export function writeNativeChatDraftDocument(scope, text, document, pastedTextFiles) {
  updateNativeChatComposerDraft(scope, { text, document, pastedTextFiles })
}
export const hasUnsavedNativeChatComposerDraftChange = (scope) => !!get().ui.drafts[scope]
export function noteComposerLeavingWithDraft() {
  void flush()
}
