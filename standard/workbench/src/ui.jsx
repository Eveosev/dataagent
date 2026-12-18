import { useEffect, useState } from 'react'
import {
  MessageSquare,
  FileText,
  Database,
  Table2,
  Workflow,
  ChartNoAxesCombined,
  FileChartColumn,
  ChevronDown,
  Check,
  LoaderCircle,
  TriangleAlert
} from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator
} from '@orca/components/ui/dropdown-menu'
import {
  ContextMenu,
  ContextMenuTrigger,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator
} from '@orca/components/ui/context-menu'
import { Dialog, DialogContent, DialogTitle, DialogDescription } from '@orca/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@orca/components/ui/tooltip'
import { guard, modal } from './store'
import { request } from './api'

export const icons = {
  doc: FileText,
  schema: Database,
  report: FileChartColumn,
  table: Table2,
  graph: Workflow,
  task: MessageSquare
}
export const iconType = (id, d) => (id === 'graph' ? 'graph' : d.byId[id]?.type || 'task')
export function Glyph({ type, size = 15, ...props }) {
  const Icon = icons[type] || ChartNoAxesCombined
  return <Icon size={size} className={'glyph ' + type} aria-hidden {...props} />
}
export function IconButton({
  icon: Icon,
  label,
  size = 15,
  active = false,
  children,
  className = '',
  hint,
  ...props
}) {
  const btn = (
    <button
      aria-label={label}
      type="button"
      className={'icon-btn ' + className + (active ? ' selected' : '')}
      {...props}
    >
      {Icon && <Icon size={size} aria-hidden />}
      {children}
    </button>
  )
  return props.disabled || !hint ? (
    btn
  ) : (
    <Tooltip>
      <TooltipTrigger asChild>{btn}</TooltipTrigger>
      <TooltipContent>{hint === true ? label : hint}</TooltipContent>
    </Tooltip>
  )
}
export function Menu({
  items,
  children,
  context = false,
  align = 'start',
  side = 'bottom',
  onOpenChange
}) {
  const [Root, Trigger, Content, Item, Separator] = context
    ? [ContextMenu, ContextMenuTrigger, ContextMenuContent, ContextMenuItem, ContextMenuSeparator]
    : [
        DropdownMenu,
        DropdownMenuTrigger,
        DropdownMenuContent,
        DropdownMenuItem,
        DropdownMenuSeparator
      ]
  if (!items?.length) return children
  return (
    <Root onOpenChange={onOpenChange}>
      <Trigger asChild>{children}</Trigger>
      <Content className="da-menu" {...(!context ? { side, align, sideOffset: 5 } : {})}>
        {items.filter(Boolean).map((row, i) => {
          if (row === '-') return <Separator key={i} />
          const [label, Icon, fn, opt = {}] = row
          return (
            <Item
              key={i}
              className={'da-menu-item ' + (opt.danger ? 'danger' : '')}
              disabled={!!opt.disabled}
              onSelect={() => guard(fn)}
            >
              {Icon && <Icon size={14} />}
              <span className="flex-1">{label}</span>
              {opt.shortcut && <small>{opt.shortcut}</small>}
              {opt.active && <Check size={14} />}
            </Item>
          )
        })}
      </Content>
    </Root>
  )
}
export function Modal({
  title,
  subtitle,
  width = 480,
  onClose,
  children,
  disabled = false,
  className = ''
}) {
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !disabled) (onClose || (() => modal(null)))()
      }}
    >
      <DialogContent
        className={'da-dialog ' + className}
        style={{ width: 'min(' + width + 'px, calc(100vw - 28px))', maxWidth: 'none' }}
        showCloseButton={!disabled}
      >
        <div className="dialog-head">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className={subtitle ? 'dialog-desc' : 'sr-only'}>
            {subtitle || title}
          </DialogDescription>
        </div>
        {children}
      </DialogContent>
    </Dialog>
  )
}
export function RowButton({ icon: Icon, children, ...props }) {
  return (
    <button className="subtle" type="button" {...props}>
      {Icon && <Icon size={14} />}
      {children}
    </button>
  )
}
import { nfmt } from './numbers'
export { nfmt }
export const originName = (a) =>
  a.origin === 'fde' ? 'FDE 探查' : a.origin === 'report' ? '分析成果' : '导入资料'
export const info = (a) =>
  a.blocked
    ? '访问受限'
    : a.type === 'table'
      ? nfmt(a.count) + ' 行 · ' + a.headers.length + ' 列'
      : a.type === 'schema'
        ? a.count + ' 个字段 · 仅结构'
        : a.type === 'doc'
          ? nfmt(a.count) + ' 行原文'
          : '来源 ' + a.count + ' 项'
export function ago(ms) {
  const n = Math.max(0, (Date.now() - ms) / 60000)
  return n < 1
    ? '刚刚'
    : n < 60
      ? Math.floor(n) + 'm'
      : n < 1440
        ? Math.floor(n / 60) + 'h'
        : Math.floor(n / 1440) + 'd'
}
export const clock = (ms) =>
  new Date(ms).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
export const longDate = (ms) => new Date(ms).toLocaleString('zh-CN', { hour12: false })
export const kindName = { number: '数值', date: '日期', text: '文本' }
export const ops = {
  count: '记录数',
  sum: '合计',
  avg: '平均值',
  median: '中位数',
  min: '最小值',
  max: '最大值',
  unique: '去重计数',
  missing: '缺失数',
  duplicate: '重复数'
}
export function useRequest(url, body, delay = 0) {
  const [state, setState] = useState({ loading: true })
  const serialized = JSON.stringify(body)
  useEffect(() => {
    let active = true
    const controller = new AbortController()
    setState({ loading: !!url })
    const fetchData = () =>
      request(url, body, { signal: controller.signal })
        .then((value) => active && setState({ value, url, serialized }))
        .catch((error) => active && setState({ error: error.message, url, serialized }))
    let timer
    if (url) {
      if (delay) timer = setTimeout(fetchData, delay)
      else fetchData()
    }
    return () => {
      active = false
      clearTimeout(timer)
      controller.abort()
    }
  }, [url, serialized, delay])
  return state.url === url && state.serialized === serialized ? state : { loading: !!url }
}
export function Wait({ state }) {
  return (
    <div className={'wait ' + (state.error ? 'danger' : '')}>
      {state.error ? (
        <TriangleAlert size={15} />
      ) : (
        <LoaderCircle size={15} className="animate-spin" />
      )}
      {state.error || '正在读取…'}
    </div>
  )
}
export function useSubmit() {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  const submit = async (fn) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await fn()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, setError, submit }
}
export const ErrorLine = ({ text }) =>
  text ? (
    <p role="alert" className="error-line">
      <TriangleAlert size={14} />
      {text}
    </p>
  ) : null
export function Choice({ options, value, onChange, placeholder, ...props }) {
  return (
    <div className="choice">
      <select value={value} onChange={(e) => onChange(e.target.value)} {...props}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((x) => {
          const [k, v] = Array.isArray(x) ? x : [x, x]
          return (
            <option key={k} value={k}>
              {v}
            </option>
          )
        })}
      </select>
      <ChevronDown size={13} />
    </div>
  )
}
