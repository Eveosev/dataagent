import { useState } from 'react'
import {
  AtSign,
  SquarePen,
  Info,
  RefreshCw,
  Workflow,
  ChevronDown,
  ArrowUpRight
} from 'lucide-react'
import { Records } from './Records'
import { ResponseCard, Question } from './Response'
import { Glyph, IconButton, Menu, info, originName, longDate } from '../ui'
import { useData, guard, newTask, side, modal, reference, openTab, graph } from '../store'

export function AssetPage({ asset: a }) {
  const hosted = useData().orca
  const [history, choose] = useState(null)
  const v = history || a.version
  const report = a.type === 'report'
  return (
    <div className="asset-page">
      <div className="toolbar">
        <Glyph type={a.type} />
        <b className="ellipsis">{a.name}</b>
        {!report && (
          <Menu
            items={Array.from({ length: a.version }, (_, i) => [
              'v' + (a.version - i) + (i === 0 ? ' · 当前版本' : ''),
              null,
              () => choose(i ? a.version - i : null),
              { active: a.version - i === v }
            ])}
          >
            <button className="version-pill">
              v{v}
              <ChevronDown size={12} />
            </button>
          </Menu>
        )}
        <span className="grow" />
        <IconButton
          icon={Info}
          label="查看详情"
          hint
          onClick={() => side('details', { id: a.id })}
        />
        {!report && (
          <IconButton
            icon={RefreshCw}
            label="从来源更新"
            hint
            onClick={() => modal(a.origin === 'fde' ? 'discover' : 'import', { update: a.id })}
          />
        )}
        <IconButton
          icon={AtSign}
          label={hosted ? '复制引用' : '引用资料'}
          hint
          onClick={() => reference(a.id)}
        >
          {hosted && <span>复制引用</span>}
        </IconButton>
        {!hosted && (
          <button className="primary small" onClick={() => guard(() => newTask([a.id]))}>
            <SquarePen size={13} />
            {report ? '复用成果' : '新对话分析'}
          </button>
        )}
      </div>
      {report ? (
        <div className="scroll report-view">
          <div className="chat-width">
            <div className="report-head">
              <b>分析成果</b>
              <small>保存于 {longDate(a.created)}</small>
              <button className="text-btn" onClick={() => openTab(a.task)}>
                {hosted ? '查看分析' : '原任务'}
                <ArrowUpRight size={13} />
              </button>
            </div>
            <Question text={a.question} />
            <ResponseCard
              turn={{
                id: a.turn,
                task: a.task,
                answer: { ...a.answer, stale: a.stale },
                question: a.question,
                created: a.created
              }}
              saved
            />
          </div>
        </div>
      ) : (
        <>
          <div className="file-context">
            <span className="ellipsis">
              {originName(a)} · {a.file}
            </span>
            {v === a.version ? (
              <small>{info(a)}</small>
            ) : (
              <small className="warning">历史版本 · 新分析将使用 v{a.version}</small>
            )}
            <button onClick={() => graph()}>
              <Workflow size={13} />
              查看关系
            </button>
          </div>
          {a.type === 'schema' && (
            <div className="warning-box">仅有字段结构，取得明细后才能进行统计或跨表计算。</div>
          )}
          {a.warnings?.map((w) => (
            <div className="warning-box" key={w}>
              {w}
            </div>
          ))}
          <Records key={v} asset={a} version={v} />
        </>
      )}
    </div>
  )
}
