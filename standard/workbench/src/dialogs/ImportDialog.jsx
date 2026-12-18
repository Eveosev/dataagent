import { useState, useRef, useEffect } from 'react'
import {
  CloudUpload,
  FolderOpen,
  ClipboardPaste,
  ShieldCheck,
  ScanSearch,
  Plus,
  TriangleAlert,
  FileSearch
} from 'lucide-react'
import { Modal, Choice, ErrorLine, Glyph, info } from '../ui'
import { useData, mutate, pathApi, toast, modal, graph, side, get, layout } from '../store'
import { request } from '../api'
import { enqueueImports, prepareFile, readSource, readerStatus } from '../ingestion'
import { Table } from '../views/Records'

import { startRecovery } from '../views/ImportHelp'
import { ReaderReview } from './ReaderReview'
import { ModelSettings } from './Settings'

export function ImportDialog({ type, files, paste, update, recovered }) {
  const fde = type === 'discover'
  const [search, find] = useState('')
  const [preview, setPreview] = useState(!!update || !!recovered || paste !== undefined)
  const [picked, setPicked] = useState([])
  const selectedFiles = picked.filter((x) => x.checked)
  const d = useData(),
    project = d.id,
    old = d.byId[update]
  const picker = useRef(null),
    folder = useRef(null),
    stage = useRef([]),
    started = useRef(false)
  const [busy, working] = useState(false),
    [error, warn] = useState(''),
    [progress, status] = useState('')
  const [choices, show] = useState([]),
    [sources, scope] = useState([]),
    [purpose, usePurpose] = useState('在当前项目中分析和核对资料')
  const [text, write] = useState(paste || ''),
    [editing, edit] = useState(paste !== undefined)
  const [expanded, expand] = useState(null),
    [registry, setRegistry] = useState(d.registry)
  const [selectedRoot, setRoot] = useState('')
  const [reviews, setReviews] = useState([])
  const [setup, setSetup] = useState(false)
  const [skips, setSkips] = useState([])
  useEffect(() => {
    if (started.current) return
    started.current = true
    if (recovered) {
      addPreviews(recovered.items, recovered.file)
      if (recovered.skipped?.length)
        setSkips([{ file: recovered.name, skipped: recovered.skipped }])
    }
    if (files?.length) handle(files)
    if (fde && d.registry && (!old || old.receipt?.mode === 'registry') && !files?.length)
      loadRegistry(false)
    return () => {
      const tokens = stage.current
      if (tokens.length) request(project + '/discard', tokens).catch(() => {})
    }
  }, [])
  function addPreviews(results, file) {
    if (!results.length) return
    for (const x of results) stage.current.push(x.token)
    if (update && results.every((x) => x.match?.id !== update))
      throw Error('请上传同名文件并保留原工作表名称，也可以从项目资产中另行导入。')
    const next = results.map((x) => ({
      ...x,
      checked: !x.match?.same && (!update || x.match?.id === update),
      mode: x.match && !x.match.same ? '' : 'add'
    }))
    show((prev) => [
      ...prev.filter((x) => !file || x.input !== file),
      ...next.map((x) => ({ ...x, input: file }))
    ])
    expand(next[0]?.token)
  }

  function deferSource(file, reader, error, passwordRequired = false) {
    const item = {
      file,
      name: file.webkitRelativePath || file.name,
      checked: true,
      reader,
      fields: [],
      allowed: [],
      error,
      status: passwordRequired ? 'password' : readerStatus(d.model, reader)
    }
    scope((prev) =>
      prev.some((x) => x.file === file)
        ? prev.map((x) => (x.file === file ? item : x))
        : [...prev, item]
    )
  }
  async function prepare(file, options = {}, review = preview) {
    const name = file.webkitRelativePath || file.name
    const result = await prepareFile(project, fde ? 'fde' : 'upload', file, options)
    if (fde && !review && !result.items.length) {
      deferSource(file, result.reader, result.reader?.reason || '未能识别文件内容。')
      return
    }
    const { items, skipped } = result
    if (skipped.length) setSkips((prev) => [...prev, { file: name, skipped }])
    if (fde) {
      const list = items.map((item) => {
        stage.current.push(item.ticket)
        const current = !old || (old.file === file.name && old.sheet === (item.sheet || undefined))
        const allowed = old?.receipt?.fields?.length
          ? item.fields.filter((f) => old.receipt.fields.includes(f))
          : item.fields
        return {
          ...item,
          file,
          name: name + (item.sheet ? ' · ' + item.sheet : ''),
          checked: current,
          allowed
        }
      })
      scope((prev) =>
        prev.some((x) => x.file === file)
          ? prev.flatMap((x) =>
              x.file === file ? (list.length ? list : [{ ...x, checked: false }]) : [x]
            )
          : [...prev, ...list]
      )
    } else addPreviews(items, file)
    setReviews((prev) => [
      ...prev.filter((x) => x.file !== file),
      ...(result.reader && review
        ? [{ reader: result.reader, file, optional: !!items.length, id: crypto.randomUUID() }]
        : [])
    ])
  }

  async function tryReader(file, options) {
    if (busy) return
    working(true)
    status('正在读取 · ' + file.name)
    try {
      await prepare(file, options)
    } finally {
      working(false)
      status('')
    }
  }

  async function handle(raw, review = preview) {
    if (busy) return
    const files = [...raw].filter(
      (f) => !f.webkitRelativePath?.split('/').some((s) => s.startsWith('.'))
    )
    warn('')
    if (!files.length) return warn('所选目录为空或仅含隐藏文件。')
    if (files.length + (review ? 0 : picked.length) > 80)
      return warn('请缩小范围，一次最多选择 80 个文件。')
    if (!fde && !review) {
      setPicked((old) => [...old, ...files.map((file) => ({ file, checked: true }))])
      edit(false)
      return
    }
    working(true)
    const errors = []
    try {
      if (fde) {
        find('')
        setRoot(files[0].webkitRelativePath?.split('/')[0] || '')
        scope([])
        setReviews([])
        setSkips([])
      }
      for (const [i, file] of files.entries()) {
        if (fde && file.webkitRelativePath) {
          scope((prev) => [
            ...prev,
            { file, name: file.webkitRelativePath, checked: false, fields: null, allowed: [] }
          ])
          continue
        }
        status('本机识别 ' + (i + 1) + ' / ' + files.length + ' · ' + file.name)
        try {
          await prepare(file, {}, review)
        } catch (e) {
          if (fde && !preview) deferSource(file, null, e.message, e.passwordRequired)
          else
            setReviews((prev) => [
              ...prev,
              {
                file,
                error: e.message,
                passwordRequired: e.passwordRequired,
                id: crypto.randomUUID()
              }
            ])
        }
      }
      edit(false)
      if (raw.length !== files.length)
        errors.push('已跳过 ' + (raw.length - files.length) + ' 个隐藏文件。')
      warn(errors.join('\n'))
    } finally {
      working(false)
      status('')
    }
  }
  const patchSource = (idx, delta) =>
    scope((list) => list.map((item, i) => (i === idx ? { ...item, ...delta } : item)))
  async function mark(idx, selected) {
    const item = sources[idx]
    if (selected && !item.ticket && item.file && !item.status) {
      patchSource(idx, { checked: true })
      working(true)
      status('本机识别 · ' + item.name)
      try {
        await prepare(item.file)
      } catch (e) {
        if (!preview) deferSource(item.file, null, e.message, e.passwordRequired)
        else {
          patchSource(idx, { checked: false })
          setReviews((prev) => [
            ...prev.filter((x) => x.file !== item.file),
            {
              file: item.file,
              error: e.message,
              passwordRequired: e.passwordRequired,
              id: crypto.randomUUID()
            }
          ])
        }
      } finally {
        working(false)
        status('')
      }
    } else patchSource(idx, { checked: selected })
  }
  async function loadRegistry(bind) {
    working(true)
    warn('')
    try {
      let choice = {}
      const native = bind === 'select' && d.orca
      if (bind === 'select' && !native) {
        choice = await window.dataagent.chooseRegistry(project)
        if (!choice || project !== get().data.id) return
      }
      const cards = await (native
        ? mutate('choose-fde')
        : bind
          ? mutate('bind', choice)
          : pathApi('registry'))
      if (!cards || project !== get().data.id) return
      const name = get().data.registryName
      setRoot('FDE · ' + (name || '已授权项目'))
      setRegistry(true)
      scope(
        cards.map((card) => {
          const fields = card.coverage.fields || []
          const same = old && old.receipt?.source_id === card.source_id
          return {
            card,
            name: card.path,
            checked: !!same,
            fields,
            allowed: same ? fields.filter((k) => old.receipt.fields?.includes(k)) : fields
          }
        })
      )
      if (!cards.length) warn('未发现可读取的来源。请联系目录负责人授权所需的文件和字段后再试。')
    } catch (e) {
      warn(e.message)
    } finally {
      working(false)
    }
  }
  const granted = sources.filter((x) => x.checked)
  function askInTask(item, reason, reader, modelIssue) {
    if (project !== get().data?.id) return
    const [job] = enqueueImports(project, [
      {
        file: item.file,
        name: item.file.name,
        reader,
        error: reason,
        modelIssue,
        attemptedRevision: d.model.revision,
        origin: fde ? 'fde' : 'upload',
        purpose,
        preview: true,
        status: 'failed',
        localOnly: true
      }
    ])
    modal(null)
    startRecovery(job)
  }
  function submitBatch() {
    const entries = fde
      ? granted.map((x) => ({ ...x, reader: x.ticket ? null : x.reader, purpose, origin: 'fde' }))
      : selectedFiles.map(({ file }) => ({ file, name: file.name, origin: 'upload' }))
    if (!entries.length || project !== get().data.id) return
    const retained = new Set(entries.map((x) => x.ticket))
    stage.current = stage.current.filter((t) => !retained.has(t))
    layout({ view: null })
    modal(null)
    if (get().win >= 1080) side('assets')
    enqueueImports(project, entries)
  }
  async function discover() {
    if (!preview) return submitBatch()
    working(true)
    warn('')
    const errors = []
    try {
      for (const [i, item] of granted.entries()) {
        status('FDE 探查 ' + (i + 1) + ' / ' + granted.length + ' · ' + item.name)
        try {
          addPreviews(await readSource(project, item, purpose))
        } catch (e) {
          errors.push(item.name + ' · ' + e.message)
        }
      }
      warn(errors.join('\n'))
    } finally {
      working(false)
      status('')
    }
  }
  const selection = choices.filter((c) => c.checked)
  const patch = (token, v) =>
    show((list) => list.map((a) => (a.token === token ? { ...a, ...v } : a)))
  async function persist() {
    working(true)
    warn('')
    try {
      const result = await mutate(
        'import',
        selection.map((x) => ({ token: x.token, mode: x.mode, expected: x.match }))
      )
      const updated = result.filter((x) => x.status === 'updated').length
      const added = result.filter((x) => x.status === 'added').length
      layout({ view: null })
      modal(null)
      graph()
      if (get().win >= 1080) side('assets')
      toast(
        [
          added && '已加入 ' + added + ' 项资料',
          updated && '更新 ' + updated + ' 项，原结果保留历史版本',
          !updated && !added && '资料已存在'
        ]
          .filter(Boolean)
          .join(' · ')
      )
    } catch (e) {
      warn(e.message)
      working(false)
    }
  }
  const chooseFiles = (
    <>
      <input
        type="file"
        hidden
        multiple
        ref={picker}
        aria-label="选择本机文件"
        onChange={(e) => {
          handle([...e.target.files])
          e.target.value = ''
        }}
      />
      <input
        type="file"
        hidden
        multiple
        webkitdirectory=""
        ref={folder}
        aria-label="选择探查目录"
        onChange={(e) => {
          handle([...e.target.files])
          e.target.value = ''
        }}
      />
    </>
  )
  const canRead =
    granted.length && purpose.trim() && !granted.some((x) => x.fields?.length && !x.allowed.length)
  const ready = choices.length > 0
  const subtitle = old
    ? '选择「' + old.file + '」的新版本。原依据会保留。'
    : fde
      ? '选择允许「' + d.name + '」使用的资料和字段。'
      : preview
        ? '先查看内容，再选择加入项目。'
        : '文件就绪后，可在「' + d.name + '」的对话中用 @ 引用。'
  return (
    <Modal
      title={setup ? '配置文本模型' : old ? '更新资料' : fde ? 'FDE 探查' : '导入项目资料'}
      onClose={setup ? () => setSetup(false) : undefined}
      width={ready || sources.length ? 650 : 555}
      subtitle={setup ? '保存后将回到当前文件。' : subtitle}
      disabled={busy}
    >
      {chooseFiles}
      {setup && <ModelSettings target="model" onDone={() => setSetup(false)} />}
      <div
        className="import-pane scroll"
        hidden={setup}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          e.stopPropagation()
          handle([...e.dataTransfer.files])
        }}
      >
        {(!fde || !ready) &&
          reviews.map((item) => (
            <ReaderReview
              key={item.id}
              item={item}
              busy={busy}
              model={d.model}
              onSetup={() => setSetup(true)}
              onChat={
                !d.orca &&
                !old &&
                reviews.length === 1 &&
                !choices.length &&
                !sources.length &&
                !picked.length &&
                !skips.length
                  ? askInTask
                  : undefined
              }
              onRun={(options) => tryReader(item.file, options)}
              onSkip={() => setReviews((prev) => prev.filter((x) => x !== item))}
            />
          ))}
        {skips.map((x, i) => (
          <div key={i} className="warning sheet-skips">
            <b>{x.file} · 已跳过以下工作表</b>
            {x.skipped.map((label) => (
              <p key={label}>{label}</p>
            ))}
          </div>
        ))}
        {!!picked.length && (
          <div className="local-files">
            <div className="selection-head">
              本次文件
              <span className="grow" />
              <small>
                已选 {selectedFiles.length} / {picked.length} 份
              </small>
            </div>
            {picked.map(({ file, checked }, index) => (
              <label key={index} className="checkline">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) =>
                    setPicked(
                      picked.map((x, i) => (i === index ? { ...x, checked: e.target.checked } : x))
                    )
                  }
                />
                <span className="ellipsis" title={file.name}>
                  {file.name}
                </span>
                <small>
                  {file.size < 1024
                    ? file.size + ' B'
                    : file.size < 1048576
                      ? Math.ceil(file.size / 1024) + ' KB'
                      : (file.size / 1048576).toFixed(1) + ' MB'}
                </small>
              </label>
            ))}
            <button className="text-btn" disabled={busy} onClick={() => picker.current.click()}>
              <Plus size={14} />
              继续添加
            </button>
          </div>
        )}
        {!ready && !picked.length && !sources.length && !editing && !reviews.length && (
          <div className="import-first">
            <button className="file-drop" disabled={busy} onClick={() => picker.current.click()}>
              {fde ? <ScanSearch size={27} /> : <CloudUpload size={27} />}
              <b>{fde ? '选择授权文件' : '点击选择文件，或拖到这里'}</b>
              <small>不限文件格式 · 单文件 16 MB</small>
            </button>
            <div className="file-options">
              {fde ? (
                <>
                  <button className="secondary" onClick={() => folder.current.click()}>
                    <FolderOpen size={15} />
                    选择文件夹
                  </button>
                  {(d.orca || window.dataagent?.chooseRegistry) && !d.registryName && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => loadRegistry('select')}
                    >
                      <FileSearch size={14} />
                      连接已有 FDE 项目
                    </button>
                  )}
                  {(d.canBind || registry) && (
                    <button className="secondary" onClick={() => loadRegistry(!registry)}>
                      <FileSearch size={14} />
                      {registry ? '已授权的 FDE 目录' : '绑定启动时指定的 FDE 目录'}
                    </button>
                  )}
                </>
              ) : (
                <button className="text-btn" onClick={() => edit(true)}>
                  <ClipboardPaste size={14} />
                  粘贴表格或文本
                </button>
              )}
            </div>
          </div>
        )}
        {editing && (
          <div className="paste">
            <textarea
              autoFocus
              value={text}
              onChange={(e) => write(e.target.value)}
              placeholder="粘贴带表头的表格、逗号分隔内容或纯文本"
            />
            <div className="file-options">
              <button className="text-btn" onClick={() => edit(false)}>
                返回文件选择
              </button>
              <button
                className="secondary"
                disabled={busy || !text.trim()}
                onClick={() =>
                  handle([
                    new File(
                      [text],
                      '粘贴资料.' +
                        (text.includes('\t')
                          ? 'tsv'
                          : text.split('\n')[0].includes(',')
                            ? 'csv'
                            : 'txt')
                    )
                  ])
                }
              >
                {preview ? '预览内容' : '使用这份内容'}
              </button>
            </div>
          </div>
        )}
        {!ready && !!sources.length && (
          <div className="grant-list">
            <div className="section-label">
              <ShieldCheck size={15} />
              {selectedRoot || '所选文件'} · {granted.length} / {sources.length}
            </div>
            {sources.length > 3 && (
              <input
                type="search"
                value={search}
                onChange={(e) => find(e.target.value)}
                placeholder="查找文件、授权字段或用途"
                aria-label="筛选探查来源"
              />
            )}
            {sources.map(
              (item, i) =>
                [item.name, item.card?.purpose, item.card?.title, ...(item.fields || [])]
                  .join(' ')
                  .toLowerCase()
                  .includes(search.toLowerCase()) && (
                  <div key={item.ticket || i} className="grant">
                    <label className="checkline">
                      <input
                        type="checkbox"
                        checked={item.checked}
                        disabled={busy}
                        onChange={(e) => mark(i, e.target.checked)}
                      />
                      {item.name}
                      <span className="grow" />
                      <small>
                        {item.card?.format ||
                          (item.ticket
                            ? { table: '表格', doc: '文档', schema: '结构' }[item.type]
                            : item.status
                              ? '待识别'
                              : '选中后识别')}
                      </small>
                    </label>
                    {item.checked && item.status && (
                      <small>先识别文件内容，读出表格后再确认字段。</small>
                    )}
                    {item.card && (
                      <small>
                        {item.card.title || item.card.path} · {item.card.purpose || '已授权'} · v
                        {item.card.revision}
                      </small>
                    )}
                    {item.checked && !!item.fields?.length && (
                      <div className="field-checks">
                        {item.fields.map((k) => (
                          <label key={k}>
                            <input
                              type="checkbox"
                              checked={item.allowed.includes(k)}
                              disabled={busy}
                              onChange={(e) =>
                                patchSource(i, {
                                  allowed: e.target.checked
                                    ? [...item.allowed, k]
                                    : item.allowed.filter((f) => f !== k)
                                })
                              }
                            />
                            {k}
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                )
            )}
            {sources[0]?.card ? (
              <p className="muted">
                只读取目录已授权的范围。未列出的文件或字段，请联系目录负责人补充授权。
              </p>
            ) : (
              <>
                <label className="form-field">
                  用途
                  <input
                    value={purpose}
                    onChange={(e) => usePurpose(e.target.value)}
                    maxLength={240}
                  />
                </label>
                <p className="muted">
                  先在本机识别结构，FDE Harness
                  仅读取勾选的表和字段。文档按整份授权，建表文件只读取结构。
                </p>
              </>
            )}
          </div>
        )}
        {ready && (
          <>
            <div className="selection-head">
              选择加入「{d.name}」的资料
              <span className="grow" />
              <small>
                {selection.length} / {choices.length} 项
              </small>
            </div>
            {choices.map((x) => (
              <div className={'staged ' + (x.checked ? 'included' : '')} key={x.token}>
                <div className="staged-row">
                  <label className="checkline">
                    <input
                      type="checkbox"
                      disabled={x.match?.same}
                      checked={x.checked}
                      onChange={(e) => patch(x.token, { checked: e.target.checked })}
                    />
                    <Glyph type={x.type} />
                    <b className="ellipsis">{x.name}</b>
                  </label>
                  <small>{x.match?.same ? '内容已存在' : info(x)}</small>
                  <button
                    className="text-btn"
                    onClick={() => expand(expanded === x.token ? null : x.token)}
                  >
                    {expanded === x.token ? '收起' : '预览'}
                  </button>
                </div>
                {x.match && !x.match.same && x.checked && (
                  <div className="conflict">
                    <TriangleAlert size={14} />
                    <span>
                      {x.match.name} 已有 v{x.match.version}
                    </span>
                    <Choice
                      aria-label="同名处理"
                      options={[
                        ['replace', '更新为 v' + (x.match.version + 1)],
                        ['copy', '另存为新资料']
                      ]}
                      placeholder="选择处理方式"
                      value={x.mode}
                      onChange={(mode) => patch(x.token, { mode })}
                    />
                  </div>
                )}
                {expanded === x.token && (
                  <div className="staged-content">
                    <small>
                      {x.file}
                      {x.receipt ? ' · FDE Harness · ' + x.receipt.coverage : ''}
                    </small>
                    {x.warnings?.map((w) => (
                      <p key={w} className="warning">
                        {w}
                      </p>
                    ))}
                    {x.type === 'doc' ? (
                      <pre>{x.sample.join('\n')}</pre>
                    ) : (
                      <Table
                        fields={x.type === 'schema' ? ['字段', '声明'] : x.headers}
                        rows={x.sample}
                      />
                    )}
                  </div>
                )}
              </div>
            ))}
            {!fde && (
              <button className="text-btn" disabled={busy} onClick={() => picker.current.click()}>
                <Plus size={14} />
                继续添加
              </button>
            )}
          </>
        )}
      </div>
      {!setup && <ErrorLine text={error} />}
      <div className="dialog-foot import-footer" hidden={setup}>
        {!update && !ready && !busy && !reviews.length && (!sources.length || sources[0].card) ? (
          <label className="checkline import-mode">
            <input
              type="checkbox"
              checked={preview}
              disabled={!!picked.length && !selectedFiles.length}
              onChange={(e) => {
                const checked = e.target.checked
                setPreview(checked)
                if (checked && selectedFiles.length) {
                  setPicked([])
                  handle(
                    selectedFiles.map((x) => x.file),
                    true
                  )
                }
              }}
            />
            预览后加入
          </label>
        ) : (
          <span className="muted ellipsis">{progress}</span>
        )}

        <button className="secondary" disabled={busy} onClick={() => modal(null)}>
          {ready && !selection.length ? '关闭' : '取消'}
        </button>
        {!!picked.length && (
          <button
            className="primary"
            disabled={!selectedFiles.length || busy}
            onClick={submitBatch}
          >
            加入项目 · {selectedFiles.length} 项
          </button>
        )}
        {fde && !ready && !!sources.length && (
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              scope([])
              setReviews([])
              setSkips([])
              find('')
              setRoot('')
              warn('')
            }}
          >
            返回来源
          </button>
        )}
        {fde && !ready && !!sources.length && (
          <button className="primary" disabled={!canRead || busy} onClick={discover}>
            {sources[0]?.card ? '读取已授权的' : '授权并探查'} {granted.length} 项
          </button>
        )}
        {fde && ready && (
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              show([])
              warn('')
              request(
                project + '/discard',
                choices.map((x) => x.token)
              ).catch(() => {})
            }}
          >
            返回授权范围
          </button>
        )}
        {ready && (
          <button
            disabled={!selection.length || selection.some((x) => !x.mode) || busy}
            className="primary"
            onClick={persist}
          >
            {busy ? '处理中…' : '加入项目 · ' + selection.length + ' 项'}
          </button>
        )}
      </div>
    </Modal>
  )
}
