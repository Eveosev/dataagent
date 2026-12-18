import { useState } from 'react'
import {
  ArrowRightLeft,
  CheckCircle,
  TriangleAlert,
  Plus,
  X,
  LoaderCircle,
  Link2
} from 'lucide-react'
import {
  Modal,
  Choice,
  IconButton,
  ErrorLine,
  ops,
  useRequest,
  useSubmit,
  nfmt,
  kindName
} from '../ui'
import { useData, get, modal, mutate, newTask, openTab, send, refToken, toast } from '../store'
import { Buttons } from './DialogHost'
import { liveAsk } from '../live/actions'

const Select = ({ label, ...props }) => (
  <label className="form-field">
    {label}
    <Choice aria-label={label} {...props} />
  </label>
)
export function Relation({ edge, a, b }) {
  const d = useData(),
    job = useSubmit()
  const list = d.assets.filter((x) => x.type === 'table' && !x.blocked)
  const initial =
    edge || d.links.find((e) => a && b && [e.a, e.b].includes(a) && [e.a, e.b].includes(b))
  const [left, leftId] = useState(initial?.a || a || list[0]?.id),
    [right, rightId] = useState(initial?.b || b || list.find((x) => x.id !== left)?.id)
  const A = d.byId[left],
    B = d.byId[right]
  const common = A?.headers?.find((k) => B?.headers?.includes(k))
  const [first, keyA] = useState(initial?.key || common || A?.headers?.[0] || '')
  const [second, keyB] = useState(initial?.rightKey || common || B?.headers?.[0] || '')
  const [checked, agree] = useState(false)
  const ok = A?.type === 'table' && B?.type === 'table' && left !== right && first && second
  const fields = { a: left, b: right, key: first, rightKey: second }
  const audit = useRequest(ok ? d.id + '/relation' : null, fields)
  const result = audit.value
  const active =
    result &&
    result.a === left &&
    result.b === right &&
    result.key === first &&
    result.rightKey === second
  function choose(l, r) {
    const a = d.byId[l],
      b = d.byId[r],
      found = a.headers.find((k) => b.headers.includes(k))
    leftId(l)
    rightId(r)
    keyA(found || a.headers[0])
    keyB(found || b.headers[0])
    agree(false)
  }
  const swap = () => {
    leftId(right)
    rightId(left)
    keyA(second)
    keyB(first)
    agree(false)
  }
  const commit = () =>
    job.submit(async () => {
      await mutate('relation', { ...fields, confirm: true, versions: result.versions })
      modal(null)
      toast('关联已确认，可在同一问题中引用两张表。')
    })
  const remove = () =>
    job.submit(async () => {
      await mutate('unlink/' + initial.id)
      modal(null)
      toast('已撤销关联，旧回答保留原始依据。')
    })
  const want = A?.type === 'schema' || B?.type === 'schema'
  const options = list.map((a) => [a.id, a.name])
  return (
    <Modal title="核对表间关系" subtitle="保留主表的每一行，每行匹配补充表的一条记录。" width={620}>
      <div className="dialog-form scroll">
        {want || list.length < 2 ? (
          <p className="warning-box">
            {want ? '只有建表声明，无法核对唯一性与匹配率。' : '请先加入两张有记录的表。'}
          </p>
        ) : (
          <>
            <div className="join-picker">
              <div>
                <Select
                  label="主表 · 保留每一行"
                  options={options.filter((x) => x[0] !== right)}
                  value={left}
                  onChange={(x) => choose(x, right)}
                />
                <Select
                  label="主表关联字段"
                  options={A?.headers || []}
                  value={first}
                  onChange={(x) => {
                    keyA(x)
                    agree(false)
                  }}
                />
              </div>
              <IconButton icon={ArrowRightLeft} label="交换方向" hint onClick={swap} />
              <div>
                <Select
                  label="补充表 · 键需唯一"
                  options={options.filter((x) => x[0] !== left)}
                  value={right}
                  onChange={(x) => choose(left, x)}
                />
                <Select
                  label="补充表关联字段"
                  options={B?.headers || []}
                  value={second}
                  onChange={(x) => {
                    keyB(x)
                    agree(false)
                  }}
                />
              </div>
            </div>
            {(A?.meaning || B?.meaning) && (
              <div className="meaning-panel">
                {[A, B].map((a) => (
                  <p key={a.id}>
                    {a.name} ·{' '}
                    {a.meaning?.grain
                      ? '一行代表 ' + a.meaning.grain
                      : a.meaning?.subject || '未填写每行含义'}
                  </p>
                ))}
              </div>
            )}
            {audit.loading && (
              <div className="wait">
                <LoaderCircle size={15} className="animate-spin" />
                正在核对…
              </div>
            )}
            <ErrorLine text={audit.error} />
            {active && (
              <div className={'audit ' + (result.valid ? 'pass' : 'fail')}>
                <b>
                  {result.valid ? <CheckCircle size={15} /> : <TriangleAlert size={15} />}
                  {result.valid ? '可以建立 ' + result.cardinality + ' 关联' : '暂时不能关联'}
                </b>
                <div className="audit-stats">
                  <span>
                    匹配行数{' '}
                    <strong>
                      {nfmt(result.matched)} / {nfmt(result.total)}
                    </strong>
                  </span>
                  <span>
                    重复键 <strong>{result.repeated}</strong>
                  </span>
                  <span>
                    空键 <strong>{result.empty}</strong>
                  </span>
                </div>
                <p>{result.rule}</p>
                {!!result.sampleDuplicates.length && (
                  <p>重复示例 · {result.sampleDuplicates.join('、')}</p>
                )}
                {!!result.sampleMissing.length && (
                  <p>未匹配示例 · {result.sampleMissing.join('、')}</p>
                )}
              </div>
            )}
            {active && result.valid && (
              <label className="checkline confirm-check">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => agree(e.target.checked)}
                />
                我确认两侧字段含义相同，并保留「{A.name}」的 {nfmt(A.count)} 行
              </label>
            )}
          </>
        )}
      </div>
      <ErrorLine text={job.error} />
      <div className="dialog-foot">
        {initial && !initial.guess && (
          <button className="text-btn danger" disabled={job.busy} onClick={remove}>
            撤销确认
          </button>
        )}
        <span className="grow" />
        <button className="secondary" onClick={() => modal(null)}>
          取消
        </button>
        <button
          className="primary"
          disabled={!active || !result.valid || !checked || job.busy || !ok}
          onClick={commit}
        >
          确认关联
        </button>
      </div>
    </Modal>
  )
}
const comparators = [
  ['=', '等于'],
  ['!=', '不等于'],
  ['>', '大于'],
  ['>=', '至少'],
  ['<', '小于'],
  ['<=', '至多'],
  ['~', '包含'],
  ['empty', '为空'],
  ['present', '非空']
]
export function Conditions({ task, ids = [], used = [], plan }) {
  const d = useData(),
    job = useSubmit()
  const tables = d.assets.filter((a) => a.type === 'table' && !a.blocked)
  const [primary, setPrimary] = useState(
    ids.find((k) => tables.some((a) => a.id === k)) || tables[0]?.id
  )
  const [extra, setExtra] = useState(
    ids.filter((k) => k !== primary && d.byId[k]?.type === 'table')[0] || ''
  )
  const [opts, change] = useState(
    plan || { op: 'count', field: '', group: '', bucket: '', filters: [] }
  )
  const link =
    extra && d.links.find((l) => [l.a, l.b].includes(primary) && [l.a, l.b].includes(extra))
  const a = d.byId[link?.a || primary],
    b = d.byId[link?.b || extra]
  const list = [...(a?.columns || [])]
  if (b && link?.valid)
    for (const c of b.columns) {
      if (c.name === link.rightKey && c.name === link.key) continue
      let name = c.name
      while (list.some((f) => f.name.toLowerCase() === name.toLowerCase()))
        name = b.name + '.' + name
      list.push({ ...c, name })
    }
  const numeric = ['avg', 'min', 'max', 'sum', 'median'].includes(opts.op)
  const columns = list.map((c) => [c.name, c.name + ' · ' + kindName[c.kind]])
  const isDate = list.find((c) => c.name === opts.group)?.kind === 'date'
  const setPlan = (updates) => change((prev) => ({ ...prev, ...updates }))
  const updateFilter = (i, v) =>
    setPlan({ filters: opts.filters.map((x, j) => (j === i ? { ...x, ...v } : x)) })
  const allowed =
    primary &&
    (!extra || link?.valid) &&
    (!opts.group || list.some((c) => c.name === opts.group)) &&
    (opts.op === 'count' ||
      list.some((c) => c.name === opts.field && (!numeric || c.kind === 'number'))) &&
    opts.filters.every(
      (f) =>
        list.some((c) => c.name === f.key) &&
        (['empty', 'present'].includes(f.cmp) || f.value.trim())
    )
  const range = useRequest(
    allowed ? d.id + '/coverage' : null,
    allowed ? { ids: [a.id, ...(b ? [b.id] : [])], plan: opts } : undefined,
    165
  )
  const issue = range.error || range.value?.issue,
    coverage = range.value
  const run = async () => {
    const docs = used.filter((k) => d.byId[k]?.type === 'doc')
    const keys = [a.id, ...(b ? [b.id] : []), ...docs]
    const q =
      keys.map(refToken).join(' ') +
      ' ' +
      [
        opts.group &&
          '按' +
            opts.group +
            ({ day: '（日）', month: '（月）', quarter: '（季度）', year: '（年）' }[opts.bucket] ||
              ''),
        opts.field,
        ops[opts.op],
        ...opts.filters.map(
          (f) => f.key + ' ' + comparators.find((x) => x[0] === f.cmp)[1] + ' ' + f.value
        )
      ]
        .filter(Boolean)
        .join(' · ')
    const target = task || (await newTask())
    openTab(target)
    if (get().session?.task === target) await liveAsk(target, q, null, { ids: keys, plan: opts })
    else await send(target, q, { ids: keys, plan: opts })
    modal(null)
  }
  return (
    <Modal
      title="分析条件"
      subtitle={
        task && get().session?.task === task
          ? '本次将在 SkyLive 中预览，采用后写入对话。'
          : '每次执行生成一条新回答，保留当前选择和资料版本。'
      }
      width={610}
    >
      <div className="dialog-form scroll">
        {!tables.length ? (
          <p>项目中没有可以计算的表。请先导入明细。</p>
        ) : (
          <>
            <div className="form-pair">
              <Select
                label="分析资料"
                options={tables.map((x) => [x.id, x.name])}
                value={primary}
                onChange={(x) => {
                  setPrimary(x)
                  setExtra('')
                  setPlan({ field: '', group: '', bucket: '', filters: [] })
                }}
              />
              <Select
                label="关联资料"
                options={tables.filter((x) => x.id !== primary).map((x) => [x.id, x.name])}
                placeholder="不关联"
                value={extra}
                onChange={setExtra}
              />
            </div>
            {extra &&
              (link?.valid ? (
                <p className="muted">
                  {a.name} → {b.name} · {link.key} · {link.cardinality}
                </p>
              ) : (
                <button
                  className="text-btn warning"
                  onClick={() => modal('relation', { a: primary, b: extra })}
                >
                  <Link2 size={14} />
                  请先核对两张表的关联
                </button>
              ))}
            <div className="form-pair">
              <Select
                label="计算方式"
                options={Object.entries(ops)}
                value={opts.op}
                onChange={(op) => setPlan({ op, field: op === 'count' ? '' : opts.field })}
              />
              <Select
                label="统计字段"
                options={columns.filter((_, i) => !numeric || list[i].kind === 'number')}
                placeholder={opts.op === 'count' ? '全部记录' : '选择字段'}
                disabled={opts.op === 'count'}
                value={opts.field}
                onChange={(field) => setPlan({ field })}
              />
              <Select
                label="分组字段"
                options={columns}
                placeholder="不分组"
                value={opts.group}
                onChange={(group) => setPlan({ group, bucket: '' })}
              />
              <Select
                label="时间粒度"
                options={[
                  ['day', '日'],
                  ['month', '月'],
                  ['quarter', '季度'],
                  ['year', '年']
                ]}
                placeholder="按原始值"
                value={opts.bucket}
                disabled={!isDate}
                onChange={(bucket) => setPlan({ bucket })}
              />
            </div>
            <div className="section-label">
              筛选条件 · 全部满足
              <span className="grow" />
              <button
                className="text-btn"
                disabled={opts.filters.length >= 12}
                onClick={() =>
                  setPlan({
                    filters: [...opts.filters, { key: list[0].name, cmp: '=', value: '' }]
                  })
                }
              >
                <Plus size={13} />
                添加筛选
              </button>
            </div>
            {opts.filters.map((f, i) => (
              <div className="filter-row" key={i}>
                <Choice
                  aria-label="筛选字段"
                  options={columns}
                  value={f.key}
                  onChange={(key) => updateFilter(i, { key, value: '' })}
                />
                <Choice
                  aria-label="比较方式"
                  options={comparators}
                  value={f.cmp}
                  onChange={(cmp) => updateFilter(i, { cmp })}
                />
                <input
                  aria-label="筛选值"
                  placeholder="输入值"
                  disabled={['empty', 'present'].includes(f.cmp)}
                  value={f.value}
                  list={'filter-' + i}
                  onChange={(e) => updateFilter(i, { value: e.target.value })}
                />
                <datalist id={'filter-' + i}>
                  {list
                    .find((c) => c.name === f.key)
                    ?.examples.map((x, j) => (
                      <option key={j} value={x.value} />
                    ))}
                </datalist>
                <IconButton
                  icon={X}
                  label="移除筛选"
                  onClick={() => setPlan({ filters: opts.filters.filter((_, j) => j !== i) })}
                />
              </div>
            ))}
            <div className={'analysis-coverage ' + (issue ? 'warning' : '')} role="status">
              {!allowed
                ? '选择字段并补齐条件后，可以预览分析范围。'
                : issue ||
                  (!coverage ? (
                    '正在核对分析范围…'
                  ) : (
                    <>
                      <span>
                        匹配{' '}
                        <b>
                          {nfmt(coverage.matched)} / {nfmt(coverage.overall)}
                        </b>{' '}
                        行
                      </span>
                      {coverage.groups != null && <span>共 {nfmt(coverage.groups)} 组</span>}
                      {!!coverage.blank && <span>统计字段有 {nfmt(coverage.blank)} 行为空</span>}
                      {!coverage.matched && <span className="warning">没有符合条件的记录</span>}
                    </>
                  ))}
            </div>
          </>
        )}
      </div>
      <Buttons
        {...job}
        disabled={!allowed || !coverage || !!issue}
        label="运行分析"
        onClick={() => job.submit(run)}
      />
    </Modal>
  )
}
