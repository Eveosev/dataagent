import { createNonSecureContextUuid } from '../../../shared/identifiers/non-secure-context-uuid'
import { useEffect, useRef, useState } from 'react'
import { referenceDraft } from './references'
import { Button } from '@/components/ui/button'
import { useAppStore } from '@/store/index'
import { useAppStoreEntry } from '@/store/use-app-store-keys'
import { activateStructuredAgentSessionTab } from '@/lib/agent-session/structured-agent-session-tab-activation'
import { useRepoById } from '@/store/repos/use-repository-catalog'
import { getRepoIdFromWorktreeId } from '../../../shared/worktree/id'
import { bridge, friendlyError, type EditorAccess } from './bridge'

function hostTheme() {
  const root = document.documentElement
  const styles = getComputedStyle(root)
  const keys = [
    'background',
    'foreground',
    'card',
    'popover',
    'muted',
    'muted-foreground',
    'accent',
    'accent-foreground',
    'border',
    'input',
    'sidebar',
    'sidebar-border',
    'primary',
    'primary-foreground'
  ]
  const tokens = Object.fromEntries(
    keys.map((k) => [`--${k}`, styles.getPropertyValue(`--${k}`).trim()])
  )
  return { dark: root.classList.contains('dark'), tokens }
}

async function newNativeChat(id: string, picks: unknown = []) {
  const [
    { resolveTerminalAgentTabShortcut },
    { launchAgentInNewTabWithOutcome },
    { captureAgentTabLaunchContext },
    { readDetectedAgentsForWorktree },
    { readAgentLaunchPreferencesForWorktree }
  ] = await Promise.all([
    import('@/components/terminal/keyboard-shortcuts/terminal-agent-tab-shortcut'),
    import('@/lib/agent-session/launch/new-tab/launch-agent-in-new-tab'),
    import('@/lib/agent-session/launch/pane/agent-tab-launch-context'),
    import('@/lib/agent-session/launch/inventory/agent-detection-target-inventory'),
    import('@/runtime/agent-launch-settings/use-host-agent-launch-preferences')
  ])
  const local = () => useAppStore.getState().activeWorktreeId === id
  if (!local()) {
    throw new Error('请回到原项目再新建对话。')
  }
  const refs = Array.isArray(picks) && picks.length ? await bridge().references(id) : []
  const prompt = referenceDraft(picks, refs)
  const target = resolveTerminalAgentTabShortcut({
    activeWorktreeId: id,
    keybindings: {},
    matchShortcut: (action) => action === 'tab.newAgent'
  })
  const fallback = target.agent ?? (await target.pendingAgent)
  if (!local()) {
    throw new Error('已切换项目，请回到原项目再新建对话。')
  }
  const state = useAppStore.getState()
  const prefs = readAgentLaunchPreferencesForWorktree(state, id)
  const installed = readDetectedAgentsForWorktree(state, id)
  const agent =
    !prefs.defaultTuiAgent &&
    installed?.includes('codex') &&
    !prefs.disabledTuiAgents?.includes('codex')
      ? 'codex'
      : fallback
  if (!agent) {
    throw new Error('未检测到对话提供方，请在设置中选择可用的智能体。')
  }
  const context = captureAgentTabLaunchContext(id)
  const result = launchAgentInNewTabWithOutcome({
    requestId: createNonSecureContextUuid(),
    ...context,
    worktreeId: id,
    agent,
    requestedSurface: 'chat',
    prompt,
    promptDelivery: 'draft',
    beforeSurfaceOpen: (surface) => surface.kind !== 'local-terminal' && local(),
    launchSource: 'shortcut'
  })
  if (!result || 'refused' in result || result.surface.kind === 'local-terminal') {
    throw new Error('当前智能体无法打开对话，请在新标签菜单里选择支持对话的智能体。')
  }
  return { surface: 'structured' }
}

