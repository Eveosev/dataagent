import { h, icon, badge, call } from './common.js'
import { platform } from './pages.js'

function connectionForm(s) {
  const status = s.error ? '需检查' : s.needs_key ? '待补充密钥' : s.ready ? '已配置' : '未配置'
  const env = s.source === 'environment'
  const saved = s.source === 'workspace'
  return `<section class="da-surface da-settings-panel">
    <div class="da-form">
      <div class="da-row"><h2>模型连接</h2>${badge(status, s.ready ? 'ok' : '')}</div>
      <p class="da-sub">支持兼容 OpenAI Chat Completions 的模型服务。</p>
      <form id="model-settings" autocomplete="off">
        <label>API 地址 <input type="url" required name="base_url" maxlength="2048" spellcheck="false"
          autocapitalize="off" placeholder="https://api.example.com/v1" value="${h(s.base_url)}">
          <small>支持 HTTPS 和本机 HTTP，可直接粘贴完整的请求地址。</small>
        </label>
        <label>模型名称 <input name="model" required maxlength="256" spellcheck="false" autocapitalize="off"
          placeholder="填写服务商提供的模型 ID" value="${h(s.model)}"></label>
        <div class="da-key">
          <label>API Key <input type="password" name="api_key" maxlength="8192" autocomplete="new-password"
            spellcheck="false" autocapitalize="off"></label>
          <label class="da-setting-check" hidden><input name="keyless" type="checkbox">不使用密钥</label>
        </div>
        <div>
          <label class="da-setting-check"><input type="checkbox" name="remember" ${s.remember ? 'checked' : ''}>在此工作区记住密钥</label>
          <small class="da-storage"></small>
        </div>
        <div class="da-settings-actions">
          <button class="da-btn primary" type="submit">保存配置</button>
          <button class="da-btn" type="button" name="probe">${icon('cycle')}测试连接</button>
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
        <dt>测试连接</dt><dd>发送一条固定测试消息，可能产生少量调用费用。</dd>
        <dt>模型问数</dt><dd>在分析工作台勾选「使用模型」后，本次问题、字段名和类型会发送给上述服务。原始数据行留在本机。</dd>
        <dt>本地执行</dt><dd>模型只生成分析计划。核对字段和计算方式后，由 DataAgent 在本地执行。</dd>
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
      <button type="button">${icon('box')}能力与版本</button>
    </div>
    <div class="da-model-panel"></div>
    <div class="da-version-panel"></div>
  </div>`
  const tabs = root.querySelectorAll('.da-settings-tabs button')
  const model = root.querySelector('.da-model-panel')
  const version = root.querySelector('.da-version-panel')
  function tab(second) {
    tabs[0].setAttribute('aria-pressed', String(!second))
    tabs[1].setAttribute('aria-pressed', String(second))
    model.hidden = second
    version.hidden = !second
    if (second) version.innerHTML = platform(runtime)
    history.replaceState(null, '', second ? '#settings/platform' : '#settings')
  }
  tabs[0].onclick = () => tab(false)
  tabs[1].onclick = () => tab(true)
  tab(showPlatform)

  function display(s, notice = '') {
    model.innerHTML = connectionForm(s)
    const form = model.querySelector('form')
    const f = form.elements
    const result = form.querySelector('.da-connection-result')
    const reset = form.querySelector('.da-reset')
    function message(text, type = '') {
      result.textContent = text
      result.dataset.type = type
    }
    function sync() {
      const same = f.base_url.value.trim() === s.base_url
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
            ? '密钥将以明文写入工作区的 model.json，仅当前系统用户可读写。'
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
      api_key: f.api_key.value,
      reuse_key:
        s.has_key && f.base_url.value.trim() === s.base_url && !f.api_key.value && !f.keyless.checked,
      remember: f.remember.checked,
      revision: s.revision,
    })
    function submit(action) {
      if (action !== 'clear' && !form.reportValidity()) return
      safe(async () => {
        const probe = action === 'test'
        const clear = action === 'clear'
        const data = clear ? { revision: s.revision } : draft()
        const controls = [...form.elements].filter((e) => !e.disabled)
        controls.forEach((e) => (e.disabled = true))
        message(probe ? '正在测试连接…' : '正在更新配置…')
        try {
          const next = await call('settings/model' + (action ? '/' + action : ''), data)
          if (probe) message('连接成功。测试不会保存更改。', 'success')
          else {
            updated(next)
            display(next, clear ? '工作区配置已清除' : '配置已保存。可返回分析工作台勾选「使用模型」。')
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
