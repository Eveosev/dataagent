import { test } from 'node:test'
import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { positions, routes, H, W } from '../src/views/graph-layout.js'
import { Timeline } from '../src/live/timeline.js'
import { focusFor, needsResult, hasVideo } from '../src/live/frames.js'

test('the shipped JS includes the upstream workspace and editor, verified byte for byte', () => {
  const { orca } = JSON.parse(readFileSync('dist/inputs.json', 'utf8'))
  const { files } = JSON.parse(readFileSync('vendor/orca.lock.json', 'utf8'))
  for (const [name, hash] of Object.entries(files)) {
    assert.equal(
      createHash('sha256')
        .update(readFileSync('vendor/orca/' + name))
        .digest('hex'),
      hash,
      name
    )
  }
  for (const [file, detail] of Object.entries(orca)) {
    assert.ok(files[file.replace(/^vendor\/orca\//, '')], file)
    assert.ok(detail.bytesInOutput > 0, file)
  }
  for (const file of [
    'NativeChatPromptEditor.tsx',
    'NativeChatComposerPrimaryButton.tsx',
    'WindowedTabStrip.tsx',
    'WorkspaceTabDragLayer.tsx',
    'useTabDragSplit.ts',
    'TabGroupSplitLayout.tsx',
    'PaneSplitResizeHandle.tsx',
    'SidebarSectionHeader.tsx',
    'SidebarContentViewport.tsx',
    'AppShellLeftColumn.tsx'
  ]) {
    assert.ok(
      Object.keys(orca).some((k) => k.endsWith('/' + file)),
      file
    )
  }
  for (const file of ['dist/index.html', 'dist/workbench.css']) {
    assert.doesNotMatch(readFileSync(file, 'utf8'), /(?:src=|href=|url\()\s*['"]?(?:https?:)?\/\//i)
  }
})

test('confirmed, suggested and derived paths keep labels clear of each other and of table cards', () => {
  const items = ['one', 'two', 'three', 'four', 'five'].map((id) => ({ id }))
  const links = [
    { a: 'one', b: 'two', key: '设备编码', valid: true, cardinality: 'N:1' },
    { a: 'one', b: 'three', key: '站点', guess: true },
    { a: 'two', b: 'three', key: '站点', guess: true },
    { a: 'one', b: 'five', report: true }
  ]
  const coords = positions(items, links)
  assert.deepEqual(coords, positions(items, links))
  const separated = (a, b) =>
    a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y
  const boxes = Object.values(coords).map((p) => ({ ...p, w: W, h: H }))
  const paths = routes(links, coords)
  assert.equal(paths.length, links.length)
  const origins = new Set()
  for (const { anchor, width, curve, x1, y1, edge } of paths) {
    assert.ok(anchor, edge.a + ' ' + edge.b)
    assert.doesNotMatch(curve, /undefined|NaN/)
    const box = { x: anchor.x - width / 2, y: anchor.y - 14, w: width, h: 28 }
    assert.ok(boxes.every((other) => separated(box, other)))
    boxes.push(box)
    origins.add(x1 + '_' + y1)
  }
  assert.equal(origins.size, paths.length)
  const pinned = { one: { x: 0, y: 0 }, five: { x: -136, y: -159 } }
  const after = positions([...items, { id: 'added' }], links, pinned)
  for (const [k, v] of Object.entries(pinned)) assert.deepEqual(after[k], v)
  for (const p of Object.values(after)) {
    assert.ok(
      Object.values(after).every(
        (q) => q === p || separated({ ...p, w: W, h: H }, { ...q, w: W, h: H })
      )
    )
  }
})

test('a narrow Orca canvas stacks small graphs with labels between adjacent tables', () => {
  const items = ['a', 'b', 'c'].map((id) => ({ id }))
  const links = [
    { a: 'a', b: 'b', key: '编号', guess: true },
    { a: 'b', b: 'c', key: '批次', guess: true }
  ]
  const pair = items.slice(0, 2)
  const firstLink = links.slice(0, 1)
  const wide = positions(pair, firstLink)
  assert.notEqual(wide.a.x, wide.b.x)
  const column = positions(pair, firstLink, {}, true)
  assert.equal(column.a.x, column.b.x)
  const chain = positions(items, links, {}, true)
  assert.ok(chain.a.y < chain.b.y && chain.b.y < chain.c.y)
  for (const { edge, anchor } of routes(links, chain)) {
    assert.equal(anchor.x, W / 2)
    assert.equal(anchor.y, (chain[edge.a].y + H + chain[edge.b].y) / 2)
  }
  const across = { a: 'a', b: 'c', key: '具有长字段名称的关联键', guess: true }
  const { anchor, width } = routes([...links, across], chain).find((p) => p.edge === across)
  assert.ok(anchor.x + width / 2 < 0 || anchor.x - width / 2 > W)
  const moved = { x: 35, y: 18 }
  assert.deepEqual(positions(items, links, { a: moved }, true).a, moved)
})

function packet(time) {
  const bytes = new ArrayBuffer(328)
  new Int16Array(bytes, 8).fill(16384)
  return { time, rms: 0.5, bytes }
}
function signal(rate = 24000, duration = 0.1) {
  const data = new Float32Array(Math.round(rate * duration)).fill(0.25)
  return { sampleRate: rate, getChannelData: () => data }
}
test('microphone and speaker amplitudes follow the audio clock without retaining replay samples', () => {
  const t = new Timeline(false)
  t.input(packet(1))
  t.output(1, signal())
  assert.deepEqual([...t.envelope(0, 0.95, 1.15, 2)], [0.5, 0])
  assert.deepEqual([...t.envelope(1, 0.95, 1.15, 2)], [0.25, 0.25])
  assert.ok(t.rows.flat().every((p) => p.data === null))
  t.cut(1.025, 'interrupt')
  assert.equal(t.rows[1].length, 2)
  assert.ok(Math.abs(t.rows[1].at(-1).duration - 0.005) < 1e-6)
  t.prune(20)
  assert.equal(t.rows.flat().length, 0)
  assert.equal(t.marks.length, 0)
})
test('opt-in replay clips only audio already played and expires it after 45 seconds', () => {
  const t = new Timeline(true)
  t.input(packet(1))
  t.output(1, signal())
  t.cut(1.017, 'stop')
  const audio = t
    .clip(
      {
        createBuffer: (_, n) => {
          const data = new Float32Array(n)
          return { getChannelData: () => data }
        }
      },
      0.98,
      1.08
    )
    .getChannelData(0)
  assert.ok(Math.abs(audio[60] - 0.275) < 1e-5)
  assert.ok(Math.abs(audio[500] - 0.1375) < 1e-5)
  assert.ok(audio.slice(1000).every((x) => x === 0))
  t.prune(46.1)
  assert.ok(!t.rows.flat().length)
  t.input(packet(100))
  t.clear()
  assert.equal(t.rows.flat().length, 0)
})

test('a shared result cannot migrate between tasks, stale sources, or revoked permissions', () => {
  const valid = { task: 'a', answer: { kind: 'analysis', used: ['a1'] } }
  const d = {
    byId: { a1: {}, b1: { blocked: true } },
    turns: [
      valid,
      { task: 'b', answer: valid.answer },
      { task: 'a', answer: { ...valid.answer, stale: true } },
      { task: 'a', answer: { ...valid.answer, used: ['b1'] } }
    ],
    previews: [{ ...valid, status: 'running' }]
  }
  assert.equal(focusFor(d, 'a'), valid)
  assert.equal(focusFor(d, 'c'), undefined)
  d.previews[0].status = 'ready'
  assert.equal(focusFor(d, 'a'), d.previews[0])
  d.byId.a1.blocked = true
  assert.equal(focusFor(d, 'a'), undefined)
  assert.equal(hasVideo('audio'), false)
  assert.equal(needsResult('camera'), false)
  assert.equal(needsResult('mix'), true)
})

import { nfmt } from '../src/numbers.js'
test('labels preserve the difference between a missing value, zero and a tiny reading', () => {
  assert.equal(nfmt(null), '—')
  assert.equal(nfmt(-0), '0')
  assert.equal(nfmt(1e-12), '1e-12')
  assert.equal(nfmt(14212.936), '14,212.94')
  assert.equal(nfmt(-0.0037), '-0.0037')
})
