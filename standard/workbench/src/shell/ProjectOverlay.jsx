import { AudioLines, ArrowUpRight } from 'lucide-react'
import { useAppStore, openTab } from '../store'

// The workspace-level slot outlives tab switches, so an ongoing SkyLive call can be recovered.
export function BotHomeChat({ workspaceId }) {
  const session = useAppStore((s) => s.session),
    visible = useAppStore((s) =>
      s.groupsByWorktree[workspaceId]?.some((g) => g.activeTabId === s.session?.task)
    )
  if (!session || visible) return null
  return (
    <button className="live-recover" onClick={() => openTab(session.task)}>
      <AudioLines size={17} />
      SkyLive · 返回对话
      <ArrowUpRight size={14} />
    </button>
  )
}
export const TeammateViewingRow = () => null
