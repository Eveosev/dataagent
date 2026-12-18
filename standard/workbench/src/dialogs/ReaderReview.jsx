import { useState } from 'react'
import { ArrowUp } from 'lucide-react'

export function PasswordEntry({ onSubmit, busy }) {
  return (
    <form
      className="unlock-file"
      onSubmit={(e) => {
        e.preventDefault()
        const input = e.currentTarget.elements.namedItem('secret')
        if (!input.value) return
        const value = input.value
        input.value = ''
        onSubmit(value)
      }}
    >
      <input
        type="password"
        autoComplete="off"
        name="secret"
        placeholder="输入文件密码"
        aria-label="文件密码"
        disabled={busy}
        required
      />
      <button type="submit" disabled={busy} aria-label="解锁文件">
        <ArrowUp size={15} />
      </button>
    </form>
  )
}

// All non-local reads are opt-in for a single reviewed sample. The complete file
// stays on this device. In particular, a reply in chat is not forwarded here.
export function SampleApproval({ reader, model, busy, onApprove, onLocal }) {
  const [sample, edit] = useState(reader.sample)
  const [hint, note] = useState(reader.hint || '')
  return (
    <div className="sample-approval">
      <p>
        允许向 {model.model} 发送 {sample.length} 个字符来识别格式吗？
      </p>
      <details>
        <summary>查看并编辑本次发送的内容</summary>
        <small>
          {model.model} · {model.base_url}
        </small>
        <label>
          {reader.codec ? '文本样本 · ' + reader.codec : '十六进制样本'}
          <textarea
            aria-label="发送给模型的样本"
            spellCheck={false}
            maxLength={1200}
            value={sample}
            disabled={busy}
            onChange={(e) => edit(e.target.value)}
          />
        </label>
        <label>
          随样本发送的备注（可选）
          <input
            aria-label="随样本发送的备注"
            value={hint}
            maxLength={480}
            disabled={busy}
            onChange={(e) => note(e.target.value)}
          />
        </label>
        <small>只发送上面的内容，最多尝试两次。小文件的样本可能包含全文，请先删改敏感信息。</small>
      </details>
      <div className="import-links">
        <button
          disabled={busy || !sample.trim()}
          onClick={() =>
            onApprove({ revision: model.revision, fingerprint: reader.fingerprint, sample, hint })
          }
        >
          仅允许这一次
        </button>
        <button disabled={busy} onClick={onLocal}>
          只在本机处理
        </button>
      </div>
    </div>
  )
}

export function ReaderReview({ item, model, busy, onRun, onSetup, onSkip, onChat }) {
  const [failure, setFailure] = useState(null)
  const [reviewed, setReviewed] = useState(null)
  const [local, setLocal] = useState(false)
  const [error, warn] = useState('')
  const reader = reviewed || item.reader
  const modelIssue = failure && failure === model.revision
  const [password, lock] = useState(item.passwordRequired)
  const [running, run] = useState(false)
  async function retry(opts) {
    run(true)
    warn('')
    setFailure(null)
    if (opts.reader) setReviewed({ ...reader, sample: opts.reader.sample, hint: opts.reader.hint })
    try {
      await onRun(opts)
    } catch (e) {
      if (e.modelIssue) setFailure(model.revision)
      lock(!!e.passwordRequired)
      warn(e.message)
    } finally {
      run(false)
    }
  }
  const disabled = busy || running
  const consent = reader && model.ready && !local && (!error || (failure && !modelIssue))
  return (
    <details className="reader-review" open={!item.optional}>
      <summary>
        <strong>{item.file.name}</strong>
        <span>
          {running
            ? '正在读取'
            : item.optional
              ? '尝试提取表格'
              : password
                ? '输入密码'
                : consent
                  ? '确认授权'
                  : modelIssue
                    ? '模型请求失败'
                    : '读取失败'}
        </span>
      </summary>
      {password ? (
        <>
          <p>{error || item.error}</p>
          <PasswordEntry onSubmit={(v) => retry({ password: v })} busy={disabled} />
        </>
      ) : consent ? (
        <SampleApproval
          model={model}
          reader={reader}
          busy={disabled}
          onApprove={(approval) => retry({ reader: approval })}
          onLocal={() => setLocal(true)}
        />
      ) : (
        <>
          <p role="status">{error || item.error || reader?.reason}</p>
          <div className="import-links">
            {modelIssue ? (
              <button disabled={disabled} onClick={onSetup}>
                模型设置
              </button>
            ) : (
              <button disabled={disabled} onClick={() => retry({})}>
                重试
              </button>
            )}
            {onChat && (
              <button
                disabled={disabled}
                onClick={() =>
                  onChat(item, error || item.error || reader?.reason, reader, !!modelIssue)
                }
              >
                在对话中处理
              </button>
            )}
            {reader &&
              (model.ready ? (
                <button
                  disabled={disabled}
                  onClick={() => {
                    setLocal(false)
                    warn('')
                  }}
                >
                  重新授权
                </button>
              ) : (
                <button disabled={disabled} onClick={onSetup}>
                  模型设置
                </button>
              ))}
          </div>
          {!onChat && (
            <details className="local-options">
              <summary>指定本机读取方式</summary>
              <div className="import-links">
                {[
                  '按换行读取',
                  '按逗号分隔',
                  '按制表符分隔',
                  '按竖线分隔',
                  '按分号分隔',
                  '按空格分隔',
                  '按冒号分隔'
                ].map((localHint) => (
                  <button key={localHint} disabled={disabled} onClick={() => retry({ localHint })}>
                    {localHint}
                  </button>
                ))}
              </div>
            </details>
          )}
        </>
      )}
      <div className="import-links">
        <button disabled={disabled} onClick={onSkip}>
          {item.optional ? '保留文本' : '跳过此文件'}
        </button>
      </div>
    </details>
  )
}
