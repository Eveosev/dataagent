import { h, icon, badge, call } from './common.js'
import { platform } from './pages.js'

const dgxModel = 'MiniCPM-o-4_5-Q4_K_M'
const protocols = {
  openai: [
    'OpenAI Realtime',
    'wss://api.example.com/v1/realtime',
    '填写服务根地址、/v1 或完整的实时地址。模型 ID 会加入连接参数。',
  ],
  'agentcpm-o5': [
    'MiniCPM-o 4.5 · DGX Spark（AgentCPM O5）',
    'ws://127.0.0.1:8045/agentcpm',
    '请保持本机 SSH 隧道连接。仅支持语音，无需密钥。同时只能进行一通对话，每通最长 10 分钟。',
  ],
  minicpm: [
    'MiniCPM-o · OpenBMB Realtime',
    'wss://host/v1/realtime?mode=audio',
    '适用于 session.init 协议。模型由服务端部署决定，名称用于本地识别。',
  ],
  'minicpm-legacy': [
    'MiniCPM-o · 原生 Demo',
    'wss://host/ws/duplex',
    '适用于 prepare 协议。会话 ID 自动生成，名称用于本地识别。',
  ],
  vllm: [
    'vLLM-Omni · Duplex',
    'wss://host/v1/realtime?duplex=1',
    '适用于声明持续音频与打断能力的双工服务。模型 ID 随会话发送。',
  ],
}

function protocolFields(s) {
  return `<label>服务协议<select name="protocol">${Object.entries(protocols)
    .map(([key, [name]]) => `<option value="${key}" ${s.protocol === key ? 'selected' : ''}>${name}</option>`)
    .join('')}</select></label>`
}

function voiceOptions(s) {
  return `<details class="da-voice-options"><summary>声音与转写选项</summary>
    <label>声音 ID<input name="voice" value="${h(s.voice)}" maxlength="128" placeholder="留空使用服务默认声音"></label>
    <label>输入转写模型<input name="transcription" value="${h(s.transcription)}" maxlength="128" placeholder="如 gpt-4o-mini-transcribe，选填">
      <small>默认由语音模型调用分析工具。填入后改用服务端最终转写，可能产生额外费用。</small></label>
    <label class="da-setting-check"><input type="checkbox" name="share_summary" ${s.share_summary ? 'checked' : ''}>允许语音模型朗读已核验的结果摘要</label>
    <small>开启后会发出当前解答或汇总值，可能含分组名称和金额。默认只回填处理状态。</small></details>`
}

const voiceHelp = `<dt>接入流程</dt><dd>选择实时协议，填写服务地址、模型名称和可选密钥。测试握手后保存，返回分析工作台。</dd>
  <dt>开始连续对话</dt><dd>点击 SkyLive 浮标，再点击麦克风并确认。可边听边说，静音、插话或随时结束。后台和弹窗会关闭麦克风。</dd>
  <dt>模型能力</dt><dd>OpenAI 默认使用分析工具。DGX Spark 只返回模型的语音和字幕。支持本机中文听写的 Mac 可直接识别提问，使用模型复述时需先核对。也可单独授权浏览器同步听写。</dd>
  <dt>数据边界</dt><dd>测试只交换会话配置，服务商可能计费。连续对话会向该地址传输声音。默认不发送图表和数据行。预览需手动采用。</dd>`

