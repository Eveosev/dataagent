import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, existsSync, symlinkSync, mkdirSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { projectLocation, prepareProject, ownedContext } from '../main/project.ts'
import { rankedReferences } from '../renderer/references.ts'

test('a renamed Orca repo keeps its data, while homonyms and folders never alias', (t) => {
  const root = mkdtempSync(join(tmpdir(), 'da-host-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const local = { id: 'p1', displayName: '实验记录', executionHostId: 'local' }
  const a = projectLocation(root, local)
  assert.equal(a.home, projectLocation(root, { ...local, displayName: '改名' }).home)
  assert.notEqual(a.home, projectLocation(root, { ...local, id: 'p2' }).home)
  assert.notEqual(
    a.home,
    projectLocation(root, { id: 'p1', name: '实验记录', folderPath: '/test' }).home
  )
  assert.equal(
    existsSync(a.home),
    false,
    'typing @ in an ordinary chat must not initialize a project'
  )
  prepareProject(a)
  const text = readFileSync(a.file, 'utf8')
  prepareProject(a)
  assert.equal(readFileSync(a.file, 'utf8'), text)
  assert.equal(ownedContext(a, a.file), true)
  assert.equal(ownedContext(a, a.file + '.txt'), false)
  assert.equal(ownedContext(a, projectLocation(root, { ...local, id: 'p2' }).file), false)
  assert.equal(ownedContext(a, join(root, '项目数据')), false)
  assert.equal(ownedContext(a, a.file.replace('/项目数据', '/../项目数据')), false)
})

test('detached, remote, bot and redirected project homes fail closed', (t) => {
  const root = mkdtempSync(join(tmpdir(), 'da-denied-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const project = { id: '../external', displayName: '相同' }
  assert.throws(() => projectLocation(root, undefined))
  assert.throws(() => projectLocation(root, { ...project, connectionId: 'remote' }))
  assert.throws(() => projectLocation(root, { ...project, executionHostId: 'runtime:remote' }))
  assert.throws(() => projectLocation(root, { ...project, botOwner: { botId: '1' } }))
  const safe = projectLocation(root, project)
  assert.ok(safe.home.startsWith(root + '/'))
  const unrelated = join(root, 'private')
  mkdirSync(unrelated)
  mkdirSync(join(safe.home, '..'), { recursive: true })
  symlinkSync(unrelated, safe.home)
  assert.throws(() => prepareProject(safe))
  assert.equal(existsSync(join(unrelated, '项目数据')), false)
})

test('native file search preserves the original ordering while offering scoped data references', () => {
  const files = ['README.md', 'src/notes.md', '采样日志.json']
  const a = { name: '采样日志', path: '/controlled/test.md', origin: 'upload', version: 2 }
  const b = { name: '机器清单', path: '/controlled/fde.md', origin: 'fde', version: 1 }
  assert.deepEqual(rankedReferences('采样', [a, b], files), [a.path, ...files])
  assert.deepEqual(rankedReferences('FDE', [a, b], files), [b.path, ...files])
  assert.deepEqual(rankedReferences('未找到', [a, b], files), files)
  assert.deepEqual(rankedReferences(null, [a, b], []), [])
  assert.deepEqual(rankedReferences('', [a, b], [a.path, ...files]), [a.path, b.path, ...files])
  assert.deepEqual(rankedReferences('readme', [], files), files)
})

test('a data project opens a fresh ordinary folder without clobbering existing files', async (t) => {
  const root = mkdtempSync(join(tmpdir(), 'da-folder-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const { createFolder } = await import('../main/project.ts')
  assert.throws(() => createFolder(root, ''))
  assert.throws(() => createFolder(root, '../代办'))
  const one = createFolder(root, '委托项目')
  const two = createFolder(root, '委托项目')
  assert.equal(existsSync(one), true)
  assert.ok(one.startsWith(root + '/') && one.endsWith('/委托项目'))
  assert.notEqual(one, two)
})

test('only managed projects offer short real paths, safe with redirects or existing files', async (t) => {
  const root = mkdtempSync(join(tmpdir(), 'da-local-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const { createFolder, relativeReferences } = await import('../main/project.ts')
  const path = createFolder(root, '我的项目')
  const project = projectLocation(root, { id: 'p5', kind: 'folder', path })
  prepareProject(project)
  const dir = join(project.home, 'references')
  mkdirSync(dir)
  const link = join(path, '资料')
  const file = join(dir, '活动量-471235-v4.md')
  const { writeFileSync, unlinkSync } = await import('node:fs')
  writeFileSync(file, 'sample')
  const refs = [{ path: file }, { path: '/elsewhere.md' }]
  const output = relativeReferences(project, refs)
  assert.equal(output[0].path, '资料/活动量-471235-v4.md')
  assert.equal(output[1].path, refs[1].path)
  const { realpathSync } = await import('node:fs')
  const alternative = realpathSync(file)
  assert.equal(relativeReferences(project, [{ path: alternative }])[0].path, output[0].path)
  assert.equal(readFileSync(join(path, output[0].path), 'utf8'), 'sample')
  const other = join(root, 'another')
  mkdirSync(other)
  const external = projectLocation(root, { id: 'p5', kind: 'folder', path: other })
  assert.deepEqual(relativeReferences(external, refs), refs)
  assert.equal(existsSync(join(other, '资料')), false)
  unlinkSync(link)
  symlinkSync(other, link)
  assert.deepEqual(relativeReferences(project, refs), refs)
  assert.equal(existsSync(join(other, '活动量-471235-v4.md')), false)
})

test('chat drafts only accept the latest exact scoped references and keep file paths intact', async () => {
  const { referenceDraft } = await import('../renderer/references.ts')
  const entries = [
    { id: 'aaa', version: 1, path: '资料/设备-471235-v1.md' },
    { id: 'bbb', version: 3, path: '/Application Support/b.md' }
  ]
  assert.equal(referenceDraft([], entries), undefined)
  assert.equal(referenceDraft([{ id: 'aaa', version: 1 }], entries), '@资料/设备-471235-v1.md ')
  assert.throws(() => referenceDraft([{ id: 'aaa', version: 2 }], entries))
  assert.throws(() => referenceDraft([{ id: 'bad', version: 1 }], entries))
  assert.throws(() => referenceDraft('prompt', entries))
})

test('sharing is a video-only request from the exact foreground panel of that window', async () => {
  const { canPickWindow } = await import('../main/capture.ts')
  const origin = 'http://127.0.0.1:30010'
  const details = {
    requestingUrl: origin + '/',
    securityOrigin: origin + '/',
    mediaTypes: ['video'],
    isMainFrame: false
  }
  const panel = { id: 7, visible: true, origin }
  assert.equal(canPickWindow(7, details, panel), true)
  assert.equal(canPickWindow(9, details, panel), false)
  assert.equal(canPickWindow(7, details, { ...panel, visible: false }), false)
  for (const bad of [
    { mediaTypes: ['audio', 'video'] },
    { mediaTypes: [] },
    { mediaTypes: ['audio'] },
    { isMainFrame: true },
    { securityOrigin: 'file://' },
    { requestingUrl: origin + '/other' },
    { requestingUrl: 'http://127.0.0.1:30011/' },
    { securityOrigin: origin + '.example/' }
  ])
    assert.equal(canPickWindow(7, { ...details, ...bad }, panel), false)
})
