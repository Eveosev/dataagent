import { ImportQueue } from '../dialogs/ImportQueue'
import { startRecovery } from '../views/ImportHelp'
import { useState } from 'react'
import { RightSidebarPanelCard } from '@orca/components/right-sidebar/layout/right-sidebar-panel-card'
import { SidebarToggleIcon } from '@orca/components/icons/SidebarToggleIcon'
import {
  Workflow,
  Plus,
  X,
  ChevronsDownUp,
  Search,
  AtSign,
  ChevronDown,
  ChevronRight,
  Link2,
  FileInput,
  ScanSearch,
  Lock
} from 'lucide-react'
import { IconButton, Glyph, Menu, nfmt, info, originName } from '../ui'
import { Resize } from './Sidebar'
import {
  activeId,
  openTab,
  plain,
  graph,
  side,
  modal,
  reference,
  useAppStore,
  useData,
  toggleRight,
  activeProof,
  get,
  set
} from '../store'
import { assetMenu } from '../views/Graph'
import { Details, Records } from '../views/Records'
import { Preview } from '../live/LiveProvider'
function AssetRow({ a }) {
  const hosted = useData().orca
  const current = useAppStore(activeId)
  return (
    <Menu context items={a.blocked ? [] : assetMenu(a)}>
      <div
        className={'asset-row hover-row ' + (current === a.id ? 'active' : '')}
        draggable={!a.blocked}
        onDragStart={(e) => {
          e.dataTransfer.setData('application/x-dataagent-asset', a.id)
          e.dataTransfer.effectAllowed = 'copy'
        }}
      >
        <button
          className="line"
          title={a.name + ' · ' + info(a)}
          disabled={a.blocked}
          onClick={() => {
            openTab(a.id)
          }}
        >
          {a.blocked ? <Lock size={13} /> : <Glyph type={a.type} />}
          <span className="ellipsis">{a.name}</span>
          <span className="grow" />
          <small className={a.stale || a.type === 'schema' ? 'warning' : ''}>
            {a.blocked
              ? '已撤权'
              : a.stale
                ? '已变更'
                : a.type === 'schema'
                  ? '仅结构'
                  : a.type === 'report'
                    ? ''
                    : nfmt(a.count)}
          </small>
        </button>
        {!a.blocked && (
          <IconButton
            className="on-hover"
            icon={AtSign}
            label={(hosted ? '复制引用 · ' : '引用') + a.name}
            onClick={() => reference(a.id)}
          />
        )}
      </div>
    </Menu>
  )
}
function Assets() {
  const d = useData(),
    [searching, search] = useState(false),
    [q, query] = useState(''),
    [folded, fold] = useState({})
  const current = useAppStore(activeId)
  const matches = (a) =>
    a.name.toLowerCase().includes(q.toLowerCase()) ||
    a.headers?.some((k) => k.toLowerCase().includes(q.toLowerCase()))
  const addMenu = [
    ['导入资料', FileInput, () => modal('import')],
    ['FDE 探查', ScanSearch, () => modal('discover')],
    ['建立关联', Link2, () => modal('relation')]
  ]
  return (
    <>
      <div className="inspector-heading">
        <strong className="ellipsis">{d.name}</strong>
        <span className="grow" />
        <IconButton
          icon={Search}
          label="查找资产"
          hint
          onClick={() => {
            search(!searching)
            query('')
          }}
        />
        <IconButton
          icon={ChevronsDownUp}
          label="展开或折叠所有目录"
          hint
          onClick={() =>
            fold(
              Object.values(folded).some(Boolean) ? {} : { upload: true, fde: true, report: true }
            )
          }
        />
        <Menu items={addMenu} align="end">
          <IconButton icon={Plus} label="添加资料" />
        </Menu>
      </div>
      {searching && (
        <input
          className="search-assets"
          value={q}
          onChange={(e) => query(e.target.value)}
          placeholder="按名称或字段搜索"
          autoFocus
        />
      )}
      <div className="tree scroll">
        <ImportQueue onChat={startRecovery} />
        <button
          className={'line tree-root ' + (current === 'graph' ? 'active' : '')}
          onClick={() => graph()}
        >
          <Glyph type="graph" />
          数据关系画布
          <span className="grow" />
          <small>{d.assets.filter((a) => !a.blocked).length} 个节点</small>
        </button>
        {['upload', 'fde', 'report'].map((type) => {
          const items = d.assets.filter((a) => a.origin === type && matches(a)),
            closed = folded[type] && !q
          const Fold = closed ? ChevronRight : ChevronDown
          const grouped = Map.groupBy(items, (a) => a.file || a.id)
          return (
            <section key={type}>
              <button
                className="line tree-folder"
                onClick={() => fold({ ...folded, [type]: !closed })}
                aria-expanded={!closed}
              >
                <Fold size={12} />
                {originName({ origin: type })}
                <span className="grow" />
                <small>{items.length}</small>
              </button>
              {!closed && (
                <div className="tree-entries">
                  {[...grouped].map(([name, rows]) =>
                    rows.length > 1 ? (
                      <details key={name} open>
                        <summary>{name}</summary>
                        <div className="tree-sublist">
                          {rows.map((a) => (
                            <AssetRow key={a.id} a={a} />
                          ))}
                        </div>
                      </details>
                    ) : (
                      <AssetRow key={rows[0].id} a={rows[0]} />
                    )
                  )}
                  {!items.length && !q && type !== 'report' && (
                    <button
                      className="line faint"
                      onClick={() => modal(type === 'fde' ? 'discover' : 'import')}
                    >
                      <Plus size={13} />
                      {type === 'fde' ? '选择探查范围' : '添加文件'}
                    </button>
                  )}
                </div>
              )}
            </section>
          )
        })}
        <div className="asset-tip">
          <AtSign size={13} />
          {d.orca ? '复制资料引用后粘贴到 Orca 对话' : '输入 @ 或拖到对话中引用'}
        </div>
      </div>
    </>
  )
}
function Sources() {
  const d = useData()
  return (
    <div className="details-view scroll">
      <h4>本机文件</h4>
      <p>导入的数据保存在当前项目中。</p>
      <button className="secondary" onClick={() => modal('import')}>
        <FileInput size={14} />
        导入资料
      </button>
      <h4>FDE Harness · {d.fde || '不可用'}</h4>
      <p>仅读取你选择的文件和字段，保留探查凭据。</p>
      <button className="secondary" onClick={() => modal('discover')}>
        <ScanSearch size={14} />
        探查来源
      </button>
      {!!d.registryName && (
        <div className="attachment-location">
          <h4>项目目录 · {d.registryName}</h4>
          <p>
            {d.registry ? '当前绑定只用于本项目。' : '目录当前不可用，来自此目录的内容已锁定。'}
          </p>
          <button className="text-btn" onClick={() => modal('disconnect')}>
            断开项目目录
          </button>
        </div>
      )}
      <h4>来源与版本</h4>
      {d.assets
        .filter((a) => a.origin !== 'report')
        .map((a) => (
          <button
            className="line"
            key={a.id}
            onClick={() => side('details', { id: a.id })}
            disabled={a.blocked}
          >
            <Glyph type={a.type} />
            <span className="ellipsis">{a.file || a.name}</span>
            <span className="grow" />
            <small>{a.blocked ? '已撤权' : 'v' + a.version}</small>
          </button>
        ))}
    </div>
  )
}
const panels = [
  ['assets', '资产', '项目资产'],
  ['links', '关系', '数据关系'],
  ['sources', '来源', '来源与版本'],
  ['activity', '记录', '任务记录']
]
export function Inspector({ width, compact }) {
  const d = useData(),
    s = useAppStore((s) => s.side)
  const proof = activeProof(d, s)
  const liveTask = useAppStore((s) => s.session?.task)
  const askGroup = () => {
    openTab(proof.task)
    const current = get().session
    const follow =
      current?.task === proof.task && current.call
        ? { session: { ...current, keyboard: true } }
        : {}
    set({ drawer: '', editorRequest: { task: proof.task, prefix: '这一组' }, ...follow })
  }
  const mode = s.mode,
    selected =
      mode === 'details' || mode === 'source'
        ? 'assets'
        : mode === 'proof' || mode === 'preview'
          ? 'activity'
          : mode
  const title =
    {
      details: '资料详情',
      proof: '核对明细',
      preview: '结果预览',
      source: d.byId[s.id]?.type === 'doc' ? '原文上下文' : '引用版本'
    }[mode] || panels.find((x) => x[0] === mode)?.[2]
  return (
    <aside
      className={'inspector ' + (compact ? 'drawer' : '')}
      style={{ width: 'var(--right-size, ' + width + 'px)' }}
    >
      {!compact && <Resize right />}
      <div className="inspector-tabs">
        {panels.map(([code, name, label]) => (
          <button
            key={code}
            className="panel-switch"
            aria-label={label}
            aria-pressed={selected === code}
            title={label}
            onClick={() => side(code)}
          >
            {name}
          </button>
        ))}
        <span className="grow" />
        <IconButton label="收起资料栏" hint="资料栏  ⌘⇧B" onClick={toggleRight}>
          <SidebarToggleIcon side="right" />
        </IconButton>
      </div>
      <RightSidebarPanelCard activityBarPosition="top">
        {mode === 'assets' ? (
          <Assets />
        ) : (
          <>
            <div className="inspector-heading">
              <strong>{title}</strong>
              <span className="grow" />
              <IconButton icon={X} label="返回资产树" onClick={() => side()} />
            </div>
            {mode === 'details' && <Details asset={d.byId[s.id]} />}
            {mode === 'sources' && <Sources />}
            {mode === 'source' && d.byId[s.id] && (
              <>
                <div className="proof-title">
                  {d.byId[s.id].name} · v{s.version}
                </div>
                <Records
                  key={s.id + ':' + s.version + ':' + s.locate}
                  compact
                  asset={d.byId[s.id]}
                  version={s.version}
                  locate={s.locate}
                />
              </>
            )}
            {mode === 'proof' && (
              <>
                <div className="proof-title">
                  <b>{s.answer.title}</b>
                  <p>
                    {s.answer.ids
                      .map((k) => d.byId[k]?.name + ' v' + s.answer.versions[k])
                      .join(' ↔ ')}
                  </p>
                  {proof?.answer.stale ? (
                    <small className="warning">来自历史版本</small>
                  ) : (
                    proof &&
                    (!d.orca || liveTask === proof.task) &&
                    s.group !== undefined &&
                    d.tasks.some((t) => t.id === proof.task && !t.archived) && (
                      <button className="text-btn" onClick={askGroup}>
                        追问这一组
                      </button>
                    )
                  )}
                </div>
                <Records
                  key={s.turn + String(s.group)}
                  compact
                  proof={s.turn}
                  preview={s.preview}
                  group={s.group}
                />
              </>
            )}
            {mode === 'links' && (
              <div className="details-view scroll">
                <button className="secondary" onClick={() => graph()}>
                  <Workflow size={15} />
                  打开画布
                </button>
                <h4>表间关系 · {d.links.length}</h4>
                {d.links.map((l) => (
                  <button
                    className="link-item"
                    key={l.id}
                    onClick={() => modal('relation', { edge: l })}
                  >
                    <b>
                      {d.byId[l.a].name} → {d.byId[l.b].name}
                    </b>
                    <span>
                      {l.key} · {l.valid ? l.cardinality : l.guess ? '待核对' : '需复核'}
                    </span>
                  </button>
                ))}
                <button className="text-btn" onClick={() => modal('relation')}>
                  <Plus size={14} />
                  建立关联
                </button>
              </div>
            )}
            {mode === 'activity' && (
              <div className="details-view scroll">
                {d.previews.map((x) => (
                  <button
                    key={x.id}
                    className="link-item"
                    onClick={() => side('preview', { job: x.id })}
                  >
                    <b>{x.answer?.title || 'SkyLive'}</b>
                    <span>
                      {x.status === 'ready'
                        ? '等待采用'
                        : x.status === 'running'
                          ? '正在分析'
                          : '已中断'}
                    </span>
                  </button>
                ))}
                {!d.turns.length && (
                  <p>{d.orca ? '分析结果将显示在这里。' : '分析完成后可在这里回到原任务。'}</p>
                )}
                {d.turns
                  .slice()
                  .reverse()
                  .map((t) => (
                    <button className="link-item" key={t.id} onClick={() => openTab(t.task)}>
                      <b className="ellipsis">
                        {t.answer.kind === 'chat' ? plain(t.question) : t.answer.title}
                      </b>
                      <span>{d.tasks.find((task) => task.id === t.task)?.name}</span>
                    </button>
                  ))}
              </div>
            )}
            {mode === 'preview' && <Preview job={s.job} />}
          </>
        )}
      </RightSidebarPanelCard>
    </aside>
  )
}
