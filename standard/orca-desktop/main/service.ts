import { app } from 'electron'
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process'
import { createInterface } from 'node:readline'
import { join } from 'node:path'
import { existsSync } from 'node:fs'
import { once } from 'node:events'
import type { ProjectLocation } from './project'

type Hello = { origin: string; pid: string; key: string; signingKey: string }
const IDLE_MS = 180_000
const sessions = new Map<string, Promise<Runner>>()
const children = new Set<ChildProcessWithoutNullStreams>()
let installed = false

function launch(project: ProjectLocation): ChildProcessWithoutNullStreams {
  const root = app.isPackaged
    ? join(process.resourcesPath, 'dataagent-service')
    : join(app.getAppPath(), 'dataagent-service')
  const python = join(root, 'runtime', 'python', 'bin', 'python3.12')
  if (!existsSync(python)) {
    throw new Error('本机分析服务未安装完整。')
  }
  const env: NodeJS.ProcessEnv = {
    HOME: app.getPath('home'),
    PATH: process.env.PATH,
    TMPDIR: app.getPath('temp'),
    LANG: process.env.LANG || 'en_US.UTF-8',
    DATAAGENT_MINT_HOST: join(root, 'bin', 'mint-host')
  }
  // Only the explicit DataAgent profile may configure a local SkyLive service.
  // Do not hand over a shell's other credentials, provider keys or environment.
  for (const key of [
    'URL',
    'PROTOCOL',
    'MODEL',
    'KEY',
    'VOICE',
    'TRANSCRIPTION',
    'REASONING_EFFORT'
  ]) {
    const setting = `DATAAGENT_DUPLEX_${key}`
    if (process.env[setting]) {
      env[setting] = process.env[setting]
    }
  }
  const boot =
    'import sys, runpy; sys.path[:0] = [".", "runtime/site"]; runpy.run_module("orca_panel", run_name="__main__")'
  const child = spawn(python, ['-IBu', '-c', boot, project.home, project.name], {
    cwd: root,
    env,
    stdio: ['pipe', 'pipe', 'pipe']
  })
  children.add(child)
  child.once('close', () => children.delete(child))
  child.stdin.on('error', () => {}) // closing during startup
  child.stderr.resume() // private file names, URLs and server messages stay out of the app log
  return child
}

async function bootstrap(child: ChildProcessWithoutNullStreams): Promise<Hello & { csrf: string }> {
  const timer = setTimeout(() => child.kill(), 25_000)
  const lines = createInterface({ input: child.stdout })
  try {
    const first = await Promise.race([
      once(lines, 'line'),
      once(child, 'exit').then(() => {
        throw new Error('exited')
      })
    ])
    const data = JSON.parse(String(first[0])) as Hello
    if (
      !/^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(data.origin) ||
      !/^p[0-9a-f]{24}$/.test(data.pid) ||
      ![data.key, data.signingKey].every((s) => /^[a-zA-Z0-9_-]{43}$/.test(s))
    ) {
      throw new Error('invalid')
    }
    // The socket is already bound. Wait until the ASGI server has answered.
    const response = await fetch(data.origin, {
      redirect: 'error',
      signal: AbortSignal.timeout(12_000)
    })
    const csrf = /name="dataagent" content="([^"]+)"/.exec(await response.text())?.[1]
    if (!response.ok || !csrf) {
      throw new Error('unavailable')
    }
    return { ...data, csrf }
  } catch {
    if (child.exitCode === null) {
      child.kill()
    }
    throw new Error('项目资料服务未就绪，请重试或检查本机运行环境。')
  } finally {
    clearTimeout(timer)
    lines.close()
  }
}

export type Runner = {
  hello: Hello
  owners: Map<string, () => void>
  touch(): void
  references(): Promise<unknown[]>
}

export function runnerFor(project: ProjectLocation): Promise<Runner> {
  if (!installed) {
    installed = true
    app.once('will-quit', () => {
      for (const child of children) {
        child.stdin.end()
      }
    })
  }
  const name = project.home
  const running = sessions.get(name)
  if (running) {
    return running
  }
  const child = launch(project)
  const owners = new Map<string, () => void>()
  let timer: NodeJS.Timeout
  const remove = () => {
    if (sessions.get(name) === pending) {
      sessions.delete(name)
    }
    clearTimeout(timer)
  }
  function touch(): void {
    clearTimeout(timer)
    if (owners.size) {
      return
    }
    timer = setTimeout(() => {
      if (!owners.size) {
        remove()
        child.stdin.end()
      }
    }, IDLE_MS)
    timer.unref()
  }
  const pending: Promise<Runner> = bootstrap(child).then((hello) => {
    touch()
    return {
      hello,
      owners,
      touch,
      async references() {
        touch()
        const r = await fetch(`${hello.origin}/api/desktop/references`, {
          headers: {
            authorization: `Bearer ${hello.key}`,
            'x-dataagent': hello.csrf,
            origin: hello.origin
          },
          redirect: 'error',
          signal: AbortSignal.timeout(8_000)
        })
        if (!r.ok) {
          throw new Error('暂时无法核对资料授权。')
        }
        const rows: unknown = await r.json()
        return Array.isArray(rows) ? rows : []
      }
    }
  })
  sessions.set(name, pending)
  child.once('close', () => {
    remove()
    for (const onLost of owners.values()) {
      onLost()
    }
    owners.clear()
  })
  void pending.catch(remove)
  return pending
}
