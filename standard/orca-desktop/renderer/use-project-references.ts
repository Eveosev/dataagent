import { useEffect, useState } from 'react'
import type { ProjectReference } from './references'
import { bridge } from './bridge'

const EMPTY: ProjectReference[] = []

/** Fetch once per opened @ picker. A late reply can never cross into another project. */
export function useProjectReferences(worktree: string | null | undefined, enabled: boolean) {
  const [snapshot, setSnapshot] = useState<{ owner: string; data: ProjectReference[] }>()
  useEffect(() => {
    setSnapshot(undefined)
    if (!worktree || !enabled || !window.projectData) {
      return
    }
    let stale = false
    void bridge()
      .references(worktree)
      .then(
        (data) => {
          if (!stale) {
            setSnapshot({ owner: worktree, data })
          }
        },
        () => {
          /* Do not take down native file completion when the local service is unavailable. */
        }
      )
    return () => {
      stale = true
    }
  }, [worktree, enabled])
  return enabled && snapshot && snapshot.owner === worktree ? snapshot.data : EMPTY
}
