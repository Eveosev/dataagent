// The renderer has no Node.js access. A private loopback instance owns all project data.
const {
  app,
  BrowserWindow,
  Menu,
  dialog,
  shell,
  ipcMain,
  nativeTheme,
  desktopCapturer
} = require('electron')
const path = require('node:path')
const { createHmac } = require('node:crypto')
const fs = require('node:fs')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const { once } = require('node:events')
const { setTimeout: delay } = require('node:timers/promises')

app.setName('DataAgent')
const mac = process.platform === 'darwin'
const test = process.env.DATAAGENT_DESKTOP_SELF_TEST
const hidden = !!test || process.env.ORCA_BACKGROUND_LAUNCH === '1'
const service = app.isPackaged
  ? path.join(process.resourcesPath, 'service')
  : path.resolve(__dirname, '../..')
const stateDir = path.join(app.getPath('appData'), 'DataAgent Workbench')
if (test) {
  fs.mkdirSync(test, { recursive: true })
  process.env.DATAAGENT_WORKBENCH_HOME = path.join(test, 'projects')
}
const profile = path.join(process.env.DATAAGENT_WORKBENCH_HOME || stateDir, 'Desktop')
fs.mkdirSync(profile, { recursive: true, mode: 0o700 })
app.setPath('userData', profile)
if (hidden && mac) app.dock.hide()
app.commandLine.appendSwitch('disable-background-networking')
app.commandLine.appendSwitch('disable-component-update')

let win,
  child,
  closing = false,
  origin = ''
