import { useRef, useState } from 'react'
import { Choice, Modal, useSubmit } from '../ui'
import { request } from '../api'
import { useData, modal, refresh, toast } from '../store'
import { reopenApprovals } from '../ingestion'
import { Buttons } from './DialogHost'

export function SettingsDialog({ tab = 'model' }) {
  const hosted = useData().orca
  const [section, select] = useState(tab)
  return (
    <Modal title="设置" width={550}>
      <div className="settings-tabs">
        {[
          ['model', hosted ? '资料处理模型' : '文本模型'],
          ['duplex', 'SkyLive'],
          ['local', '本地存储']
        ].map(([k, label]) => (
          <button key={k} className={section === k ? 'active' : ''} onClick={() => select(k)}>
            {label}
          </button>
        ))}
      </div>
      {section === 'local' ? (
        <div className="help">
          <h4>本机项目库</h4>
          <p>
            {hosted
              ? '对话和历史由 Orca 管理。资料快照和分析记录保存在本机项目库。项目文件夹的「资料」中存放可供 @ 搜索的版本引用。'
              : '项目、资料快照、任务与布局存入本机 SQLite。关掉标签不影响资料和分析历史。当前版本适用于单机个人使用。'}
          </p>
          <p>
            资料分析默认在本机执行。选择外部模型前请确认发送范围。SkyLive
            不保存原始音视频，结束后释放设备。
          </p>
          <p>
            单文件 16 MB，表格最多 50,000 行、256 列、65 万个单元格。内置 JSON
            读取支持扁平对象，最多 10,000 行、64 列、12 万个单元格。SQL 仅支持建表声明。
          </p>
        </div>
      ) : (
        <ModelSettings key={section} target={section} />
      )}
    </Modal>
  )
}
export function ModelSettings({ target, onDone }) {
  const d = useData(),
    model = d[target],
    voice = target === 'duplex'
  const [state, change] = useState({
    base_url: model.base_url,
    model: model.model,
    api_key: '',
    reuse_key: model.has_key,
    remember: !!model.remember,
    ...(!voice && { reasoning_effort: model.reasoning_effort || '' }),
    revision: model.revision,
    ...(voice
      ? {
          protocol: model.protocol,
          share_summary: model.share_summary,
          transcription: model.transcription || '',
          voice: model.voice || '',
          use_model_profile: model.use_model_profile || false
        }
      : {})
  })
  const job = useSubmit()
  const [check, report] = useState(null)
  const pending = useRef(null)
  const patch = (v) => {
    pending.current?.abort()
    pending.current = null
    report(null)
    job.setError('')
    change({ ...state, ...v })
  }
  const testConnection = async (e) => {
    if (!e.currentTarget.form.reportValidity() || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    report({ busy: true })
    job.setError('')
    try {
      const data = await request('settings/model/test', state, { signal: controller.signal })
      if (pending.current === controller) report(data)
    } catch (err) {
      if (pending.current === controller) report({ ok: false, error: err.message })
    } finally {
      if (pending.current === controller) pending.current = null
    }
  }
  const save = async () => {
    const saved = await request('settings/' + target, state)
    await refresh()
    if (!voice) reopenApprovals(saved.revision)
    toast('配置已保存')
    if (onDone) onDone()
    else modal(null)
  }
  return (
    <form
      className="dialog-form scroll"
      onSubmit={(e) => {
        e.preventDefault()
        if (!pending.current) job.submit(save)
      }}
    >
      <p className="muted">
        {d.orca && !voice && '此处只配置资料读取和分析。日常对话的模型在 Orca 中选择。'}
        {voice ? (
          '语音服务单独配置。支持视频的协议会在开始前再次确认共享范围。'
        ) : (
          <>
            {!d.orca && '保存后，普通对话会发送问题和当前任务的相关对话。'}
            测试只发送测试消息。模型辅助分析会发送问题、字段和筛选条件，读取文件前会单独确认样本。
          </>
        )}
      </p>
      {voice && (
        <label className="form-field">
          协议
          <Choice
            options={[
              ['minicpm', 'MiniCPM · 语音与视频'],
              ['minicpm-legacy', 'MiniCPM Legacy'],
              ['agentcpm-o5', 'AgentCPM O5'],
              ['o5-realtime', 'O5 Realtime'],
              ['vllm', 'vLLM'],
              ['openai', 'OpenAI Realtime']
            ]}
            value={state.protocol}
            onChange={(protocol) =>
              patch({
                protocol,
                share_summary: false,
                reuse_key: false,
                transcription: '',
                voice: '',
                use_model_profile: false
              })
            }
          />
        </label>
      )}
      <label>
        服务地址
        <input
          type="url"
          required
          value={state.base_url}
          placeholder={voice ? 'wss://…' : 'https://…/v1'}
          onChange={(e) =>
            patch({
              base_url: e.target.value,
              reuse_key: !state.api_key && model.has_key && e.target.value.trim() === model.base_url
            })
          }
        />
      </label>
      <label>
        模型名称
        <input
          required
          value={state.model}
          placeholder="服务端配置的模型标识"
          onChange={(e) => patch({ model: e.target.value })}
        />
      </label>
      <label>
        API Key
        <input
          type="password"
          autoComplete="off"
          value={state.api_key}
          placeholder={state.reuse_key ? '沿用已配置的密钥' : '服务需要时填写'}
          onChange={(e) => patch({ api_key: e.target.value.trim(), reuse_key: false })}
        />
      </label>
      {voice && state.protocol === 'openai' && (
        <label>
          输入转写模型（可选）
          <input
            value={state.transcription}
            placeholder="留空使用分析工具"
            onChange={(e) => patch({ transcription: e.target.value })}
          />
        </label>
      )}
      {voice && state.protocol === 'openai' && (
        <label className="checkline">
          <input
            type="checkbox"
            checked={state.share_summary}
            onChange={(e) => patch({ share_summary: e.target.checked })}
          />
          允许语音服务获取已复核的分析摘要
        </label>
      )}
      <label className="checkline">
        <input
          type="checkbox"
          checked={state.remember}
          onChange={(e) => patch({ remember: e.target.checked })}
        />
        保存在本机配置文件中（明文，仅当前账户可读）
      </label>
      {!voice && !check && !job.error && (model.error || (model.needs_key && !state.api_key)) && (
        <p className="settings-status bad" role="status">
          {model.error || '本机未保存密钥，请重新填写。'}
        </p>
      )}
      {check && !check.busy && (
        <p className={'settings-status ' + (check.ok ? 'good' : 'bad')} role="status">
          {check.ok ? '连接成功 · ' + check.elapsedMs.toLocaleString() + ' ms' : check.error}
        </p>
      )}
      <Buttons {...job} label="保存配置" cancel={onDone} disabled={!!check?.busy}>
        {!voice && (
          <button
            type="button"
            className="secondary test-model"
            disabled={job.busy || !!check?.busy}
            onClick={testConnection}
          >
            {check?.busy ? '正在测试…' : '测试连接'}
          </button>
        )}
      </Buttons>
    </form>
  )
}
export { SkyDialog } from '../live/Setup'
