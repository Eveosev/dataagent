import { h, icon, number, metricTitle, unit, title, skyIcon } from './common.js'
import { Duplex } from './duplex.js'
import { Voice } from './voice.js'
import { SkyPosition } from './skylive-position.js'

const anchors = {
  types: '.da-types',
  chart: '.da-chart',
  summary: '.da-summary',
  filters: '.da-basis [data-act=edit]',
  evidence: '.da-basis [data-act=proof]',
  adopt: '[data-act=adopt]',
}
const symbols = {
  open: 'orb',
  options: 'input',
  mic: 'microphone',
  collapse: 'close',
  'end-mic': 'cancel',
  listen: 'listen',
}
const control = (action, name, glyph, label = '') =>
  `<button type="button" data-co="${action}" title="${name}" aria-label="${name}">${symbols[action] ? skyIcon(symbols[action]) : glyph ? icon(glyph) : ''}${label}</button>`

function markup(platform) {
  return `<div class="sky-dock">
    ${control('open', '展开 SkyLive', 'modality')}
    <div class="sky-suggestion">
      <button type="button" data-co="write" aria-label="输入其他问题" title="输入其他问题">${skyIcon('follow')}</button>
      <button type="button" data-co="suggest"><span></span>${skyIcon('send')}</button>
    </div>
    <form class="da-co-input">
      ${control('options', '协作选项', 'modality')}
      <textarea rows="1" placeholder="说点什么，或输入问题" aria-label="协作指令" maxlength="500" autocomplete="off" spellcheck="false"></textarea>
      <span class="sky-reviewed">已停听</span>
      ${control('cancel-draft', '取消转写', '', '取消')}
      ${control('mic', '语音输入', 'microphone')}
      ${control('collapse', '收起协作', 'close')}
      ${control('shorten', '收起长问题', '', '收起')}
      <button type="submit" aria-label="发送协作指令" title="发送协作指令">${skyIcon('send')}${skyIcon('submit')}<span>发送</span></button>
    </form>
    <div class="sky-activity">
      <button type="button" data-co="change" title="输入新问题">${skyIcon('pending')}${skyIcon('listening')}<span class="da-co-state" role="status"></span></button>
      ${control('barge', '插话', 'microphone')}
      ${control('stop', '停止', '', '停止')}
      ${control('end-mic', '停止听写', 'close')}
      ${control('mute', '静音麦克风', 'microphone')}
      ${control('disconnect', '结束连续对话', 'close')}
    </div>
    <div class="sky-pop sky-menu" hidden>
      <div class="sky-pop-title">SkyLive ${control('close-pop', '关闭选项', 'close')}</div>
      <button data-co="example"></button>
      <button data-co="restore" hidden>恢复长问题</button>
      <button data-co="deselect"></button>
      ${
        platform.model
          ? `<label><input type="checkbox" aria-label="协作使用模型" name="remote">使用 ${h(platform.model_name)}</label>
        <div class="da-co-notice" hidden>发送问题、可用维度、视图结构和选区引用。
          <label><input type="checkbox" name="direct">直接试算，采用后保存</label>
        </div>`
          : `<button data-co="settings">${icon('settings')}设置模型</button>`
      }
      <label><input type="checkbox" name="read">通过浏览器朗读讲解</label>
      <button data-co="dictate" hidden>浏览器听写</button>
      <button data-co="duplex">${icon('microphone')}${platform.duplex?.ready ? '开始连续对话' : '配置全双工模型'}</button>
      <button data-co="trace">${icon('trace')}协作追踪</button>
    </div>
    <div class="sky-pop da-co-permission" hidden>
      <div class="sky-pop-title"></div><p></p>
      <label class="sky-option" hidden><input type="checkbox" name="video">共享当前图表与选区（含分组、数值）</label>
      <label class="sky-option" hidden><input type="checkbox" name="local_dictation">用这台 Mac 离线听写中文问题</label>
      <label class="sky-option" hidden><input type="checkbox" name="sidecar">浏览器同步听写，可能使用在线服务</label>
      <div class="sky-row">${control('cancel-mic', '暂不开启', '', '暂不开启')}
        ${control('listen', '开始听写', 'microphone', '开始听写')}
        ${control('connect', '开始连续对话', 'modality', '开始连续对话')}</div>
    </div>
    <div class="sky-pop da-co-review" hidden>
      <div class="sky-pop-title">核对模型建议</div><p></p>
      <div class="sky-row"><button data-co="reject">取消</button><button data-co="modify">修改</button><button data-co="approve">预览结果</button></div>
    </div>
  </div>
  <div class="da-co-reply" role="status" aria-live="polite" hidden></div>`
}