function report(message) {
  if (!hidden) dialog.showErrorBox('DataAgent', message)
  else process.stderr.write(message + '\n')
}
function fail(error) {
  if (closing) return
  report((error instanceof Error ? error.message : String(error)).replace(/\/enter\?key=\S+/g, '/'))
  shutdown(1)
}
function launchServer() {
  const bundled = app.isPackaged
  const python = bundled
    ? path.join(service, 'runtime/python/bin/python3.12')
    : path.join(service, '.venv/bin/python')
  if (!fs.existsSync(python))
    throw Error('本机服务缺少 Python 运行环境，请在源码目录运行 ./start。')
  const args = bundled
    ? [
        '-IBu',
        '-c',
        `import sys,runpy;sys.path[:0]=['.','runtime/site'];runpy.run_module("workbench",run_name="__main__")`
      ]
    : ['-Bu', '-m', 'workbench']
  const env = { ...process.env, PYTHONDONTWRITEBYTECODE: '1' }
  for (const key of [
    'PYTHONPATH',
    'PYTHONHOME',
    'ELECTRON_RUN_AS_NODE',
    'NODE_OPTIONS',
    'NODE_PATH'
  ])
    delete env[key]
  if (bundled) env.DATAAGENT_MINT_HOST = path.join(service, 'bin/mint-host')
  child = spawn(python, [...args, '--desktop'], {
    cwd: service,
    env,
    stdio: ['pipe', 'pipe', 'pipe']
  })
  child.stdin.on('error', () => {})
  child.stderr.on('data', (d) => {
    if (!bundled || test) process.stderr.write(d)
  })
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(Error('本机服务启动超时，请检查运行环境。')), 20000)
    const reader = createInterface({ input: child.stdout })
    child.on('error', () => reject(Error('本机服务启动失败，请检查安装。')))
    child.once('exit', () => {
      clearTimeout(timeout)
      if (!closing)
        fail('本机服务已退出。请检查项目目录、剩余磁盘空间和 FDE 配置，再重新打开 DataAgent。')
    })
    reader.on('line', (line) => {
      if (!/^http:\/\/127\.0\.0\.1:\d+\/enter\?key=[A-Za-z0-9_-]+$/.test(line)) return
      clearTimeout(timeout)
      origin = new URL(line).origin
      resolve(line)
    })
  })
}
function trusted(url) {
  try {
    return new URL(url).origin === origin
  } catch {
    return false
  }
}
function isolate(contents) {
  const partition = contents.session
  contents.setWindowOpenHandler(() => ({ action: 'deny' }))
  contents.on('will-navigate', (e, url) => {
    if (url !== origin + '/') e.preventDefault()
  })
  contents.on('will-attach-webview', (e) => e.preventDefault())
  partition.webRequest.onBeforeRequest((details, done) => {
    const { url } = details
    const local =
      url.startsWith(origin + '/') ||
      url.startsWith(origin.replace('http:', 'ws:') + '/api/') ||
      url.startsWith('blob:' + origin + '/') ||
      url.startsWith('data:') ||
      url === 'about:blank'
    done({ cancel: !local })
  })
  partition.setPermissionCheckHandler((source, permission, remoteOrigin) => {
    return !hidden && source === contents && permission === 'media' && trusted(remoteOrigin)
  })
  partition.setPermissionRequestHandler((source, permission, done, details) => {
    const devices = details.mediaTypes || []
    done(
      !hidden &&
        source === contents &&
        permission === 'media' &&
        trusted(source.getURL()) &&
        devices.length > 0 &&
        devices.every((k) => k === 'video' || k === 'audio')
    )
  })
  // A user gesture and an explicit picker selection are required even on systems with no native picker.
  partition.setDisplayMediaRequestHandler(
    async (request, done) => {
      if (
        hidden ||
        !request.userGesture ||
        !request.videoRequested ||
        request.frame !== contents.mainFrame ||
        !trusted(request.securityOrigin)
      ) {
        done({})
        return
      }
      try {
        const windows = (
          await desktopCapturer.getSources({
            types: ['window'],
            thumbnailSize: { width: 0, height: 0 }
          })
        )
          .filter((s) => s.name)
          .slice(0, 12)
        if (!windows.length) {
          done({})
          return
        }
        const { response } = await dialog.showMessageBox(win, {
          type: 'question',
          message: '选择要分享的窗口',
          detail: 'SkyLive 将看到该窗口的全部可见内容。',
          buttons: ['取消', ...windows.map((s) => s.name)],
          defaultId: 0,
          cancelId: 0,
          noLink: true
        })
        done(response > 0 ? { video: windows[response - 1] } : {})
      } catch {
        done({})
      }
    },
    { useSystemPicker: !hidden }
  )
}
// Authorize only a user-selected directory and only for the requesting project. The renderer
// does not receive the loopback secret and cannot ask the server to inspect arbitrary paths.
function bindPicker(entry) {
  const secret = new URL(entry).searchParams.get('key')
  ipcMain.handle('workbench:choose-registry', async (event, pid) => {
    if (
      hidden ||
      !win ||
      event.sender !== win.webContents ||
      event.senderFrame !== win.webContents.mainFrame ||
      !trusted(event.senderFrame.url) ||
      !/^p[a-f0-9]{24}$/.test(pid)
    )
      return null
    const selection = await dialog.showOpenDialog(win, {
      title: '选择本机 FDE 项目',
      buttonLabel: '连接到当前项目',
      message: '请选择已有 .fde 登记的目录。只能探查该目录已授权的来源。',
      properties: ['openDirectory', 'dontAddToRecent']
    })
    if (selection.canceled || selection.filePaths.length !== 1) return null
    const location = selection.filePaths[0]
    const signature = createHmac('sha256', secret)
      .update(pid + '\0' + location)
      .digest('hex')
    return { location, signature }
  })
}
function menu() {
  const item = (label, action, accelerator) => ({
    label,
    accelerator,
    click: () => win?.webContents.send('workbench:action', action)
  })
  const about = { label: '关于 DataAgent', click: () => app.showAboutPanel() }
  const settings = item('设置…', 'settings', 'CmdOrCtrl+,')
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      ...(mac
        ? [
            {
              label: 'DataAgent',
              submenu: [
                about,
                settings,
                { type: 'separator' },
                { role: 'hide', label: '隐藏 DataAgent' },
                { role: 'hideOthers', label: '隐藏其他' },
                { role: 'unhide', label: '全部显示' },
                { type: 'separator' },
                { role: 'quit', label: '退出 DataAgent' }
              ]
            }
          ]
        : []),
      {
        label: '项目',
        submenu: [
          item('新建项目…', 'project', 'CmdOrCtrl+Shift+N'),
          item('新建对话', 'new', 'CmdOrCtrl+N'),
          item('导入资料…', 'import', 'CmdOrCtrl+O'),
          item('FDE 探查…', 'discover'),
          { type: 'separator' },
          item('关闭标签', 'close', 'CmdOrCtrl+W'),
          ...(!mac ? [settings, { role: 'quit', label: '退出' }] : [])
        ]
      },
      {
        label: '编辑',
        submenu: [
          { role: 'undo', label: '撤销' },
          { role: 'redo', label: '重做' },
          { type: 'separator' },
          { role: 'cut', label: '剪切' },
          { role: 'copy', label: '拷贝' },
          { role: 'paste', label: '粘贴' },
          { role: 'pasteAndMatchStyle', label: '粘贴并匹配样式' },
          { role: 'selectAll', label: '全选' },
          item('搜索项目与资料…', 'search', 'CmdOrCtrl+K')
        ]
      },
      {
        label: '显示',
        submenu: [
          item('数据关系画布', 'graph', 'CmdOrCtrl+0'),
          item('切换左侧栏', 'left', 'CmdOrCtrl+B'),
          item('切换右侧栏', 'right', 'CmdOrCtrl+Shift+B'),
          item('合并分屏', 'merge'),
          { type: 'separator' },
          { role: 'zoomIn', label: '放大' },
          { role: 'zoomOut', label: '缩小' },
          { role: 'resetZoom', accelerator: 'CmdOrCtrl+Alt+0', label: '实际大小' },
          { role: 'togglefullscreen', label: '切换全屏' }
        ]
      },
      { role: 'windowMenu', label: '窗口' },
      {
        label: '帮助',
        submenu: [
          item('快捷键与使用帮助', 'help'),
          item('开源许可', 'licenses'),
          ...(app.isPackaged
            ? [
                {
                  label: '在访达中显示 Chromium 许可',
                  click: () =>
                    shell.showItemInFolder(
                      path.join(process.resourcesPath, 'electron', 'LICENSES.chromium.zip')
                    )
                }
              ]
            : []),
          ...(!mac ? [about] : [])
        ]
      }
    ])
  )
}
async function shutdown(status = 0) {
  if (closing) return
  closing = true
  if (win && !win.isDestroyed() && !win.webContents.isCrashed()) {
    const ready = new Promise((resolve) =>
      ipcMain.once('workbench:flushed', (e) => {
        if (e.sender === win?.webContents) resolve()
      })
    )
    win.webContents.send('workbench:flush')
    await Promise.race([ready, delay(2000)])
    win.destroy()
  }
  if (child && child.exitCode === null && child.signalCode === null) {
    const ended = once(child, 'exit').catch(() => {})
    child.stdin.end('x')
    await Promise.race([ended, delay(4200)])
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM')
  }
  app.exit(status)
}

