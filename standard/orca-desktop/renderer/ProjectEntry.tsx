import { useState, type FormEvent } from 'react'
import { Database, Plus } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { appStoreActions } from '@/store/actions'
import { useAppStore } from '@/store/index'
import { useAppStoreKey } from '@/store/use-app-store-keys'
import { useActiveWorktree } from '@/store/workspaces/selection/use-selected-worktree'
import { getRepoMainWorktreeId } from '../../../shared/worktree/id'
import { bridge, friendlyError } from './bridge'

export async function openProjectData(worktreeId: string) {
  const filePath = await bridge().open(worktreeId)
  if (useAppStore.getState().activeWorktreeId !== worktreeId) {
    return
  }
  await appStoreActions.openFile({
    filePath,
    relativePath: '项目数据',
    worktreeId,
    language: 'plaintext',
    mode: 'edit',
    readOnly: true,
    runtimeEnvironmentId: null
  })
}

export function ProjectEntry() {
  const current = useActiveWorktree()
  const active = useAppStoreKey(
    'activeFileId',
    (id) => !!id && /\/DataProjects\/[0-9a-f]{32}\/项目数据$/.test(id)
  )
  const [dialog, setDialog] = useState(false)
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!window.projectData) {
    return null
  }
  const create = () => {
    setError('')
    setName('')
    setDialog(true)
  }
  const remote = !!(
    current?.runtimeOwnerEnvironmentId ||
    (current?.hostId && current.hostId !== 'local')
  )
  const open = async () => {
    if (!current) {
      return create()
    }
    if (remote) {
      toast.message('当前工作区在远端。请切换到本机项目或新建一个数据项目。')
      return
    }
    try {
      await openProjectData(current.id)
    } catch (err) {
      toast.error(friendlyError(err))
    }
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim() || busy) {
      return
    }
    setBusy(true)
    setError('')
    try {
      const path = await bridge().create(name)
      const repo = await appStoreActions.addNonGitFolder(path, {
        runtimeEnvironmentId: null,
        displayName: name.trim()
      })
      if (!repo) {
        throw new Error('项目未能打开，请重试。')
      }
      setDialog(false)
      await openProjectData(getRepoMainWorktreeId(repo))
    } catch (err) {
      setError(friendlyError(err))
      toast.error(friendlyError(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="group/data flex items-center gap-0.5">
        <button
          type="button"
          data-testid="project-data"
          onClick={() => void open()}
          className={`flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] font-medium tracking-tight text-worktree-sidebar-foreground/80 transition-colors hover:bg-worktree-sidebar-foreground/8 ${
            active ? 'bg-worktree-sidebar-foreground/10' : ''
          }`}
        >
          <Database
            className="size-4 shrink-0 text-worktree-sidebar-foreground/60"
            strokeWidth={1.75}
          />
          <span className="truncate">{current ? '项目数据' : '新建数据项目'}</span>
        </button>
        {current && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label="新建数据项目"
                onClick={create}
                className="rounded-md p-1.5 text-worktree-sidebar-foreground/60 hover:bg-worktree-sidebar-foreground/8 hover:text-worktree-sidebar-foreground"
              >
                <Plus className="size-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>新建数据项目</TooltipContent>
          </Tooltip>
        )}
      </div>
      <Dialog
        open={dialog}
        onOpenChange={(next) => {
          if (!busy) {
            setDialog(next)
          }
        }}
      >
        <DialogContent className="sm:max-w-sm">
          <form onSubmit={submit} className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>新建数据项目</DialogTitle>
              <DialogDescription>
                创建本机项目后，可以导入资料、用 FDE 探查数据，或直接开始对话。
              </DialogDescription>
            </DialogHeader>
            <Input
              aria-label="项目名称"
              placeholder="项目名称"
              autoFocus
              maxLength={64}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                disabled={busy}
                onClick={() => setDialog(false)}
              >
                取消
              </Button>
              <Button type="submit" disabled={!name.trim() || busy}>
                {busy ? '正在创建…' : '创建项目'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}
