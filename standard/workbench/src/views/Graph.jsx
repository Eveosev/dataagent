import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  Plus,
  Minus,
  Maximize,
  RotateCcw,
  FileInput,
  ScanSearch,
  SquarePen,
  Link2,
  PanelRight,
  ExternalLink,
  ChevronRight,
  Workflow,
  X,
  MessageSquare,
  AtSign
} from 'lucide-react'
import { Glyph, IconButton, Menu, useRequest, Wait, info } from '../ui'
import {
  modal,
  side,
  reference,
  openTab,
  layout,
  useData,
  useAppStore,
  set,
  get,
  guard,
  newTask
} from '../store'

import { useIngestion, inspectImport } from '../ingestion'
import { W, H, positions, routes } from './graph-layout'
export function StartHere() {
  const d = useData()
  return (
    <div className="start-here">
      <div className="empty-map" aria-hidden>
        <svg viewBox="0 0 234 108" width="234" height="108" fill="none">
          <g stroke="currentColor" strokeWidth="1.4">
            <path d="M41 30 C85 30 70 55 113 55 M123 55 C160 55 154 28 192 28" />
            <path
              d="M41 83 C85 83 70 55 113 55 M123 55 C160 55 154 80 192 80"
              strokeDasharray="4 4"
            />
          </g>
          <g fill="currentColor">
            <circle cx="78" cy="43" r="3" />
            <circle cx="156" cy="66" r="3" />
          </g>
        </svg>
        {['table', 'doc', 'graph', 'schema', 'report'].map((t, i) => (
          <span className={'mini-node n' + i} key={t}>
            <Glyph type={t} size={i === 2 ? 25 : 16} />
          </span>
        ))}
      </div>
      <h1>{d.name}</h1>
      <p>{!d.orca && '可以直接开始对话。'}加入资料后，数据关系会显示在这张画布上。</p>
      <div className="empty-actions">
        {!d.orca && (
          <button className="primary" onClick={() => guard(() => newTask())}>
            新建对话
          </button>
        )}
        <button className={d.orca ? 'primary' : 'secondary'} onClick={() => modal('import')}>
          导入资料
        </button>
        <button className="secondary" onClick={() => modal('discover')}>
          FDE 探查
        </button>
      </div>
      {!d.orca && (
        <div className="empty-links">
          <button onClick={() => modal('examples')}>打开示例项目</button>
        </div>
      )}
    </div>
  )
}

export const assetMenu = (a) => [
  ['打开资料', ExternalLink, () => openTab(a.id)],
  [get().data?.orca ? '复制引用' : '在对话中引用', AtSign, () => reference(a.id)],
  !get().data?.orca && ['新对话分析', MessageSquare, () => newTask([a.id])],
  ['查看详情', PanelRight, () => side('details', { id: a.id })],
  a.type === 'table' && ['建立关联', Link2, () => modal('relation', { a: a.id })],
  ['重命名', SquarePen, () => modal('rename', { id: a.id, name: a.name })]
]