async function verify() {
  // Offline smoke fixture: only writes a screenshot to the specified, isolated test directory.
  for (let i = 0; i < 90; i++) {
    if (
      await win.webContents.executeJavaScript(
        "!!document.querySelector('[data-desktop] .project-view')"
      )
    )
      break
    await delay(100)
  }
  const ok = await win.webContents.executeJavaScript(
    "!!document.querySelector('[data-desktop] .project-view')"
  )
  if (!ok) throw Error('工作区未能挂载')
  await delay(450)
  const frame = await win.webContents.capturePage(undefined, { stayHidden: true, stayAwake: true })
  if (frame.isEmpty()) throw Error('无法截取工作区')
  fs.writeFileSync(path.join(test, 'window.png'), frame.toPNG())
  process.stdout.write('DataAgent desktop ready\n')
  await shutdown()
}

async function create() {
  nativeTheme.themeSource = 'dark'
  const entry = await launchServer()
  win = new BrowserWindow({
    title: 'DataAgent',
    width: 1506,
    height: 929,
    minWidth: 660,
    minHeight: 525,
    show: false,
    backgroundColor: '#181d23',
    ...(mac ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 10, y: 11 } } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      partition: 'dataagent-' + process.pid,
      backgroundThrottling: !test,
      spellcheck: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      webviewTag: false
    }
  })
  isolate(win.webContents)
  bindPicker(entry)
  menu()
  win.on('close', (e) => {
    if (!closing) {
      e.preventDefault()
      void shutdown()
    }
  })
  win.webContents.on('render-process-gone', () => {
    if (!closing) fail('工作区意外退出，已保存的项目在下次启动时恢复。')
  })
  win.once('ready-to-show', () => {
    if (!hidden && !closing) win.show()
  })
  await win.loadURL(entry)
  if (test) await verify()
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (win && !hidden) {
      if (win.isMinimized()) win.restore()
      win.show()
      win.focus()
    }
  })
  app.on('activate', () => {
    if (win && !hidden && !closing) win.show()
  })
  app.on('before-quit', (e) => {
    if (!closing) {
      e.preventDefault()
      void shutdown()
    }
  })
  app.whenReady().then(create).catch(fail)
}