type Props = { worktreeId: string; file: string; visible: boolean }
export default function DataEditor({ worktreeId, file, visible }: Props) {
  const tabs = useAppStoreEntry('unifiedTabsByWorktree', visible ? worktreeId : null)
  const ownerName = useRepoById(getRepoIdFromWorktreeId(worktreeId))?.displayName
  const frame = useRef<HTMLIFrameElement>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const [origin, setOrigin] = useState('')
  const attached = useRef('')
  const shown = useRef(visible)
  shown.current = visible
  useEffect(() => {
    const client = createNonSecureContextUuid()
    let stale = false
    let service: EditorAccess | undefined
    let timer: number | undefined
    const post = (payload: object) => {
      if (!stale && service) {
        frame.current?.contentWindow?.postMessage(
          { channel: 'dataagent', ...payload },
          service.origin
        )
      }
    }
    const receive = (event: MessageEvent) => {
      if (
        !service ||
        stale ||
        event.source !== frame.current?.contentWindow ||
        event.origin !== service.origin ||
        event.data?.channel !== 'dataagent'
      ) {
        return
      }
      const { kind, call } = event.data
      if (kind === 'ready') {
        post({ kind: 'initialize', key: service.capability, ...hostTheme() })
      } else if (kind === 'loaded') {
        clearTimeout(timer)
        setLoading(false)
        post({ kind: 'visibility', visible: shown.current })
      } else if (
        kind === 'shortcut' &&
        shown.current &&
        document.activeElement === frame.current &&
        useAppStore.getState().activeWorktreeId === worktreeId
      ) {
        const { code, shifted, alt } = event.data
        if (
          typeof code !== 'string' ||
          !/^(Tab|BracketLeft|BracketRight|Digit[1-9]|Key[BTWPJ])$/.test(code)
        ) {
          return
        }
        const key = code.startsWith('Key')
          ? code.slice(3).toLowerCase()
          : code.startsWith('Digit')
            ? code.slice(5)
            : code === 'BracketLeft'
              ? '['
              : code === 'BracketRight'
                ? ']'
                : 'Tab'
        const args = {
          code,
          key,
          metaKey: code !== 'Tab',
          ctrlKey: code === 'Tab',
          shiftKey: shifted === true,
          altKey: alt === true,
          bubbles: true,
          cancelable: true
        }
        document.body.dispatchEvent(new KeyboardEvent('keydown', args))
        document.body.dispatchEvent(new KeyboardEvent('keyup', args))
        if (code === 'Tab') {
          document.body.dispatchEvent(
            new KeyboardEvent('keyup', {
              ...args,
              code: 'ControlLeft',
              key: 'Control',
              ctrlKey: false
            })
          )
        }
      } else if (
        kind === 'resume' &&
        Number.isInteger(call) &&
        typeof event.data.picks === 'string'
      ) {
        // Native ownership revalidates both the workspace and the tab at activation time.
        const ok =
          shown.current &&
          useAppStore.getState().activeWorktreeId === worktreeId &&
          activateStructuredAgentSessionTab({ worktreeId, tabId: event.data.picks })
        post({
          kind: 'response',
          call,
          ...(ok ? { result: true } : { error: '对话已关闭，请在工作区重新打开。' })
        })
      } else if (Number.isInteger(call) && (kind === 'chat' || kind === 'registry')) {
        const active = shown.current && useAppStore.getState().activeWorktreeId === worktreeId
        if (!active) {
          post({ kind: 'response', call, error: '请先回到当前项目。' })
          return
        }
        const run =
          kind === 'registry'
            ? bridge().registry(worktreeId, file, client)
            : newNativeChat(worktreeId, event.data.picks)
        void run.then(
          (result) => post({ kind: 'response', call, result }),
          (err) => post({ kind: 'response', call, error: friendlyError(err) })
        )
      }
    }
    const unsubscribe = bridge().onDisconnect((owner) => {
      if (owner === client && !stale) {
        clearTimeout(timer)
        setError('本机分析服务已断开。已保存的项目资料仍在，重新连接后可继续分析。')
      }
    })
    const detach = () => {
      void bridge()
        .detach(worktreeId, file, client)
        .catch(() => {})
    }
    const theme = new MutationObserver(() => post({ kind: 'theme', ...hostTheme() }))
    theme.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['style', 'class', 'data-theme']
    })
    window.addEventListener('message', receive)
    setError('')
    setLoading(true)
    setOrigin('')
    void bridge()
      .attach(worktreeId, file, client)
      .then(
        (info) => {
          if (stale) {
            return detach()
          }
          service = info
          attached.current = client
          timer = window.setTimeout(
            () => setError('资料视图没有响应。请重试，其他标签可以继续使用。'),
            25000
          )
          setOrigin(info.origin)
        },
        (err) => {
          if (!stale) {
            setError(friendlyError(err))
          }
        }
      )
    return () => {
      post({ kind: 'visibility', visible: false })
      stale = true
      attached.current = ''
      theme.disconnect()
      unsubscribe()
      clearTimeout(timer)
      window.removeEventListener('message', receive)
      if (service) {
        detach()
      }
    }
  }, [worktreeId, file, attempt])

  useEffect(() => {
    if (origin && attached.current) {
      void bridge()
        .visibility(worktreeId, file, attached.current, visible)
        .catch(() => {})
      frame.current?.contentWindow?.postMessage(
        { channel: 'dataagent', kind: 'visibility', visible },
        origin
      )
    }
  }, [origin, visible, worktreeId, file])

  useEffect(() => {
    if (!loading && ownerName && origin && visible) {
      frame.current?.contentWindow?.postMessage(
        { channel: 'dataagent', kind: 'label', name: ownerName },
        origin
      )
    }
  }, [origin, visible, ownerName, loading])

  useEffect(() => {
    if (!visible || loading || !origin) {
      return
    }
    // Keep draft text, transcripts, provider settings and other workspaces out of the child.
    const chats = (tabs ?? [])
      .filter((tab) => tab.contentType === 'agent-session')
      .map((tab) => ({
        id: tab.id,
        name: tab.customLabel || tab.generatedLabel || tab.label || '新对话',
        provider: tab.agentSessionAgent,
        created: tab.createdAt
      }))
    frame.current?.contentWindow?.postMessage(
      { channel: 'dataagent', kind: 'chats', chats },
      origin
    )
  }, [origin, visible, loading, tabs])

  return (
    <div className="relative flex min-w-0 flex-1 overflow-hidden bg-background">
      {origin && !error && (
        <iframe
          data-project-data="true"
          ref={frame}
          src={`${origin}/`}
          title="DataAgent 项目数据"
          key={attempt}
          referrerPolicy="no-referrer"
          sandbox="allow-scripts allow-same-origin allow-downloads allow-forms"
          allow="microphone; camera; display-capture; clipboard-write; autoplay"
          className="absolute inset-0 h-full w-full border-none"
        />
      )}
      {(error || loading) && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-background text-sm text-muted-foreground">
          <div role={error ? 'alert' : 'status'}>{error || '正在打开项目资料…'}</div>
          {error && (
            <Button variant="outline" onClick={() => retry((v) => v + 1)}>
              重新连接
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
