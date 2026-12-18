import { createHash } from 'node:crypto'
import {
  existsSync,
  lstatSync,
  readlinkSync,
  realpathSync,
  symlinkSync,
  mkdirSync,
  mkdtempSync,
  writeFileSync
} from 'node:fs'
import { basename, dirname, join, relative } from 'node:path'

export type ProjectLocation = { name: string; home: string; file: string; workspace?: string }
type LocalProject = {
  id: string
  path?: string
  kind?: string
  name?: string
  displayName?: string
  folderPath?: string
  executionHostId?: string | null
  connectionId?: string | null
  botOwner?: unknown
}

/** Resolve from Orca's registered owner, never a renderer-supplied path or display name. */
export function projectLocation(root: string, owner?: LocalProject | null): ProjectLocation {
  if (
    !owner?.id ||
    owner.connectionId ||
    owner.botOwner ||
    (owner.executionHostId && owner.executionHostId !== 'local')
  ) {
    throw new Error('请先打开本机项目。远端工作区不会连接本机资料。')
  }
  const type = owner.folderPath === undefined ? 'repo' : 'folder'
  const key = createHash('sha256').update(`${type}\0${owner.id}`).digest('hex').slice(0, 32)
  const name =
    (owner.displayName || owner.name || '').replace(/\s+/g, ' ').trim().slice(0, 100) || '我的项目'
  const home = join(root, 'DataProjects', key)
  const folder = owner.kind === 'folder' ? owner.path : owner.folderPath
  const managed =
    folder && /^local-[A-Za-z0-9]{6}\/[^/]+$/.test(relative(join(root, 'Workspaces'), folder))
  return { name, home, file: join(home, '项目数据'), workspace: managed ? folder : undefined }
}

export function ownedContext(project: ProjectLocation, file: string): boolean {
  return file === project.file
}

/** A real, non-secret file gives Orca its normal open, split, MRU and restore semantics. */
export function prepareProject(project: ProjectLocation): void {
  for (const dir of [dirname(project.home), project.home]) {
    if (!existsSync(dir)) {
      mkdirSync(dir, { mode: 0o700 })
    }
    if (!lstatSync(dir).isDirectory()) {
      throw new Error('项目目录异常，请检查本机资料库。')
    }
  }
  if (!existsSync(project.file)) {
    writeFileSync(project.file, 'DataAgent · 在所属项目中打开此标签以查看资料和关系。\n', {
      flag: 'wx',
      mode: 0o600
    })
  }
  if (!lstatSync(project.file).isFile()) {
    throw new Error('项目入口异常，请检查本机资料库。')
  }
}

export function createFolder(root: string, name: string): string {
  const label = name.trim()
  if (!label || label.length > 64 || /[\\/:*?"<>|\p{Cc}]/u.test(label) || label.startsWith('.')) {
    throw new Error('请输入有效的项目名称，最长 64 个字符。')
  }
  const parent = join(root, 'Workspaces')
  if (!existsSync(parent)) {
    mkdirSync(parent, { mode: 0o700 })
  }
  if (!lstatSync(parent).isDirectory()) {
    throw new Error('本机项目目录无效。')
  }
  const path = join(mkdtempSync(join(parent, 'local-')), label)
  mkdirSync(path, { mode: 0o700 })
  return path
}

/** Expose only read-only Markdown pointers, only inside a managed data workspace.
 * Never write into imported folders, overwrite an entry, or trust an existing redirect. */
export function relativeReferences(project: ProjectLocation, items: unknown[]): unknown[] {
  const dir = project.workspace
  if (!dir || !items.length) {
    return items
  }
  const target = join(project.home, 'references')
  const shortcut = join(dir, '资料')
  let canonical: string
  try {
    for (const d of [target, dir, dirname(dir), dirname(dirname(dir))]) {
      if (!lstatSync(d).isDirectory()) {
        return items
      }
    }
    canonical = realpathSync(target)
    if (!existsSync(shortcut)) {
      symlinkSync(target, shortcut, 'dir')
    }
    if (readlinkSync(shortcut) !== target) {
      return items
    }
  } catch {
    return items
  }
  return items.map((item) => {
    if (
      !item ||
      typeof item !== 'object' ||
      !('path' in item) ||
      typeof item.path !== 'string' ||
      (dirname(item.path) !== target && dirname(item.path) !== canonical)
    ) {
      return item
    }
    return { ...item, path: join('资料', basename(item.path)) }
  })
}
