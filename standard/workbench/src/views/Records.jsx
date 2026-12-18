import { useState, useEffect } from 'react'
import { ArrowLeft, ArrowRight, Download, Search, Maximize2, Copy } from 'lucide-react'
import {
  useRequest,
  Wait,
  IconButton,
  nfmt,
  kindName,
  Glyph,
  info,
  originName,
  longDate
} from '../ui'
import { ReadingRules } from './Reading'
import { params, request } from '../api'
import { guard, plain, toast, openTab, useData, useAppStore, modal, reference } from '../store'

const position = (v) =>
  String(v).replace(/^CSV data records after header#row:(\d+)$/, '第 $1 条记录')
export function Table({ fields, rows, split = 0, highlight = -1, wrap = false }) {
  if (!fields?.length) return null
  return (
    <div className={'table-scroll ' + (wrap ? 'wrapped' : '')}>
      <table className="records">
        <thead>
          <tr>
            {fields.map((f, i) => (
              <th className={split && split === i ? 'join-field' : ''} key={i} title={f}>
                {f}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} data-hit={highlight === i || undefined}>
              {r.map((v, j) => (
                <td
                  key={j}
                  className={split && split === j ? 'join-field' : ''}
                  title={String(v ?? '')}
                >
                  {v === null || v === '' ? <span className="null-value">—</span> : String(v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="small-empty">无匹配记录</p>}
    </div>
  )
}

export function Records({
  asset,
  version,
  proof,
  preview = false,
  group,
  locate,
  compact = false
}) {
  const d = useData(),
    [q, search] = useState(''),
    [debounced, query] = useState('')
  const [offset, page] = useState(() => (locate == null ? 0 : Math.max(0, locate - 3)))
  const limit = compact ? 24 : 100
  const doc = asset?.type === 'doc'
  const route = d.id + (proof ? '/proof/' + proof : '/asset/' + asset.id)
  const filters = {
    version,
    q: debounced,
    preview,
    group: group ?? undefined,
    empty: group === null || undefined
  }
  const state = useRequest(route + '?' + params({ ...filters, offset, limit }))
  const value = state.value
  useEffect(() => {
    const id = setTimeout(() => {
      if (q !== debounced) {
        query(q)
        page(0)
      }
    }, 240)
    return () => clearTimeout(id)
  }, [q, debounced])
  useEffect(() => {
    page(locate == null ? 0 : Math.max(0, locate - 3))
  }, [group, locate, asset?.id, proof])
  const download = () => guard(() => request(route + '?' + params({ ...filters, export: true })))
  return (
    <div className="records-view">
      <div className="records-bar">
        {!proof && (
          <label className="tiny-search">
            <Search size={13} />
            <input
              aria-label="搜索内容"
              placeholder={doc ? '搜索原文' : '搜索数据'}
              value={q}
              onChange={(e) => search(e.target.value)}
            />
          </label>
        )}
        {proof && (
          <b className="ellipsis">{group === undefined ? '全部匹配行' : (group ?? '（空值）')}</b>
        )}
        <span className="grow" />
        {value && (
          <small>
            {nfmt(value.total)} {doc ? '行原文' : '行'}
          </small>
        )}
        <IconButton icon={Download} label="导出明细" hint onClick={download} />
        {compact && (
          <IconButton
            icon={Maximize2}
            label="展开明细"
            hint
            onClick={() =>
              modal('records', { props: { asset, version, proof, preview, group, locate } })
            }
          />
        )}
      </div>
      {!value ? (
        <Wait state={state} />
      ) : (
        <>
          {doc ? (
            <div className="source-lines">
              {value.rows.map(([loc, line], i) => (
                <div
                  className={'source-line ' + (!q && i + offset === locate ? 'hit' : '')}
                  key={i}
                >
                  <small>{loc}</small>
                  <span>{line || ' '}</span>
                  <IconButton
                    icon={Copy}
                    size={13}
                    label="复制原文"
                    onClick={() =>
                      guard(async () => {
                        await navigator.clipboard.writeText(line)
                        toast('原文已复制')
                      })
                    }
                  />
                </div>
              ))}
              {!value.rows.length && <div className="small-empty">没有找到原文</div>}
            </div>
          ) : proof && compact ? (
            <div className="evidence-list">
              {value.rows.map((r, i) => (
                <details key={offset + i} open={i === 0 || undefined}>
                  <summary>
                    <span>
                      原始位置 {position(r[0])}{' '}
                      {value.split > 0 ? ' ↔ ' + position(r[value.split]) : ''}
                    </span>
                    <small>#{offset + i + 1}</small>
                  </summary>
                  <dl className="meta-list">
                    {r.map((cell, j) => (
                      <div className={j === value.split ? 'source-split' : ''} key={j}>
                        <dt>{value.fields[j]}</dt>
                        <dd title={String(cell)}>
                          {cell === ''
                            ? '空值'
                            : j === 0 || j === value.split
                              ? position(cell)
                              : String(cell)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </details>
              ))}
              {value.total === 0 && <p className="small-empty">没有匹配的记录</p>}
            </div>
          ) : (
            <Table
              fields={value.fields}
              rows={value.rows}
              split={value.split}
              wrap={asset?.type === 'schema'}
            />
          )}
          {(value.total > limit || offset > 0) && (
            <div className="pager">
              <IconButton
                label="上一页"
                icon={ArrowLeft}
                disabled={!offset}
                onClick={() => page(Math.max(0, offset - limit))}
              />
              <span>
                {nfmt(offset + 1)}–{nfmt(Math.min(offset + limit, value.total))} /{' '}
                {nfmt(value.total)}
              </span>
              <IconButton
                label="下一页"
                icon={ArrowRight}
                disabled={offset + limit >= value.total}
                onClick={() => page(offset + limit)}
              />
            </div>
          )}
        </>
      )}
    </div>
  )
}

export function Details({ asset: a }) {
  const d = useData()
  const live = useAppStore((s) => s.session)
  if (!a || a.blocked) return <p className="small-empty">当前资料不可用</p>
  const links = d.links.filter((l) => l.a === a.id || l.b === a.id)
  const used = d.turns.filter((t) => t.answer.used?.includes(a.id)),
    r = a.receipt
  return (
    <div className="details-view scroll">
      <div className="detail-title">
        <Glyph type={a.type} size={17} />
        <b>{a.name}</b>
        <small>v{a.version}</small>
      </div>
      <p>{info(a)}</p>
      <div className="detail-actions">
        <button className="secondary" onClick={() => openTab(a.id)}>
          打开{a.type === 'report' ? '成果' : a.type === 'doc' ? '原文' : '资料'}
        </button>
        <button className="primary" onClick={() => reference(a.id)}>
          {d.orca && !live ? '复制引用' : '@ 引用'}
        </button>
      </div>
      <ReadingRules asset={a} />
      {a.type === 'table' && (
        <section className="meaning-panel">
          <div>
            <b>数据含义</b>
            <button className="text-btn" onClick={() => modal('meaning', { asset: a })}>
              {a.meaning ? '编辑说明' : '添加说明'}
            </button>
          </div>
          {a.meaning?.subject && <p>{a.meaning.subject}</p>}
          {a.meaning?.grain ? (
            <p>一行代表 · {a.meaning.grain}</p>
          ) : (
            <small>尚未说明每行代表的业务对象。</small>
          )}
          <small>
            {a.columns?.some((c) => c.candidate)
              ? '候选键 · ' +
                a.columns
                  .filter((c) => c.candidate)
                  .slice(0, 3)
                  .map((c) => c.name)
                  .join('、')
              : '没有单列能唯一定位所有记录'}
          </small>
        </section>
      )}
      <dl className="meta-list">
        <div>
          <dt>来源</dt>
          <dd>{originName(a)}</dd>
        </div>
        <div>
          <dt>{a.type === 'report' ? '原始问题' : '文件'}</dt>
          <dd>{a.type === 'report' ? plain(a.question) : a.file}</dd>
        </div>
        {a.sheet && (
          <div>
            <dt>{a.type === 'schema' ? '表名' : '工作表'}</dt>
            <dd>{a.sheet}</dd>
          </div>
        )}
        <div>
          <dt>加入时间</dt>
          <dd>{longDate(a.created)}</dd>
        </div>
        {a.reader?.kind === 'ai' && (
          <>
            <div>
              <dt>读取方式</dt>
              <dd>本机提取 · {a.reader.model}</dd>
            </div>
            <div>
              <dt>代码指纹</dt>
              <dd title={a.reader.codeHash}>{a.reader.codeHash.slice(0, 14)}</dd>
            </div>
          </>
        )}
        {a.fingerprint && (
          <div>
            <dt>内容指纹</dt>
            <dd title={a.fingerprint}>{a.fingerprint.slice(0, 14)}</dd>
          </div>
        )}
      </dl>
      {a.warnings?.map((w) => (
        <p key={w} className="caution">
          {w}
        </p>
      ))}
      {r && (
        <details className="source-receipt" open>
          <summary>FDE 探查凭据</summary>
          <dl className="meta-list">
            {[
              ['探查工具', r.engine],
              ['来源', r.selectedPath || r.path],
              ['范围', r.fields.join('、') || (a.type === 'schema' ? '仅结构' : '原文')],
              ['用途', r.purpose],
              ['来源身份', r.source_id],
              ['来源版本', r.revision],
              ['探查时间', longDate(r.read_at)],
              ['凭据校验', r.policy_digest?.slice(0, 16) || '—']
            ].map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <button className="text-btn danger" onClick={() => modal('revoke', { id: a.id })}>
            撤销本项目访问
          </button>
        </details>
      )}
      {a.columns && (
        <>
          <h4>字段 · {a.columns.length}</h4>
          {a.columns.map((c) => (
            <details key={c.name} className="column-profile">
              <summary>
                <span>{c.name}</span>
                <small>
                  {c.candidate ? '候选键 · ' : ''}
                  {kindName[c.kind]}
                </small>
              </summary>
              <p>
                非空去重 {nfmt(c.distinct)} · 缺失 {nfmt(c.missing)}
              </p>
              {c.examples.map((v, i) => (
                <div className="example-value" key={i}>
                  <span className="ellipsis">{v.value}</span>
                  <small>{nfmt(v.count)}</small>
                </div>
              ))}
            </details>
          ))}
        </>
      )}
      {links.length > 0 && (
        <>
          <h4>关联 · {links.length}</h4>
          {links.map((l) => (
            <button className="line" key={l.id} onClick={() => modal('relation', { edge: l })}>
              <Glyph type="graph" />
              {d.byId[l.a === a.id ? l.b : l.a].name}
              <small>{l.valid ? l.cardinality : '待核对'}</small>
            </button>
          ))}
        </>
      )}
      {used.length > 0 && (
        <>
          <h4>任务引用 · {used.length}</h4>
          {used.map((t) => (
            <button key={t.id} className="line" onClick={() => openTab(t.task)}>
              <Glyph type="task" />
              <span className="ellipsis">{t.answer.title}</span>
            </button>
          ))}
        </>
      )}
    </div>
  )
}