const pendingLabels = {
  reading: '正在读取',
  password: '输入密码',
  failed: '查看原因',
  preview: '预览后加入',
  permission: '确认授权',
  scope: '选择字段',
  conflict: '处理重名',
  review: '查看详情'
}
function IncomingNode({ job, x, y }) {
  return (
    <button
      className={'asset-node incoming-node ' + job.status}
      style={{ width: W, height: H, transform: 'translate(' + x + 'px,' + y + 'px)' }}
      onClick={() => inspectImport(job.id)}
      aria-label={job.name + ' · ' + pendingLabels[job.status]}
    >
      <span className="node-top">
        <Glyph type="doc" size={16} />
        <b className="ellipsis">{job.name}</b>
      </span>
      <span className="node-sub">
        <span className="ellipsis">
          {job.origin === 'fde' ? 'FDE 探查' : '文件导入'}
          {job.modelIssue ? ' · 模型请求失败' : job.status === 'failed' ? ' · 读取失败' : ''}
        </span>
        <small>
          {pendingLabels[job.status]}
          {job.status !== 'reading' && <ChevronRight size={13} />}
        </small>
      </span>
    </button>
  )
}
export function Graph() {
  const d = useData(),
    ui = useAppStore((s) => s.ui),
    trace = useAppStore((s) => s.sourcePath)
  const canvas = useRef(null),
    drag = useRef(null),
    [view, setView] = useState(ui.view ?? null)
  const [move, setMove] = useState(null),
    [portrait, setPortrait] = useState(false),
    [selected, select] = useState(null),
    [filter, setFilter] = useState('all')
  const history = useRequest(
    trace?.turn ? d.id + '/lineage/' + trace.turn + '?preview=' + !!trace.preview : null
  )
  const jobs = useIngestion((s) => s.jobs)
  const all = useMemo(() => d.assets.filter((a) => !a.blocked), [d.assets])
  const { items, available, auto, base, stacked } = useMemo(() => {
    const items = trace
      ? all
          .filter((a) => trace.used.includes(a.id) || a.turn === trace.turn)
          .map((a) => history.value?.[a.id] || a)
      : [
          ...all,
          ...jobs
            .filter((j) => j.pid === d.id && j.status !== 'review')
            .map((j) => ({ id: j.id, job: j }))
        ]
    const index = new Set(items.map((a) => a.id))
    const links = trace ? (trace.edge ? [trace.edge] : []) : d.links
    const available = [
      ...links,
      ...items
        .filter((a) => a.type === 'report')
        .flatMap((a) =>
          a.answer.used
            .filter((k) => d.byId[k]?.type !== 'report')
            .map((k) => ({ id: a.id + '_' + k, a: k, b: a.id, report: true, valid: !a.stale }))
        )
    ].filter((l) => index.has(l.a) && index.has(l.b))
    const stacked = portrait && (items.length === 2 || items.length === 3)
    const auto = positions(items, available, {}, stacked)
    const base =
      trace || !Object.keys(ui.positions).length
        ? auto
        : positions(items, available, ui.positions, stacked)
    return { items, available, auto, base, stacked }
  }, [all, trace, d.links, ui.positions, history.value, jobs, d.id, portrait])
  const positionsById = move ? { ...base, ...move } : base
  const edges = useMemo(
    () =>
      routes(
        available.filter((l) => filter === 'all' || l.valid || l.report),
        positionsById
      ),
    [available, filter, positionsById]
  )
  const signature =
    items.map((a) => a.id).join(',') +
    '/' +
    (trace?.turn ?? trace?.title ?? '') +
    (stacked ? '/column' : '')
  function fit(reset = false) {
    if (!canvas.current || !items.length) return
    const bounds = reset ? routes(available, auto) : edges
    const points = items.flatMap((a) => {
      const { x, y } = (reset ? auto : positionsById)[a.id]
      return [
        { x, y },
        { x: x + W, y: y + H }
      ]
    })
    for (const { anchor, width, points: waypoints } of bounds) {
      points.push(...waypoints)
      if (anchor)
        points.push(
          { x: anchor.x - width / 2, y: anchor.y - 13 },
          { x: anchor.x + width / 2, y: anchor.y + 13 }
        )
    }
    const minX = Math.min(...points.map((v) => v.x)),
      minY = Math.min(...points.map((v) => v.y))
    const width = Math.max(...points.map((v) => v.x)) - minX,
      height = Math.max(...points.map((v) => v.y)) - minY
    const rect = canvas.current.getBoundingClientRect()
    const scale = Math.max(
      0.14,
      Math.min(
        1.15,
        (rect.width - (stacked ? 32 : 60)) / width,
        (rect.height - (stacked ? 40 : 75)) / height
      )
    )
    const next = {
      x: (rect.width - width * scale) / 2 - minX * scale,
      y: (rect.height - height * scale) / 2 - minY * scale,
      scale
    }
    setView(next)
    if (!trace && reset)
      layout({ positions: {}, view: stacked ? null : next, graphSignature: signature })
  }
  const last = useRef(null)
  useLayoutEffect(() => {
    if (!canvas.current) return
    if (!trace && ui.graphSignature === signature && ui.view) setView(ui.view)
    else if (!view || trace || last.current !== signature) fit()
    last.current = signature
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setPortrait(!!d.orca && width < 600 && height >= width)
      if (!drag.current && (!get().ui.view || trace || get().ui.graphSignature !== signature)) fit()
    })
    observer.observe(canvas.current)
    return () => observer.disconnect()
  }, [signature, d.orca, ui.positions])
  function zoom(amount, cx = canvas.current.clientWidth / 2, cy = canvas.current.clientHeight / 2) {
    const scale = Math.max(0.14, Math.min(2.2, view.scale * amount)),
      ratio = scale / view.scale
    const next = { x: cx - (cx - view.x) * ratio, y: cy - (cy - view.y) * ratio, scale }
    setView(next)
    if (!trace) layout({ view: next, graphSignature: signature })
  }
  function begin(e, key = null) {
    if (trace && key) {
      e.stopPropagation()
      if (!e.target.closest('button')) inspect(key)
      return
    }
    if (e.button !== 0 || e.target.closest('button,[data-edge]') || !view) return
    e.stopPropagation()
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = { key, x: e.clientX, y: e.clientY, origin: key ? positionsById[key] : view }
  }
  function motion(e) {
    const g = drag.current
    if (!g) return
    const dx = e.clientX - g.x,
      dy = e.clientY - g.y
    if (!g.moved && Math.hypot(dx, dy) < 4) return
    g.moved = true
    const ratio = g.key ? view.scale : 1
    g.latest = { ...g.origin, x: g.origin.x + dx / ratio, y: g.origin.y + dy / ratio }
    if (g.key) setMove({ [g.key]: g.latest })
    else setView(g.latest)
  }
  function finish() {
    const g = drag.current
    if (!g) return
    drag.current = null
    if (!g.moved) {
      select(g.key)
      if (g.key) side('details', { id: g.key })
      return
    }
    if (!trace)
      layout({
        graphSignature: signature,
        view: g.key ? view : g.latest,
        ...(g.key ? { positions: { ...ui.positions, [g.key]: g.latest } } : {})
      })
    setMove(null)
  }
  const tableCount = all.filter((a) => a.type === 'table').length
  const fileCount = new Set(all.filter((a) => a.origin === 'upload').map((a) => a.file)).size
  const imported = all.filter((a) => a.origin === 'fde').length
  const inspect = (id) =>
    trace?.versions?.[id] && d.byId[id].version !== trace.versions[id]
      ? side('source', { id, version: trace.versions[id] })
      : side('details', { id })
  const visit = (a) => (trace && d.byId[a.id].version !== a.version ? inspect(a.id) : openTab(a.id))
  const onRelation = (l) =>
    l.report
      ? openTab(l.b)
      : trace
        ? side('proof', { turn: trace.turn, answer: trace, preview: trace.preview })
        : modal('relation', { edge: l })
  return (
    <div className="graph-view">
      <div className="toolbar">
        <b>数据关系</b>
        <span className="muted ellipsis">
          {all.length
            ? `导入 ${fileCount} 个文件 · 探查 ${imported} 项 · ${tableCount} 张表`
            : items.length
              ? '处理中 ' + items.length + ' 项'
              : '暂无资料'}
        </span>
        <span className="grow" />
        {!!items.length && (
          <>
            <IconButton
              icon={Link2}
              label="建立关联"
              hint
              onClick={() => modal('relation')}
              disabled={tableCount < 2}
            >
              <span>关联</span>
            </IconButton>
            <IconButton icon={FileInput} label="导入" hint onClick={() => modal('import')}>
              <span>导入</span>
            </IconButton>
            <IconButton icon={ScanSearch} label="FDE 探查" hint onClick={() => modal('discover')}>
              <span>FDE 探查</span>
            </IconButton>
          </>
        )}
      </div>
      {trace && (
        <div className="trace-row">
          <Workflow size={14} />
          <span className="ellipsis">
            引用路径 · {trace.title}
            {trace.stale ? ' · 来源已更新' : ''}
          </span>
          <span className="grow" />
          <button onClick={() => set({ sourcePath: null })}>
            查看全部
            <X size={12} />
          </button>
        </div>
      )}
      <div
        className="graph-canvas"
        data-canvas
        ref={canvas}
        style={{ backgroundPosition: view ? view.x + 'px ' + view.y + 'px' : '' }}
        onPointerDown={begin}
        onPointerMove={motion}
        onPointerUp={finish}
        onPointerCancel={finish}
        onWheel={(e) => {
          if (!view) return
          const r = canvas.current.getBoundingClientRect()
          zoom(e.deltaY < 0 ? 1.09 : 0.92, e.clientX - r.left, e.clientY - r.top)
        }}
      >
        {trace && !history.value ? (
          <Wait state={history} />
        ) : !items.length ? (
          <StartHere />
        ) : (
          view && (
            <div
              className="graph-transform"
              style={{ transform: `translate(${view.x}px,${view.y}px) scale(${view.scale})` }}
            >
              <svg className="graph-wires" width="1" height="1">
                {edges.map(({ edge: l, curve, x1, x2, y1, y2, anchor, label, width }) => {
                  return (
                    <g
                      key={l.id}
                      className={
                        'wire ' +
                        (l.report ? 'derived' : !l.valid ? 'candidate' : '') +
                        (trace?.edge?.id === l.id ? ' highlighted' : '')
                      }
                      data-edge={l.id}
                      role="button"
                      tabIndex={0}
                      aria-label={label}
                      onClick={() => onRelation(l)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') onRelation(l)
                      }}
                    >
                      <title>{label}</title>
                      <path d={curve} />
                      <circle cx={x1} cy={y1} r="3" />
                      <circle cx={x2} cy={y2} r="3" />
                      {anchor && (
                        <>
                          <rect
                            x={anchor.x - width / 2}
                            y={anchor.y - 13}
                            width={width}
                            height="26"
                            rx="5"
                          />
                          <text x={anchor.x} y={anchor.y + 4} textAnchor="middle">
                            {label}
                          </text>
                        </>
                      )}
                    </g>
                  )
                })}
              </svg>
              {items.map((a) => {
                const { x, y } = positionsById[a.id]
                if (a.job) return <IncomingNode key={a.id} job={a.job} x={x} y={y} />
                return (
                  <Menu
                    context
                    key={a.id}
                    items={
                      trace ? [['查看引用资料', PanelRight, () => inspect(a.id)]] : assetMenu(a)
                    }
                  >
                    <div
                      role="button"
                      aria-label={a.name}
                      tabIndex={0}
                      className={
                        'asset-node ' +
                        (selected === a.id || trace ? 'node-picked' : '') +
                        (a.type === 'schema' ? ' structure' : '')
                      }
                      style={{ width: W, height: H, transform: `translate(${x}px,${y}px)` }}
                      data-node={a.id}
                      onPointerDown={(e) => begin(e, a.id)}
                      onDoubleClick={() => visit(a)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') visit(a)
                      }}
                    >
                      <div className="node-top">
                        <Glyph type={a.type} size={17} />
                        <b className="ellipsis">{a.name}</b>
                        <span className="grow" />
                        <IconButton
                          size={14}
                          icon={ChevronRight}
                          label={'打开' + a.name}
                          onClick={() => visit(a)}
                        />
                      </div>
                      <div className="node-sub">
                        <div className="ellipsis" title={a.meaning?.grain || a.meaning?.subject}>
                          {a.meaning?.grain ||
                            a.meaning?.subject ||
                            a.headers?.slice(0, 3).join(' · ') ||
                            a.answer?.title ||
                            a.file}
                        </div>
                        <small>
                          {a.origin === 'fde'
                            ? 'FDE 探查'
                            : a.origin === 'report'
                              ? '成果'
                              : '导入'}{' '}
                          · {info(a)}{' '}
                          {trace?.versions?.[a.id]
                            ? ' · 引用 v' + trace.versions[a.id]
                            : a.stale
                              ? ' · 待更新'
                              : a.version > 1
                                ? ' · v' + a.version
                                : ''}
                        </small>
                      </div>
                    </div>
                  </Menu>
                )
              })}
            </div>
          )
        )}
      </div>
      {view && !!items.length && (
        <div className="graph-footer">
          <span>
            <i className="edge-line" />
            已确认 {available.filter((e) => e.valid && !e.report).length}
          </span>
          <button onClick={() => setFilter(filter === 'all' ? 'ok' : 'all')}>
            <i className="edge-line dashed" />
            {filter === 'all'
              ? '待核对 ' + available.filter((e) => !e.valid && !e.report).length
              : '显示候选'}
          </button>
          <span className="grow" />
          <IconButton icon={Minus} label="缩小" onClick={() => zoom(0.85)} />
          <button onClick={() => fit()}>{Math.round(100 * view.scale)}%</button>
          <IconButton icon={Plus} label="放大" onClick={() => zoom(1.15)} />
          <IconButton icon={Maximize} label="适应画布" hint onClick={() => fit()} />
          <IconButton icon={RotateCcw} label="自动排列" hint onClick={() => fit(true)} />
        </div>
      )}
    </div>
  )
}