export class Collaborator {
  constructor(view, live, platform, demo, handlers) {
    this.live = live
    this.platform = platform
    this.handlers = handlers
    this.demo = demo
    this.mark = live.focus?.label
    this.quick = !!live.preview || !!live.focus
    if (handlers.showGrowth && !live.preview && live.root.scope_filters && live.root.insights?.growth) {
      this.savedContribution = true
      this.quick = false
      this.applyGuidance(live.root.insights.growth)
    }
    const node = document.createElement('section')
    this.node = node
    node.className = 'da-co'
    node.setAttribute('aria-label', '实时协作')
    node.innerHTML = markup(platform)
    view.before(node)
    this.find = (selector) => node.querySelector(selector)
    this.button = (key) => this.find('[data-co="' + key + '"]')
    this.input = this.find('textarea')
    this.reply = this.find('.da-co-reply')
    this.read = this.find('[name=read]')
    this.remote = this.find('[name=remote]')
    this.direct = this.find('[name=direct]')
    this.voice = new Voice({
      partial: (text) => {
        this.partial = text
        this.refresh()
      },
      submit: (q) => {
        this.voice.stop()
        if (this.closed || document.hidden || document.querySelector('dialog[open]')) return
        if (q.length > 500) return this.message('听写超过 500 字，请分段说。')
        this.transcribed = true
        this.expand(q)
      },
      change: () => this.refresh(),
      error: (message) => this.message(message),
      interrupt: () => this.halt(),
    })
    this.read.disabled = !this.voice.canSpeak
    this.button('dictate').hidden = !(this.voice.canListen && platform.duplex?.ready)
    this.input.oninput = () => this.refresh()
    this.input.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.isComposing && !e.shiftKey) {
        e.preventDefault()
        this.find('form').requestSubmit()
      }
    }
    this.find('form').onsubmit = (e) => {
      e.preventDefault()
      const text = this.input.value.trim()
      if (text) {
        this.input.value = ''
        this.transcribed = false
        this.ask(text)
      }
    }
    node.onclick = (e) => {
      const button = e.target.closest('[data-co]')
      if (button?.dataset.co === 'open' && this.position.moved && e.detail) {
        clearTimeout(this.openDelay)
        if (e.detail >= 2) this.position.reset()
        else this.openDelay = setTimeout(() => this.expand(), 240)
      } else if (button) this.handle(button.dataset.co)
      else if (e.target.closest('.da-co-reply')) this.clearReply()
    }
    this.events = new AbortController()
    const { signal } = this.events
    document.addEventListener(
      'pointerdown',
      (e) => {
        if (node.contains(e.target) || e.target.closest('[data-act=end-skylive], dialog[open]')) return
        this.collapse()
      },
      { capture: true, signal },
    )
    document.addEventListener(
      'visibilitychange',
      () => {
        if (document.hidden) this.stopAudio()
      },
      { signal },
    )
    window.addEventListener('pagehide', () => this.stopAudio(), { signal })
    this.modals = new MutationObserver(() => {
      if (document.querySelector('dialog[open]')) this.stopAudio()
    })
    this.modals.observe(document.body, { subtree: true, attributes: true, attributeFilter: ['open'] })
    this.read.onchange = () => {
      if (!this.read.checked) this.voice.silence()
    }
    if (this.remote) {
      this.direct.onchange = () => this.stopAudio()
      this.remote.onchange = () => {
        this.stopAudio()
        this.direct.checked = false
        if (this.live.pending) this.halt()
        if (this.review) this.handle('reject')
        this.refresh()
      }
    }
    this.position = new SkyPosition(
      this.find('.sky-dock'),
      ['open', 'options', 'write', 'change'].map(this.button),
      this.reply,
    )
    this.refresh()
    this.position.layout()
  }

  close() {
    this.closed = true
    clearTimeout(this.openDelay)
    this.stopAudio()
    this.events.abort()
    this.modals.disconnect()
    this.position.close()
    this.node.remove()
    this.unmark()
  }

  stopAudio() {
    this.voice.close()
    this.disconnect()
    this.permission = false
    this.refresh()
  }

  applyGuidance(guidance) {
    this.reconnect = false
    this.card = guidance.card
    this.text = guidance.text
    this.anchor = guidance.anchor
    this.mark = guidance.label
  }

  suggestion() {
    const view = this.live.preview || this.live.root
    if (this.live.focus) {
      if (this.demo && view.plan.group === '区域') return '只看这个，按渠道分组'
      return '解释这个'
    }
    if (this.demo && view.plan.group === '区域') return '哪个区域营收最高？'
    if (view.plan.group && view.prior && ['sum', 'count'].includes(view.plan.op)) return '谁贡献了最多增长？'
    return view.plan.group ? '哪一组最高？' : '解释这张图'
  }

  collapse() {
    this.menu = this.permission = this.expanded = false
    this.voice.stop()
    this.refresh()
  }

  expand(draft) {
    this.expanded = true
    this.menu = this.permission = false
    if (draft !== undefined) this.input.value = draft
    this.refresh()
    this.input.focus({ preventScroll: true })
  }

  toggle() {
    if (this.expanded) this.collapse()
    else if (this.voice.listening || this.audio) this.stopAudio()
    else this.expand()
  }

  escape() {
    if (this.permission || this.menu) return this.expand()
    if (this.live.pending || this.voice.speaking || this.voice.listening || this.audio) return this.halt()
    if (this.review) return this.handle('reject')
    if (this.expanded) return this.collapse()
    this.handlers.exit()
  }

  refresh() {
    if (this.closed) return
    const pending = this.live.pending
    const { voice, audio } = this
    const state = this.find('.da-co-state')
    const busy = !!pending || voice.speaking || voice.listening || !!audio
    state.textContent = voice.speaking
      ? '正在朗读'
      : voice.listening
        ? '正在听写'
        : pending
          ? '正在核对结果'
          : this.audioState || ''
    const form = this.find('form')
    const writing = this.expanded && !voice.listening && !audio
    const suggestion = this.suggestion()
    const selected = this.live.focus?.label
    const quick = this.quick && !writing && !busy && !this.review
    this.button('open').hidden = writing || busy || !!quick
    this.find('.sky-suggestion').hidden = !quick
    this.find('.sky-suggestion').classList.toggle('prompt', selected == null)
    this.button('suggest').querySelector('span').textContent =
      selected != null ? '追问' + selected : suggestion
    this.find('.sky-activity').hidden = !busy || writing
    this.button('change').ariaLabel = this.button('change').title = voice.listening
      ? '完成听写'
      : '输入新问题'
    this.find('.sky-activity').classList.toggle('listening', !!voice.listening || (!!audio && !pending))
    this.button('stop').hidden = !pending && !voice.speaking && !this.playing
    this.button('end-mic').hidden = !voice.listening
    this.button('end-mic').setAttribute('aria-pressed', voice.listening)
    this.button('barge').hidden = !!audio || !voice.speaking || !voice.canListen
    this.button('mute').hidden = !audio || !audio.ready
    this.button('disconnect').hidden = !audio
    this.button('mute').setAttribute('aria-pressed', !!audio?.muted)
    this.button('mute').ariaLabel = this.button('mute').title = audio?.muted ? '恢复麦克风' : '静音麦克风'
    form.hidden = !writing
    if (writing) {
      const sending = !!this.input.value.trim()
      form.classList.toggle('reviewed', !!this.transcribed)
      const long = !this.transcribed && (this.input.value.length > 19 || this.input.value.includes('\n'))
      form.classList.toggle('long', long)
      this.button('shorten').hidden = !long
      this.button('cancel-draft').hidden = !this.transcribed
      this.button('collapse').hidden = sending || !!this.transcribed
      this.button('options').hidden = !!this.transcribed || long
      this.button('mic').hidden = sending || !!this.transcribed
      const send = this.find('button[type=submit]')
      send.hidden = !sending && !this.transcribed
      send.disabled = !sending
      this.input.style.height = 'auto'
      this.input.style.height = Math.min(114, this.input.scrollHeight) + 'px'
    }
    this.find('.sky-menu').hidden = !this.menu
    this.find('.da-co-notice')?.toggleAttribute('hidden', !this.remote?.checked)
    this.button('example').textContent = suggestion
    this.button('restore').hidden = !this.longDraft
    this.button('deselect').hidden = selected == null
    this.button('deselect').textContent = '取消选区 · ' + (selected ?? '')
    this.find('.da-co-permission').hidden = !this.permission
    this.find('.da-co-review').hidden = !this.review || !!pending || !!this.menu || !!this.permission
    if (this.review) {
      const plan = this.review.plan
      const group = plan.group ? '按' + plan.group + '分组' : '不分组'
      const format = { bar: '柱状图', line: '折线图', table: '表格' }[plan.chart]
      this.find('.da-co-review p').textContent = [
        group,
        format,
        ...plan.filters.map((x) => x.field + ' = ' + x.value),
      ].join(' · ')
    }
    this.refreshReply()
    this.position?.request()
  }

  refreshReply() {
    const node = this.reply
    const copy = this.partial || this.echo?.text || this.text
    node.hidden = !copy || !!this.permission || !!this.menu
    node.classList.toggle('sky-guidance', !!this.anchor && !this.partial)
    if (node.hidden) {
      node.replaceChildren()
      return
    }
    if (this.echo && !this.partial) {
      node.innerHTML = `<b>请核对模型复述</b><div>${h(copy)}</div>
        <div class="sky-row"><button data-co="edit-echo">修改文字</button><button data-co="accept-echo">确认试算</button></div>`
      node.title = ''
      return
    }
    const card = this.partial ? null : this.card
    if (this.reconnect && !this.partial && !this.audio) {
      node.innerHTML = `<div>${h(copy)}</div>
        <div class="sky-row"><button data-co="duplex">重新连接语音</button></div>`
    } else if (!card) node.textContent = copy
    else {
      const inspect = this.mark != null && !this.audio && !this.voice.listening && !this.live.pending
      // Keep Studio's original focus target through mic shutdown and drawer interaction.
      if (
        this.renderedCard === card &&
        node.querySelector('.sky-card-title') &&
        !!this.button('inspect') === inspect
      )
        return
      this.renderedCard = card
      node.innerHTML = `<div class="sky-card-title"><b>${h(card.title)}</b>${card.percent ? '<strong>' + h(card.percent) + '</strong>' : ''}
        ${inspect ? '<button type="button" data-co="inspect" title="查看分组详情" aria-label="查看分组详情" aria-controls="drawer" aria-haspopup="dialog">' + icon('chevron') + '</button>' : ''}</div>
        <div>${h(card.detail)}</div>${Number.isFinite(card.progress) ? `<progress max="100" value="${card.progress}" aria-label="增长贡献"></progress>` : ''}`
    }
    node.title = this.partial ? '' : copy
  }

  permit(duplex) {
    this.permission = true
    this.menu = false
    const pop = this.find('.da-co-permission')
    pop.querySelector('.sky-pop-title').textContent = duplex ? '开启连续对话？' : '开启语音输入？'
    const provider = this.platform.duplex
    const host = provider.host && provider.protocol !== 'agentcpm-o5' ? '（' + provider.host + '）' : ''
    pop.querySelector('p').textContent =
      (duplex
        ? '麦克风会持续向 ' + provider.model + host + ' 发送声音。可随时插话，采用后才保存。'
        : '浏览器可能使用在线语音服务。听写后先核对文字，再由你发送。') +
      (this.remote?.checked ? '已启用协作模型，问题也会发送至该模型。' : '')
    const chart = pop.querySelector('[name=video]')
    const local = pop.querySelector('[name=local_dictation]')
    const sidecar = pop.querySelector('[name=sidecar]')
    chart.checked = sidecar.checked = false
    local.checked = duplex && !!provider.local_dictation
    local.parentElement.hidden = !local.checked
    chart.parentElement.hidden =
      !duplex || !provider.protocol.startsWith('minicpm') || !document.querySelector('.da-chart svg')
    sidecar.parentElement.hidden =
      !duplex || !!provider.local_dictation || provider.protocol === 'openai' || !this.voice.canListen
    if (duplex && provider.share_summary) pop.querySelector('p').textContent += '允许回传已核验的结果摘要。'
    if (duplex && provider.protocol !== 'openai') {
      pop.querySelector('p').textContent += ['agentcpm-o5', 'o5-realtime'].includes(provider.protocol)
        ? (provider.protocol === 'agentcpm-o5' ? '每通最长 10 分钟。' : '') +
          '听写的问题自动试算，未启用听写时需先核对模型复述。'
        : '默认只识别模型按约定复述的问题。'
      if (this.read.checked)
        pop.querySelector('p').textContent += '将通过浏览器朗读核验结果，可能使用在线语音服务。'
    }
    this.button('listen').hidden = duplex
    this.button('connect').hidden = !duplex
    this.refresh()
  }

  handle(key) {
    switch (key) {
      case 'open':
        if (this.savedContribution) return this.handlers.exit()
        if (this.card?.percent && this.live.preview) {
          this.handlers.select(null)
          return
        }
        return this.expand()
      case 'restore': {
        const draft = this.longDraft
        this.longDraft = null
        return this.expand(draft)
      }
      case 'shorten':
        if (this.mark != null && this.demo && this.live.root.plan.group === '区域') {
          this.longDraft = this.input.value
          return this.expand(this.suggestion())
        }
        return this.collapse()
      case 'write':
        return this.expand()
      case 'options':
        this.menu = !this.menu
        this.permission = false
        return this.refresh()
      case 'close-pop':
      case 'cancel-mic':
        return this.expand()
      case 'settings':
        return this.handlers.settings()
      case 'trace':
        return this.handlers.trace()
      case 'inspect':
        this.button('inspect')?.focus({ preventScroll: true })
        return this.handlers.inspect(this.mark)
      case 'deselect':
        this.menu = false
        return this.select(null)
      case 'example':
        return this.expand(this.suggestion())
      case 'suggest':
        if (this.input.value) return this.expand()
        if (this.live.focus) return this.expand(this.suggestion())
        return this.ask(this.suggestion())
      case 'change':
        if (this.voice.listening) {
          const draft = this.partial
          this.voice.stop()
          this.transcribed = !!draft
          return this.expand(draft || '')
        }
        this.halt()
        return this.expand()
      case 'collapse':
        return this.collapse()
      case 'mic':
      case 'barge':
      case 'dictate':
        if (this.platform.duplex?.ready && key === 'mic') return this.permit(true)
        if (!this.voice.canListen) return this.message('浏览器不支持听写。可输入文字或配置全双工模型。')
        if (!this.allowedMic) return this.permit(false)
        return this.handle('listen')
      case 'listen':
        this.allowedMic = true
        this.permission = this.expanded = this.menu = false
        this.clearReply()
        this.voice.start()
        return this.refresh()
      case 'end-mic':
        this.voice.stop()
        return this.expand()
      case 'cancel-draft':
        this.transcribed = false
        return this.expand('')
      case 'stop':
        if (this.audio) return this.interrupt()
        return this.halt()
      case 'duplex':
        if (!this.platform.duplex?.ready) return this.handlers.settings('duplex')
        return this.permit(true)
      case 'connect':
        return this.connect()
      case 'mute':
        this.voice.silence()
        return this.audio?.mute()
      case 'disconnect':
        return this.disconnect()
      case 'accept-echo': {
        const echo = this.echo
        if (!this.audio || !echo) return
        this.clearReply()
        if (this.audio.snapshot() !== echo.snapshot) return this.message('选区或图表已变化，请确认后再问。')
        return this.audio.question(echo.text, echo.id)
      }
      case 'edit-echo': {
        const text = this.echo?.text
        if (!text) return
        this.halt()
        this.transcribed = true
        return this.expand(text)
      }
      case 'approve': {
        const proposal = this.review
        this.review = null
        this.live.submit(proposal.question, undefined, proposal)
        break
      }
      case 'modify':
        this.handlers.edit(this.review)
        this.review = null
        this.refresh()
        break
      case 'reject':
        this.live.dismiss(this.review)
        this.review = null
        this.message('已保留原图。')
        break
    }
  }

  interrupt() {
    this.voice.close()
    if (this.live.pending) this.live.stop().catch(this.handlers.error)
    this.audio?.interrupt()
    this.clearReply()
  }

  disconnect() {
    const audio = this.audio
    if (!audio) return
    this.audio = null
    this.partial = ''
    this.echo = null
    this.voice.silence()
    this.playing = false
    this.audioState = ''
    audio.close()
    this.refresh()
  }

  async connect() {
    this.permission = this.expanded = this.menu = false
    this.voice.close()
    this.clearReply()
    try {
      if (this.closed || document.hidden || this.audio || document.querySelector('dialog[open]')) return
      const audio = (this.audio = new Duplex(
        this.live,
        this.platform.duplex,
        {
          state: (label, playing) => {
            this.audioState = label
            this.playing = playing
            this.refresh()
          },
          narrate: this.read.checked && this.platform.duplex.protocol !== 'openai',
          reading: () => this.voice.speaking,
          interrupt: () => {
            this.voice.silence()
            if (this.live.pending) this.live.stop().catch(this.handlers.error)
            this.clearReply()
          },
          question: (q, id) => this.ask(q, 'audio', id),
          caption: (text) => {
            this.echo = null
            this.partial = text ? '模型字幕 · ' + text : ''
            this.refresh()
          },
          echo: (text, id) => {
            this.clearReply()
            this.echo = { text, id, snapshot: audio.snapshot() }
            this.refresh()
          },
          notice: (msg) => this.message(msg),
          error: (msg, reconnect) => {
            this.disconnect()
            this.message(msg, reconnect)
          },
        },
        {
          video: this.find('[name=video]').checked,
          sidecar: this.find('[name=sidecar]').checked,
          local_dictation: this.find('[name=local_dictation]').checked,
        },
      ))
      await audio.start()
    } catch {
      this.disconnect()
      this.message('无法启动连续对话，请检查浏览器的麦克风权限或改用文字。')
    }
  }

  clearReply() {
    this.reconnect = false
    this.echo = null
    this.unmark()
    this.card = this.anchor = this.text = null
    this.refresh()
  }

  message(text, reconnect = false) {
    this.reconnect = reconnect
    this.echo = null
    this.card = this.anchor = null
    this.text = text
    this.refresh()
  }

  select(label) {
    if (label != null && label === this.live.focus?.label && this.quick) return this.expand(this.suggestion())
    if (this.live.pending) return this.message('请先停止本轮，再选择分组。')
    this.handlers.select(label)
  }

  selected(explain = true) {
    this.clearReply()
    this.savedContribution = false
    this.quick = !!this.live.focus || !!this.live.preview
    this.mark = this.live.focus?.label
    const view = this.live.preview || this.live.root
    if (explain && this.live.focus) {
      const growth = view.scope_filters && view.insights?.growth
      if (growth && this.mark === growth.label) {
        this.applyGuidance(growth)
        this.quick = false
      } else if (growth) return this.ask('这个分组贡献了多少增长', 'point')
      else if (this.mark === view.insights?.top?.label) this.applyGuidance(view.insights.top)
      else {
        const point = view.rows.find((x) => x.label === this.mark)
        if (point && point.value != null && view.current.check.ok)
          this.applyGuidance({
            label: this.mark,
            anchor: 'point',
            text:
              String(this.mark) + ' · ' + metricTitle(view) + ' ' + number(point.value) + ' ' + unit(view),
          })
      }
    }
    this.refresh()
  }

  halt() {
    this.interrupt()
    this.disconnect()
    this.quick = !!this.live.focus
    this.refresh()
  }

  ask(question, origin = 'text', voiceRef) {
    if (this.closed) return
    if (/^(停|停下|停止|先停一下|打断)[。！! ]*$/.test(question)) return this.interrupt()
    if (/^(结束协作|退出协作)[。！! ]*$/.test(question)) return this.handlers.exit()
    if (/^(回退|退回上一步|撤销预览)[。！! ]*$/.test(question)) return this.handlers.undo()
    if (question.length > 500) return this.message('单次指令请控制在 500 字内。')
    this.voice.close()
    if (origin !== 'audio') this.audio?.interrupt()
    this.review = this.longDraft = null
    this.menu = this.permission = this.expanded = this.quick = this.savedContribution = false
    if (!this.card) this.clearReply()
    const model = origin !== 'point' && !!this.remote?.checked
    return this.live.submit(
      question,
      undefined,
      undefined,
      {
        chart: this.handlers.chart(),
        model_revision: model ? this.platform.model_revision : undefined,
        direct_preview: !!this.direct?.checked && model,
      },
      voiceRef,
    )
  }

  update(status, result) {
    const { guidance, review, error } = this.live.state
    this.review = review?.method === 'model' ? review : null
    this.anchor = guidance?.anchor
    this.card = guidance?.card
    this.mark = this.live.focus?.label ?? guidance?.label
    this.text = guidance?.text || error || ''
    if (
      !guidance &&
      !error &&
      ['ready', 'interrupted'].includes(status) &&
      this.mark != null &&
      result.insights?.top?.label === this.mark
    )
      this.applyGuidance(result.insights.top)
    this.quick = (!!this.live.focus && !this.card?.percent) || status === 'preview'
    this.refresh()
    let speech = this.text
    if (status === 'preview') {
      speech =
        result.scope_filters.map((x) => x.value).join(' · ') +
        title(result) +
        '，' +
        (result.current.check.empty
          ? '当前条件没有可用数值。'
          : '本期' +
            metricTitle(result) +
            '为 ' +
            number(result.current.total.value) +
            ' ' +
            unit(result) +
            '。')
    }
    if (document.hidden || document.querySelector('dialog[open]') || error) return
    if (
      speech &&
      this.read.checked &&
      (!this.audio || (this.audio.handlers.narrate && !this.audio.muted)) &&
      ['preview', 'guided'].includes(status)
    )
      this.voice.speak(speech)
  }

  unmark() {
    document.querySelectorAll('.da-co-target').forEach((el) => el.classList.remove('da-co-target'))
  }

  annotate() {
    this.unmark()
    this.position.bind()
    if (this.audio) requestAnimationFrame(() => this.audio?.refreshChart())
    if (!this.anchor || this.anchor === 'point') return
    const target = document.querySelector(anchors[this.anchor]) || document.querySelector('.da-summary')
    target?.classList.add('da-co-target')
    target?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
}
