import { useState, useRef, useCallback, useLayoutEffect, useEffect } from 'react'
import {
  AtSign,
  ArrowUp,
  AudioLines,
  ChevronDown,
  FileInput,
  LoaderCircle,
  Plus,
  ScanSearch,
  Settings2,
  Square,
  ShieldCheck
} from 'lucide-react'
import { NativeChatPromptEditor } from '@orca/components/native-chat/composer/editor/NativeChatPromptEditor'
import { NativeChatComposerEditorOwner } from '@orca/components/native-chat/composer/editor/native-chat-composer-editor-owner'
import { NativeChatComposerPrimaryButton } from '@orca/components/native-chat/composer/controls/NativeChatComposerPrimaryButton'
import { updateNativeChatComposerDraft } from '../host/drafts'
import { Glyph, IconButton, Menu, info, originName } from '../ui'
import {
  useAppStore,
  useData,
  guard,
  send,
  stopReply,
  layout,
  modal,
  get,
  set,
  refToken,
  activeProof,
  toast,
  side
} from '../store'
import { liveAsk } from '../live/actions'

export function Composer({ task, previous, recovery, activeRequest }) {
  const d = useData(),
    // Only project-prefixed scopes persist. A reading hint never enters the task draft.
    scope = recovery ? 'import:' + recovery.entry.id + ':' + task : d.id + '-' + task
  const input = useRef(null),
    composing = useRef(false)
  const pending = useAppStore(
      (s) =>
        recovery?.waiting || s.pending[task] || (s.session?.task === task && s.session.submitting)
    ),
    request = useAppStore((s) => s.editorRequest)
  const session = useAppStore((s) => s.session),
    live = session?.task === task
  const draft = useAppStore((s) => recovery?.entry.draft || s.ui.drafts[scope]?.text || '')
  const [value, setValue] = useState(draft),
    [picker, pick] = useState(null),
    [pos, highlight] = useState(0)
  const [stopping, setStopping] = useState(null),
    [over, hover] = useState(false)
  // Keep a user's explicit local-only choice when tabs or projects change.
  const selection = useAppStore((s) => s.ui.taskModes?.[task]) || (d.orca ? 'data' : 'auto')
  function choose(next) {
    if (get().data.id === d.id) layout({ taskModes: { ...get().ui.taskModes, [task]: next } })
  }
  const model = selection === 'assisted'
  const mode = model ? 'data' : selection
  const canStop = !!activeRequest && !live && !recovery
  const inspected = useAppStore((s) => s.side),
    target = activeProof(d, inspected, task)
  const assets = d.assets.filter((a) => !a.blocked)
  const options = picker
    ? assets.filter(
        (a) =>
          a.name.toLowerCase().includes(picker.query.toLowerCase()) ||
          a.file.toLowerCase().includes(picker.query.toLowerCase())
      )
    : []
  const sync = useCallback(
    (editor) => {
      const { value, selectionStart, selectionEnd } = editor
      setValue(value)
      if (recovery) {
        recovery.draft(value)
        return
      }
      const m = value.slice(0, selectionStart).match(/[@＠]([^@＠\s⟪⟫，。；,;]*)$/)
      if (!composing.current && m && selectionStart === selectionEnd) {
        pick({ query: m[1], from: m.index, to: selectionStart })
        highlight(0)
      } else pick(null)
    },
    [recovery]
  )
  const insert = useCallback((key, range) => {
    const editor = input.current
    if (!editor || composing.current) return
    editor.focus()
    const start = range?.from ?? editor.selectionStart,
      end = range?.to ?? editor.selectionEnd
    const lead = start && !/\s$/.test(editor.value.slice(0, start)) ? ' ' : ''
    editor.insertMention(start, end, refToken(key), undefined, lead)
    setValue(editor.value)
    pick(null)
  }, [])
  useLayoutEffect(() => {
    if (request?.task !== task || !input.current) return
    const editor = input.current
    editor.focus()
    if (request.text !== undefined || request.prefix) {
      if (request.prefix && editor.value.trim()) {
        toast('保留了已有草稿。可以在问题前加「这一组」来引用选中范围。')
        set({ editorRequest: null })
        return
      }
      editor.value = request.text ?? request.prefix
      updateNativeChatComposerDraft(scope, { text: editor.value, document: undefined })
      editor.setSelectionRange(editor.value.length, editor.value.length)
      sync(editor)
    }
    request.ids?.forEach((id) => insert(id))
    set({ editorRequest: null })
  }, [request, task, scope, insert, sync])
  useLayoutEffect(() => {
    if (recovery?.waiting && input.current) {
      input.current.value = ''
      setValue('')
    }
  }, [recovery?.waiting])
  useEffect(() => {
    if (picker)
      document
        .querySelector('[data-mention-list="' + task + '"] [aria-selected=true]')
        ?.scrollIntoView({ block: 'nearest' })
  }, [pos, picker, task])
  async function submit() {
    const editor = input.current,
      raw = editor?.value.trim()
    if (!raw || pending || activeRequest || composing.current) return
    pick(null)
    if (recovery) return guard(() => recovery.retry(raw))
    const pinned = get().ui.drafts[scope]?.versions ?? {}
    for (const [id, version] of Object.entries(pinned)) {
      const a = get().data.byId[id]
      if (!a || a.blocked || version !== a.version) {
        toast('引用的「' + (a?.name || '资料') + '」已更新或不可用，请移除后重新 @ 选择。', true)
        return
      }
    }
    if (model && !live && !d.model.ready) {
      modal('settings')
      return
    }
    const clearSentDraft = () => {
      if (get().data.id !== d.id) return
      if (input.current === editor && editor.value.trim() === raw) {
        editor.value = ''
        setValue('')
        updateNativeChatComposerDraft(scope, { text: '', document: undefined })
        editor.focus()
      } else if (get().ui.drafts[scope]?.text?.trim() === raw) {
        updateNativeChatComposerDraft(scope, { text: '', document: undefined })
      }
    }
    try {
      if (live) {
        if (await liveAsk(task, raw)) clearSentDraft()
      } else await send(task, raw, { model, mode }, clearSentDraft)
    } catch (e) {
      toast(e.message, true)
    }
  }
  async function stop() {
    if (!canStop || stopping === activeRequest) return
    setStopping(activeRequest)
    try {
      const response = await stopReply(d.id, activeRequest)
      if (response?.cancelled === false) setStopping(null)
    } catch (e) {
      setStopping(null)
      if (get().data.id === d.id) toast(e.message, true)
    }
  }
  function keydown(e) {
    if (composing.current || e.nativeEvent.isComposing || e.keyCode === 229) return
    if (canStop && !picker && e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      void stop()
      return
    }
    if (recovery && e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      recovery.close()
      return
    }
    if (picker) {
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        pick(null)
        return
      }
      if (['ArrowDown', 'ArrowUp'].includes(e.key) && options.length) {
        e.preventDefault()
        e.stopPropagation()
        highlight((pos + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length)
        return
      }
      if (['Enter', 'Tab'].includes(e.key) && options[pos] && !e.shiftKey) {
        e.preventDefault()
        e.stopPropagation()
        insert(options[pos].id, picker)
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.target.closest('button')) {
      e.preventDefault()
      e.stopPropagation()
      void submit()
    }
  }
  function mention() {
    const editor = input.current
    if (!editor) return
    editor.focus()
    if (!picker) editor.insertText('@')
    sync(editor)
  }
  function drop(e) {
    const key = e.dataTransfer.getData('application/x-dataagent-asset')
    if (!key) return
    e.preventDefault()
    e.stopPropagation()
    hover(false)
    if (recovery) return
    if (assets.some((a) => a.id === key)) insert(key)
    else toast('请引用本项目资料。', true)
  }
  function conditions() {
    const ids = [...value.matchAll(/⟪(\w+)⟫/g)].map((m) => m[1])
    modal(
      'conditions',
      ids.length
        ? { task, ids }
        : { task, ids: previous?.ids, plan: previous?.plan, used: previous?.used }
    )
  }
  const mentions = /⟪\w+⟫|[@＠]\S/.test(value)
  const disclosure =
    mode === 'chat' && mentions
      ? '仅对话会将问题、引用的资料名和字段名发给模型，不发送数据行。'
      : model && value.trim()
        ? '模型会收到问题、字段和上次条件。确认建议后再执行。'
        : null
  const modelLabel = d.model.ready ? d.model.model : '配置文本模型'
  const labels = {
    auto: d.model.ready ? d.model.model : '自动',
    chat: '仅对话',
    data: '本机分析',
    assisted: '模型辅助分析'
  }
  const models = [
    !d.orca && [
      '自动',
      null,
      () => choose('auto'),
      { active: selection === 'auto', shortcut: '资料优先在本机处理' }
    ],
    !d.orca && ['仅对话', null, () => choose('chat'), { active: selection === 'chat' }],
    ['本机分析', null, () => choose('data'), { active: selection === 'data' }],
    [
      '模型辅助分析',
      null,
      () => (d.model.ready ? choose('assisted') : modal('settings')),
      { active: model, shortcut: '确认条件后执行' }
    ],
    '-',
    [d.model.ready ? '模型与实时设置' : '配置文本模型', Settings2, () => modal('settings')]
  ]
  return (
    <div className="composer-frame" data-native-chat-root="">
      {!recovery && target && !target.answer.stale && inspected.group !== undefined && (
        <div className="selection-notice">
          <span className="ellipsis">
            「这一组」指 {target.answer.plan.group} · {inspected.group ?? '空值'}
          </span>
          <button onClick={() => set({ side: { mode: 'assets' }, drawer: '' })}>取消选中</button>
        </div>
      )}
      <div
        className={'composer ' + (over ? 'drop-target' : '') + (live ? ' in-live' : '')}
        onDragOver={(e) => {
          if ([...e.dataTransfer.types].includes('application/x-dataagent-asset')) {
            e.preventDefault()
            if (!recovery) hover(true)
          }
        }}
        onDragLeave={() => hover(false)}
        onDropCapture={drop}
        onKeyDownCapture={keydown}
        onCompositionStartCapture={() => {
          composing.current = true
          pick(null)
        }}
        onCompositionEndCapture={() => {
          composing.current = false
          requestAnimationFrame(() => input.current && sync(input.current))
        }}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) pick(null)
        }}
      >
        {!live && !recovery && disclosure && (
          <p className="share-scope" role="status">
            {disclosure}
          </p>
        )}
        {picker && (
          <div
            className="mention-list scroll"
            data-mention-list={task}
            role="listbox"
            aria-label="引用项目资产"
          >
            <div className="dropdown-label">项目资产 · {d.name}</div>
            {options.map((a, i) => (
              <button
                type="button"
                role="option"
                aria-selected={i === pos}
                key={a.id}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => insert(a.id, picker)}
                onMouseMove={() => highlight(i)}
              >
                <Glyph type={a.type} />
                <b className="ellipsis">{a.name}</b>
                <small>v{a.version}</small>
                <span className="grow" />
                <small>
                  {originName(a)} · {info(a)}
                </small>
              </button>
            ))}
            {!options.length && <p>{assets.length ? '未找到匹配资料' : '请先加入项目资料'}</p>}
          </div>
        )}
        <NativeChatComposerEditorOwner>
          <NativeChatPromptEditor
            scopeKey={scope}
            inputRef={input}
            initialValue={draft}
            disabled={!!recovery?.waiting}
            isComposing={() => composing.current}
            className="prompt-input"
            placeholder={
              recovery
                ? '告诉我文件怎么读取，例如用分号分隔…'
                : live
                  ? '补充问题，按 @ 引用资料并生成预览…'
                  : mode === 'chat'
                    ? '输入消息…'
                    : '输入问题，按 @ 引用项目资产…'
            }
            onChange={sync}
            onSelect={sync}
          />
        </NativeChatComposerEditorOwner>
        <div className="composer-actions">
          {recovery ? (
            <>
              <span className="recovery-file ellipsis" title={recovery.entry.name}>
                仅本机读取 · {recovery.entry.name}
              </span>
              <span className="grow" />
              <button className="condition-button" onClick={recovery.close}>
                返回对话
              </button>
            </>
          ) : (
            <>
              <Menu
                side="top"
                items={[
                  ['导入资料', FileInput, () => modal('import')],
                  ['FDE 探查', ScanSearch, () => modal('discover')],
                  ['引用项目资产', AtSign, mention],
                  ['来源与授权', ShieldCheck, () => side('sources')]
                ]}
              >
                <IconButton label="添加资料" icon={Plus} size={17} />
              </Menu>
              <button aria-label="编辑分析条件" className="condition-button" onClick={conditions}>
                条件
              </button>
              {!live && (
                <button
                  className="sky-entry"
                  aria-label="SkyLive 视频对话"
                  disabled={!!activeRequest || !!pending}
                  onClick={() =>
                    session ? toast('请先回到正在协作的任务。') : modal('sky', { task })
                  }
                >
                  <AudioLines size={15} />
                  SkyLive
                </button>
              )}
              {live && (
                <span className="sky-entry">
                  <AudioLines size={15} />
                  仅生成预览
                </span>
              )}
              <span className="grow" />
              {!live && (
                <Menu side="top" align="end" items={models}>
                  <button
                    className="model-choice"
                    title={
                      model
                        ? '模型接收问题、字段和上次条件，确认后分析'
                        : mode === 'auto'
                          ? '自动 · 普通对话使用文本模型，资料分析优先在本机完成'
                          : mode === 'chat'
                            ? '普通对话 · ' + modelLabel
                            : '只在本机分析资料'
                    }
                  >
                    <span className="ellipsis">{labels[selection]}</span>
                    <ChevronDown size={12} />
                  </button>
                </Menu>
              )}
              <IconButton icon={AtSign} label="引用项目资产" hint onClick={mention} />
            </>
          )}
          <NativeChatComposerPrimaryButton
            aria-label={
              canStop ? '停止生成' : recovery ? '按回复重试' : live ? '发送到实时预览' : '发送问题'
            }
            title={canStop ? '停止生成 (Esc)' : undefined}
            disabled={canStop ? stopping === activeRequest : !value.trim() || !!pending}
            onClick={canStop ? stop : submit}
            focusComposer={() => input.current?.focus()}
          >
            {canStop && stopping !== activeRequest ? (
              <Square fill="currentColor" />
            ) : pending || canStop ? (
              <LoaderCircle className="animate-spin" />
            ) : (
              <ArrowUp />
            )}
          </NativeChatComposerPrimaryButton>
        </div>
      </div>
    </div>
  )
}
