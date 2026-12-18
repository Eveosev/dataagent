import { lazy, Suspense, useEffect, useState } from 'react'
import { useAppStoreEntry, useAppStoreKeyWhen } from '@/store/use-app-store-keys'
import { firstOpenFileById } from '@/store/slices/editor/tabs/workspace-editor-files'
import { PaneCard } from '@/components/tab-group/panel/PaneCard'

const DataEditor = lazy(() => import('./DataEditor'))
export const isDataPath = (path?: string | null) =>
  !!path && /\/DataProjects\/[0-9a-f]{32}\/项目数据$/.test(path)

/** Normal tabs stay on their native render paths. Keep one data view per pane while its
 * tab exists so a tab switch does not discard a file picker, graph position or filter. */
export function useDataTab(worktree: string, group: string) {
  const tabs = useAppStoreEntry('unifiedTabsByWorktree', window.projectData ? worktree : null)
  const hasEditors = tabs?.some((tab) => tab.groupId === group && tab.contentType === 'editor')
  return useAppStoreKeyWhen(
    !!hasEditors,
    'openFiles',
    (files) => {
      for (const tab of tabs ?? []) {
        if (tab.groupId !== group || tab.contentType !== 'editor') {
          continue
        }
        const file = firstOpenFileById(files, tab.entityId)
        if (file && isDataPath(file.filePath)) {
          return file
        }
      }
      return null
    },
    null
  )
}

type Props = { worktreeId: string; file: string; visible: boolean }
export function DataTab({ worktreeId, file, visible }: Props) {
  const [opened, setOpened] = useState(visible)
  useEffect(() => {
    if (visible) {
      setOpened(true)
    }
  }, [visible])
  if (!visible && !opened) {
    return null
  }
  return (
    <div
      className={`absolute inset-0 flex min-h-0 min-w-0${visible ? '' : ' invisible pointer-events-none'}`}
      inert={!visible}
      aria-hidden={!visible}
    >
      <PaneCard surfaceClassName="bg-editor-surface">
        <Suspense
          fallback={<div className="m-auto text-sm text-muted-foreground">正在打开项目资料…</div>}
        >
          <DataEditor worktreeId={worktreeId} file={file} visible={visible} />
        </Suspense>
      </PaneCard>
    </div>
  )
}
