import {
  app,
  BrowserWindow,
  desktopCapturer,
  dialog,
  ipcMain,
  type IpcMainInvokeEvent,
  type MediaAccessPermissionRequest,
  type WebContents
} from 'electron'
import { existsSync } from 'node:fs'
import { createHmac } from 'node:crypto'
import { isFullTrustWindowSender } from '../window/app-window-registry'
import type { Store } from '../persistence/loading-store/store'
import { getRepoIdFromWorktreeId } from '../../shared/worktree/id'
import { parseWorkspaceKey } from '../../shared/workspace/identity/workspace-scope'
import {
  createFolder,
  ownedContext,
  prepareProject,
  projectLocation,
  relativeReferences
} from './project'
import { canPickWindow } from './capture'
import { runnerFor, type Runner } from './service'

const foreground = new Set<string>()
const frames = new Map<string, Runner>()
const CHANNEL = 'dataagent:project'
const hidden = process.env.ORCA_BACKGROUND_LAUNCH === '1'

export function allowDataWindowPicker(
  sender: WebContents,
  request: MediaAccessPermissionRequest
): boolean {
  if (
    hidden ||
    sender.isDestroyed() ||
    !isFullTrustWindowSender(sender) ||
    !BrowserWindow.fromWebContents(sender)?.isVisible()
  ) {
    return false
  }
  return Array.from(frames.entries()).some(([key, r]) =>
    canPickWindow(sender.id, request, {
      id: Number(key.split(':')[0]),
      visible: foreground.has(key),
      origin: r.hello.origin
    })
  )
}

function release(key: string): void {
  foreground.delete(key)
  const old = frames.get(key)
  frames.delete(key)
  if (old) {
    old.owners.delete(key)
    old.touch()
  }
}

function requireOwner(event: IpcMainInvokeEvent): BrowserWindow {
  const window = BrowserWindow.fromWebContents(event.sender)
  if (
    !window ||
    event.senderFrame !== event.sender.mainFrame ||
    !isFullTrustWindowSender(event.sender)
  ) {
    throw new Error('请从 DataAgent 的本机窗口打开项目。')
  }
  return window
}

export function registerDataAgent(mainWindow: BrowserWindow, store: Store): void {
  const prefix = `${String(mainWindow.webContents.id)}:`
  const releaseAll = () => {
    for (const key of frames.keys()) {
      if (key.startsWith(prefix)) {
        release(key)
      }
    }
  }
  mainWindow.webContents.on('did-navigate', releaseAll)
  mainWindow.once('closed', releaseAll)

  ipcMain.removeHandler(CHANNEL)
  ipcMain.handle(
    CHANNEL,
    async (event, action: string, worktree: string, file: string, client: string) => {
      const window = requireOwner(event)
      if (
        typeof worktree !== 'string' ||
        !worktree.length ||
        typeof client !== 'string' ||
        !/^[a-z0-9-]{1,80}$/i.test(client)
      ) {
        throw new Error('工作区标识无效。')
      }
      const key = `${String(event.sender.id)}:${client}`
      if (action === 'detach') {
        release(key)
        return
      }
      if (action === 'show' || action === 'hide') {
        if (action === 'show' && frames.has(key)) {
          foreground.add(key)
        } else {
          foreground.delete(key)
        }
        return
      }
      if (action === 'create') {
        return createFolder(app.getPath('userData'), worktree)
      }
      const scope = parseWorkspaceKey(worktree)
      const owner =
        scope?.type === 'folder'
          ? store.getFolderWorkspace(scope.folderWorkspaceId)
          : store.getRepo(getRepoIdFromWorktreeId(worktree))
      const project = projectLocation(app.getPath('userData'), owner)
      if (action === 'open') {
        prepareProject(project)
        return project.file
      }
      if (action === 'references') {
        if (!existsSync(project.file)) {
          return []
        }
        prepareProject(project)
        return relativeReferences(project, await (await runnerFor(project)).references())
      }
      if (!ownedContext(project, file)) {
        throw new Error('该标签与当前项目不匹配。')
      }
      prepareProject(project)
      if (action === 'attach') {
        const service = await runnerFor(project)
        if (window.isDestroyed() || !isFullTrustWindowSender(event.sender)) {
          throw new Error('窗口已关闭。')
        }
        release(key)
        frames.set(key, service)
        service.owners.set(key, () => {
          if (frames.get(key) !== service) {
            return
          }
          foreground.delete(key)
          frames.delete(key)
          if (
            !window.isDestroyed() &&
            !event.sender.isDestroyed() &&
            isFullTrustWindowSender(event.sender)
          ) {
            event.sender.send('dataagent:disconnect', client)
          }
        })
        service.touch()
        const { key: capability, origin, pid } = service.hello
        return { origin, capability, pid }
      }
      if (action === 'registry' && !hidden) {
        const current = frames.get(key)
        if (!current || !foreground.has(key) || current !== (await runnerFor(project))) {
          throw new Error('请重新打开项目。')
        }
        const selected = await dialog.showOpenDialog(window, {
          title: '连接已授权的 FDE 项目',
          properties: ['openDirectory'],
          buttonLabel: '连接此项目'
        })
        const location = selected.filePaths[0]
        if (selected.canceled || !location || !foreground.has(key) || frames.get(key) !== current) {
          return null
        }
        const { pid, signingKey } = current.hello
        const signature = createHmac('sha256', signingKey)
          .update(`${pid}\0${location}`)
          .digest('hex')
        return { location, signature }
      }
      throw new Error('此操作需要在前台的本机项目中进行。')
    }
  )

  // Scope screen capture to a visible, user-initiated SkyLive frame.
  // The main session's existing camera/microphone and plugin policies still apply.
  mainWindow.webContents.session.setDisplayMediaRequestHandler(async (request, done) => {
    const frame = request.frame
    const owner =
      frame &&
      BrowserWindow.getAllWindows().find(
        (w) => !w.isDestroyed() && w.webContents.mainFrame === frame.parent && w.isVisible()
      )
    if (
      !frame ||
      !owner ||
      !request.userGesture ||
      !request.videoRequested ||
      request.audioRequested
    ) {
      done(null)
      return
    }
    const allowed = () =>
      !frame.isDestroyed() &&
      !owner.isDestroyed() &&
      frame.parent === owner.webContents.mainFrame &&
      allowDataWindowPicker(owner.webContents, {
        isMainFrame: false,
        mediaTypes: ['video'],
        requestingUrl: frame.url,
        securityOrigin: request.securityOrigin
      })
    try {
      if (!allowed()) {
        return done(null)
      }
      const windows = (
        await desktopCapturer.getSources({
          types: ['window'],
          thumbnailSize: { width: 0, height: 0 }
        })
      )
        .filter((item) => item.name)
        .slice(0, 12)
      if (!windows.length || !allowed()) {
        return done(null)
      }
      const choice = await dialog.showMessageBox(owner, {
        message: '选择要与 SkyLive 共享的窗口',
        detail: '对方会看到该窗口内的可见内容。',
        buttons: ['取消', ...windows.map((w) => w.name)],
        defaultId: 0,
        cancelId: 0,
        noLink: true
      })
      if (!choice.response || !allowed()) {
        return done(null)
      }
      done({ video: windows[choice.response - 1] })
    } catch {
      done(null)
    }
  })
}