function connectionForm(s, duplex) {
  const status = s.error ? '需检查' : s.needs_key ? '待补充密钥' : s.ready ? '已配置' : '未配置'
  const env = s.source === 'environment'
  const saved = s.source === 'workspace'
  return `<section class="da-surface da-settings-panel">
    <div class="da-form">
      <div class="da-row"><h2>${duplex ? '全双工语音' : '模型连接'}</h2>${badge(status, s.ready ? 'ok' : '')}</div>
      <p class="da-sub">${duplex ? '单独配置 SkyLive 的实时连接，支持 WSS 和本机 WS。' : '支持兼容 OpenAI Chat Completions 的模型服务。'}</p>
      <form id="${duplex ? 'duplex' : 'model'}-settings" autocomplete="off">
        ${duplex ? protocolFields(s) : ''}
        <label>API 地址 <input type="url" required name="base_url" maxlength="2048" spellcheck="false"
          autocapitalize="off" placeholder="https://api.example.com/v1" value="${h(s.base_url)}">
          <small class="da-address-hint">支持 HTTPS 和本机 HTTP，可直接粘贴完整的请求地址。</small>
        </label>
        <label>模型名称 <input name="model" required maxlength="256" spellcheck="false" autocapitalize="off"
          placeholder="填写服务商提供的模型 ID" value="${h(s.model)}"></label>
        <div class="da-key">
          <label>API Key <input type="password" name="api_key" maxlength="8192" autocomplete="new-password"
            spellcheck="false" autocapitalize="off"></label>
          <label class="da-setting-check" hidden><input name="keyless" type="checkbox">不使用密钥</label>
        </div>
        <div class="da-key-storage">
          <label class="da-setting-check"><input type="checkbox" name="remember" ${s.remember ? 'checked' : ''}>在此工作区记住密钥</label>
          <small class="da-storage"></small>
        </div>
        ${duplex ? voiceOptions(s) : ''}
        <div class="da-settings-actions">
          <button class="da-btn primary" type="submit">保存配置</button>
          <button class="da-btn" type="button" name="probe">${icon('cycle')}测试连接</button>
          ${duplex ? '' : `<button class="da-btn" type="button" name="probeCollaboration">${icon('model')}测试协作</button>`}
          ${saved ? '<button class="da-btn quiet da-clear" type="button" name="clearConfig">清除配置</button>' : ''}
        </div>
        <div class="da-reset" hidden>清除工作区的模型配置和密钥？如有启动配置，将恢复使用。
          <div class="da-settings-actions">
            <button class="da-btn da-clear" type="button" name="confirmClear">确认清除</button>
            <button class="da-btn" type="button" name="cancelClear">取消</button>
          </div>
        </div>
        <div class="da-connection-result" role="status" aria-live="polite"></div>
      </form>
    </div>
    <aside>
      <h3>${icon('sandbox')}数据与隐私</h3>
      <dl>
        ${
          duplex
            ? voiceHelp
            : `<dt>连接测试</dt><dd>「测试连接」用于模型问数，「测试协作」用于实时协作。两项测试都只发送固定消息，可能产生少量费用。</dd>
        <dt>模型问数</dt><dd>在分析工作台勾选「使用模型」后，本次问题、字段名和类型会发送给上述服务。原始数据行留在本机。</dd>
        <dt>实时协作</dt><dd>启用协作模型后，会发送本次问题、维度名、当前视图结构和选区引用，不附带数据行、合计或截图。语音识别可能由浏览器服务处理。</dd>
        <dt>本地执行</dt><dd>DataAgent 在本机校验模型建议并计算结果。实时协作中的预览由你确认采用后才会存入分析历史。</dd>`
        }
      </dl>
      ${env ? '<p class="da-sub">当前使用启动时提供的环境变量。保存后优先使用工作区配置。</p>' : ''}
    </aside>
  </section>`
}

