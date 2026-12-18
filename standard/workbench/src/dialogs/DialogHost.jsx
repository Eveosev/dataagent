import { useState, useEffect } from 'react'
import {
  ArchiveRestore,
  ChevronRight,
  FolderOpen,
  Search,
  BookOpen,
  FileText,
  ChartLine
} from 'lucide-react'
import {
  useAppStore,
  guard,
  newProject,
  useData,
  modal,
  load,
  openTab,
  mutate,
  toast,
  side
} from '../store'
import { Modal, ErrorLine, Glyph, useSubmit, info } from '../ui'
import { Records } from '../views/Records'
import { ImportDialog } from './ImportDialog'
import { Relation, Conditions } from './AnalysisDialogs'
import { SettingsDialog, SkyDialog } from './Settings'

export function DialogHost() {
  const m = useAppStore((s) => s.modal)
  if (!m) return null
  const elements = {
    import: ImportDialog,
    discover: ImportDialog,
    relation: Relation,
    conditions: Conditions,
    project: NameDialog,
    rename: NameDialog,
    save: NameDialog,
    search: Finder,
    examples: Examples,
    revoke: Revoke,
    disconnect: Disconnect,
    meaning: Meaning,
    help: Help,
    licenses: Licenses,
    settings: SettingsDialog,
    sky: SkyDialog,
    endSky: SkyDialog
  }
  if (m.type === 'records')
    return (
      <Modal title="核对明细" width={1050} className="wide-records">
        <Records {...m.props} />
      </Modal>
    )
  const Component = elements[m.type]
  return Component ? <Component key={m.type} {...m} /> : null
}
export function Buttons({ busy, error, label = '确定', cancel, onClick, disabled, children }) {
  return (
    <>
      <ErrorLine text={error} />
      <div className="dialog-foot">
        {children}
        <button
          className="secondary"
          type="button"
          disabled={busy}
          onClick={cancel || (() => modal(null))}
        >
          取消
        </button>
        <button
          className="primary"
          disabled={busy || disabled}
          type={onClick ? 'button' : 'submit'}
          onClick={onClick}
        >
          {busy ? '处理中…' : label}
        </button>
      </div>
    </>
  )
}
function NameDialog({ type, name = '', id, turn }) {
  const [value, change] = useState(name)
  const job = useSubmit()
  async function handle() {
    if (type === 'project') await newProject({ name: value })
    if (type === 'rename') await mutate('rename/' + id, { name: value })
    if (type === 'save') {
      await mutate('save/' + turn, { name: value })
      side('assets')
      toast('成果已保存，可在新对话中通过 @ 引用。')
    }
    modal(null)
  }
  return (
    <Modal
      title={{ project: '新建项目', save: '保存为成果', rename: '重命名' }[type]}
      width={420}
      subtitle={
        type === 'save'
          ? '保留原问题、数据版本、分析条件和依据。'
          : type === 'project'
            ? '每个项目有独立的资料、关系和任务。'
            : null
      }
    >
      <form
        className="dialog-form"
        onSubmit={(e) => {
          e.preventDefault()
          job.submit(handle)
        }}
      >
        <label>
          名称
          <input
            maxLength="100"
            autoFocus
            value={value}
            placeholder={type === 'project' ? '输入项目名称' : '输入名称'}
            onFocus={(e) => e.target.select()}
            onChange={(e) => change(e.target.value)}
          />
        </label>
        <Buttons
          {...job}
          disabled={!value.trim()}
          label={type === 'project' ? '创建项目' : '保存'}
        />
      </form>
    </Modal>
  )
}
function Meaning({ asset }) {
  const job = useSubmit()
  const [subject, setSubject] = useState(asset.meaning?.subject || '')
  const [grain, setGrain] = useState(asset.meaning?.grain || '')
  const save = async () => {
    await mutate('meaning/' + asset.id, { subject, grain, version: asset.version })
    modal(null)
    toast('已保存这版资料的说明。')
  }
  return (
    <Modal title="说明数据含义" subtitle={asset.name + ' · v' + asset.version}>
      <form
        className="dialog-form"
        onSubmit={(e) => {
          e.preventDefault()
          job.submit(save)
        }}
      >
        <label>
          业务对象
          <input
            maxLength={80}
            autoFocus
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="这份表记录什么对象？"
          />
        </label>
        <label>
          一行代表什么
          <input
            maxLength={200}
            value={grain}
            onChange={(e) => setGrain(e.target.value)}
            placeholder="描述每一行对应的对象或事件，以及记录频率"
          />
        </label>
        <p className="muted">
          说明会出现在画布和关联核对中。更新数据后需重新确认。说明不会自动改变计算方式。
        </p>
        <Buttons {...job} label="保存说明" />
      </form>
    </Modal>
  )
}
function Disconnect() {
  const job = useSubmit(),
    d = useData()
  return (
    <Modal
      title="断开项目目录"
      subtitle={
        '断开「' +
        d.registryName +
        '」后，来自该目录的资料、证据和成果会在本项目中锁定。目录上的授权保持原样。'
      }
    >
      <Buttons
        {...job}
        label="确认断开"
        onClick={() =>
          job.submit(async () => {
            await mutate('disconnect')
            modal(null)
            side('assets')
          })
        }
      />
    </Modal>
  )
}
function Revoke({ id }) {
  const d = useData(),
    a = d.byId[id],
    job = useSubmit()
  return (
    <Modal
      title="撤销本项目访问"
      subtitle={
        '「' +
        a.name +
        '」的所有版本及依赖它的历史回答、成果和导出会在本工作区锁定。外部授权与原文件保持不变。'
      }
    >
      <Buttons
        {...job}
        label="确认撤销"
        onClick={() =>
          job.submit(async () => {
            await mutate('revoke/' + id)
            modal(null)
            side('assets')
          })
        }
      />
    </Modal>
  )
}
function Finder({ scope = 'all' }) {
  const d = useData(),
    [key, search] = useState(''),
    [index, highlight] = useState(0)
  const items = [
    ...d.projects
      .filter(() => scope === 'all')
      .map((p) => ({ name: p.name, kind: '项目', type: 'graph', fn: () => load(p.id) })),
    ...d.projects
      .filter((p) => scope !== 'archive' || p.id === d.id)
      .flatMap((p) =>
        p.tasks
          .filter((t) => !!t.archived === (scope === 'archive'))
          .map((t) => ({
            name: t.name,
            kind: p.name,
            type: 'task',
            fn: async () => {
              if (t.archived) await mutate('archive/' + t.id + '?archived=false')
              if (p.id !== d.id) await load(p.id, t.id)
              else openTab(t.id)
            }
          }))
      ),
    ...d.assets
      .filter((a) => scope === 'all' && !a.blocked)
      .map((a) => ({ name: a.name, kind: info(a), type: a.type, fn: () => openTab(a.id) }))
  ].filter((x) => x.name.toLowerCase().includes(key.trim().toLowerCase()))
  const run = (i) =>
    guard(async () => {
      await items[i].fn()
      modal(null)
    })
  return (
    <Modal title={{ all: '搜索', tasks: '任务', archive: '已归档的任务' }[scope]} width={540}>
      <div className="finder">
        <label>
          <Search size={15} />
          <input
            autoFocus
            placeholder={scope === 'all' ? '搜索项目、任务和资料' : '搜索任务名称'}
            value={key}
            onChange={(e) => {
              search(e.target.value)
              highlight(0)
            }}
            onKeyDown={(e) => {
              if (!items.length) return
              if (e.key === 'Enter') run(index)
              else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault()
                const i = (items.length + index + (e.key === 'ArrowUp' ? -1 : 1)) % items.length
                highlight(i)
                document
                  .querySelector('[data-find="' + i + '"]')
                  ?.scrollIntoView({ block: 'nearest' })
              }
            }}
          />
        </label>
        <div className="choices scroll">
          {items.map((x, i) => (
            <button
              key={i}
              data-find={i}
              className={i === index ? 'active' : ''}
              onMouseMove={() => highlight(i)}
              onClick={() => run(i)}
            >
              <Glyph type={x.type} />
              <span className="ellipsis">{x.name}</span>
              <small>{x.kind}</small>
              {scope === 'archive' && <ArchiveRestore size={14} />}
            </button>
          ))}
          {!items.length && <p className="small-empty">没有匹配的内容</p>}
        </div>
      </div>
    </Modal>
  )
}
function Examples() {
  const d = useData(),
    job = useSubmit()
  return (
    <Modal
      title="打开示例项目"
      subtitle="示例使用独立的合成资料，打开后可以继续提问、核对或导入新资料。"
      disabled={job.busy}
    >
      <div className="example-choices">
        {d.examples.map((name, i) => {
          const Icon = [BookOpen, ChartLine, FileText][i] || FolderOpen
          return (
            <button
              key={i}
              disabled={job.busy}
              onClick={() => job.submit(() => newProject({ example: i }))}
            >
              <Icon size={19} />
              <span>
                <b>{name}</b>
                <small>
                  {
                    [
                      '关联两张表，追查来源并复用成果',
                      '按时间汇总，排查缺失和核对日志',
                      '跨文档检索，回到原文上下文'
                    ][i]
                  }
                </small>
              </span>
              <ChevronRight size={14} />
            </button>
          )
        })}
        {job.busy && <p>正在打开项目并核对资料…</p>}
        <ErrorLine text={job.error} />
      </div>
    </Modal>
  )
}
function Licenses() {
  const [text, setText] = useState('正在读取…')
  useEffect(() => {
    fetch('/static/notices.txt')
      .then((r) => r.text())
      .then(setText)
      .catch(() => setText('打开失败'))
  }, [])
  return (
    <Modal title="开源许可" width={720}>
      <pre
        className="scroll"
        style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize: 12 }}
      >
        {text}
      </pre>
    </Modal>
  )
}
function Help() {
  return (
    <Modal title="DataAgent 使用帮助" width={520}>
      <div className="help scroll">
        <p>
          每个项目独立保存数据、对话和成果。可从文件开始，或使用 FDE Harness
          选择授权字段。文件加入后在后台读取，已就绪的资料可以直接引用。双击画布节点打开表，单击连线核对关联。
        </p>
        <p>
          在对话中输入 @，选择资料后按字段提问。试试「查看前 4
          行原始记录」或「按月统计记录数」。如果有多个日期字段，或需要区分累计读数和时段用量，可以直接在对话中确认，在资料详情中更改。
        </p>
        <p>
          点「条件」指定计算方式，或在结果下点「调整条件」修改分组和筛选。点图表或「核对明细」查看来源。保存为成果后，其他任务也能引用。
        </p>
        <dl className="meta-list">
          {[
            ['搜索', '⌘ K'],
            ['新建对话', '⌘ N'],
            ['导入资料', '⌘ O'],
            ['项目栏 / 资料栏', '⌘ B / ⌘ ⇧ B'],
            ['关系画布', '⌘ 0'],
            ['分屏', '⌘ \\'],
            ['关闭标签', '⌘ W'],
            ['输入换行', '⇧ Enter']
          ].map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <button className="text-btn" onClick={() => modal('examples')}>
          打开示例项目
          <ChevronRight size={14} />
        </button>
        <a className="text-btn" href="/static/notices.txt" download="DataAgent-Licenses.txt">
          开源组件许可
        </a>
      </div>
    </Modal>
  )
}