// Only the server retains credentials. A blank input can reuse a key for the same URL only.
export function settings(root, state, runtime, safe, updated, showPlatform = false) {
  root.innerHTML = `<div class="da-page da-settings">
    <div class="da-page-title"><h1>设置</h1></div>
    <div class="da-settings-tabs" role="group" aria-label="设置分类">
      <button type="button">${icon('model')}模型 API</button>
      <button type="button">${icon('modality')}实时语音</button>
      <button type="button">${icon('box')}能力与版本</button>
    </div>
    <div class="da-model-panel"></div>
    <div class="da-duplex-panel"></div>
    <div class="da-version-panel"></div>
  </div>`
  const tabs = root.querySelectorAll('.da-settings-tabs button')
  const model = root.querySelector('.da-model-panel')
  const version = root.querySelector('.da-version-panel')
  const voice = root.querySelector('.da-duplex-panel')
  let loading
  function tab(index) {
    tabs.forEach((tab, i) => tab.setAttribute('aria-pressed', i === index))
    model.hidden = index !== 0
    voice.hidden = index !== 1
    version.hidden = index !== 2
    if (index === 2) version.innerHTML = platform(runtime)
    if (index === 1 && !loading) {
      voice.textContent = '正在读取语音配置…'
      loading = call('settings/duplex')
        .then((s) => {
          runtime.duplex = s
          display(s, '', true)
        })
        .catch((e) => {
          voice.textContent = e.message
          loading = null
        })
    }
    history.replaceState(null, '', ['#settings', '#settings/duplex', '#settings/platform'][index])
  }
  tabs.forEach((button, i) => (button.onclick = () => tab(i)))
  tab(showPlatform === 'duplex' ? 1 : showPlatform ? 2 : 0)

  function display(s, notice = '', duplex = false) {
    const container = duplex ? voice : model
    const service = duplex ? 'duplex' : 'model'
    container.innerHTML = connectionForm(s, duplex)
    const form = container.querySelector('form')
    const f = form.elements
    const result = form.querySelector('.da-connection-result')
    const reset = form.querySelector('.da-reset')
    function message(text, type = '') {
      result.textContent = text
      result.dataset.type = type
    }
    const sameService = () =>
      f.base_url.value.trim() === s.base_url && (!duplex || f.protocol.value === s.protocol)
    let previous = s.protocol
    const dgx = () => duplex && f.protocol.value === 'agentcpm-o5'
    function sync() {
      if (duplex) {
        const [, example, description] = protocols[f.protocol.value]
        if (previous !== f.protocol.value) {
          if (dgx() || previous === 'agentcpm-o5') {
            f.base_url.value = dgx() ? example : ''
            f.model.value = dgx() ? dgxModel : ''
            f.api_key.value = ''
            f.remember.checked = false
          }
          previous = f.protocol.value
        }
        form.querySelector('.da-key').hidden = dgx()
        form.querySelector('.da-key-storage').hidden = dgx()
        f.base_url.placeholder = example
        form.querySelector('.da-address-hint').textContent = description
        form.querySelector('.da-voice-options').hidden = f.protocol.value !== 'openai'
        f.model.placeholder = dgx()
          ? dgxModel
          : f.protocol.value.startsWith('minicpm')
            ? '如 MiniCPM-o-4.5'
            : '填写服务商提供的模型 ID'
      }
      const same = sameService()
      const keep = s.has_key && same && !f.api_key.value
      f.keyless.parentElement.hidden = !(keep || (s.needs_key && same && !f.api_key.value))
      if (f.keyless.parentElement.hidden) f.keyless.checked = false
      f.api_key.required = s.needs_key && same && !f.keyless.checked
      f.api_key.placeholder =
        keep && !f.keyless.checked
          ? '密钥已设置，留空沿用或输入新密钥'
          : f.api_key.required
            ? '请重新输入本次运行所需的密钥'
            : '免密服务可留空'
      f.remember.disabled = f.keyless.checked || (keep && s.env_key)
      if (f.remember.disabled) f.remember.checked = false
      form.querySelector('.da-storage').textContent =
        keep && s.env_key && !f.keyless.checked
          ? '沿用启动环境提供的密钥，不会将密钥写入工作区。'
          : f.remember.checked
            ? `密钥将以明文写入工作区的 ${service}.json，仅当前系统用户可读写。`
            : '密钥只保留到本次服务停止。地址和模型名称会保存在本机。'
      reset.hidden = true
      message('')
    }
    form.oninput = sync
    sync()
    if (s.error) message(s.error, 'error')
    else if (notice) message(notice, 'success')
    else if (s.needs_key) message('服务已重新启动，请补充密钥后保存。')
    const draft = () => ({
      base_url: f.base_url.value.trim(),
      model: f.model.value.trim(),
      api_key: dgx() ? '' : f.api_key.value,
      reuse_key: s.has_key && sameService() && !f.api_key.value && !f.keyless.checked,
      ...(duplex ? { protocol: f.protocol.value } : {}),
      ...(duplex && f.protocol.value === 'openai'
        ? {
            voice: f.voice.value.trim(),
            transcription: f.transcription.value.trim(),
            share_summary: f.share_summary.checked,
          }
        : {}),
      remember: f.remember.checked,
      revision: s.revision,
    })
    function submit(action) {
      if (action !== 'clear' && !form.reportValidity()) return
      safe(async () => {
        const probe = action === 'test-collaboration' ? '协作连接' : action === 'test' ? '连接' : ''
        const clear = action === 'clear'
        const data = clear ? { revision: s.revision } : draft()
        const controls = [...form.elements].filter((e) => !e.disabled)
        controls.forEach((e) => (e.disabled = true))
        message(
          probe && dgx()
            ? '正在检查隧道并连接 DGX Spark，首次加载可能需要两分钟…'
            : probe
              ? `正在测试${probe}…`
              : '正在更新配置…',
        )
        try {
          const next = await call('settings/' + service + (action ? '/' + action : ''), data)
          if (probe && duplex) {
            const method = dgx()
              ? 'AgentCPM O5 语音'
              : { tool: '分析工具', transcription: '服务端转写', repeat: '受限复述' }[next.route]
            message(
              `握手成功。输入 ${next.input_rate / 1000} kHz，输出 ${next.output_rate / 1000} kHz，${method}。尚未发送音频或保存更改。`,
              'success',
            )
          } else if (probe) message(`${probe}成功。测试不会保存更改。`, 'success')
          else {
            if (duplex) runtime.duplex = next
            else updated(next)
            display(
              next,
              clear
                ? '工作区配置已清除'
                : duplex
                  ? '已保存。返回工作台，点击 SkyLive 浮标和麦克风，确认开始连续对话。'
                  : '配置已保存。可返回工作台，在「实时协作」中启用模型，或在问数时勾选「使用模型」。',
              duplex,
            )
          }
        } catch (error) {
          if (error.status === 401) throw error
          message(error.message || '操作失败，请重试', 'error')
        } finally {
          controls.forEach((e) => (e.disabled = false))
        }
      })
    }
    f.probe.onclick = () => submit('test')
    if (f.probeCollaboration) f.probeCollaboration.onclick = () => submit('test-collaboration')
    form.onsubmit = (e) => {
      e.preventDefault()
      submit('')
    }
    if (f.clearConfig)
      f.clearConfig.onclick = () => {
        message('')
        reset.hidden = false
        f.cancelClear.focus()
      }
    f.cancelClear.onclick = () => (reset.hidden = true)
    f.confirmClear.onclick = () => submit('clear')
  }
  display(state)
}
