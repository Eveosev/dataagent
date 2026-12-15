// Browser dictation is opt-in. Only final recognition results reach submit().
export class Voice {
  constructor({ partial, submit, change, error, interrupt }) {
    this.partial = partial
    this.submit = submit
    this.change = change
    this.error = error
    this.interrupt = interrupt
    this.Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    this.canListen = typeof this.Recognition === 'function'
    this.canSpeak =
      typeof window.SpeechSynthesisUtterance === 'function' &&
      typeof window.speechSynthesis?.speak === 'function' &&
      typeof window.speechSynthesis.cancel === 'function'
    this.enabled = false
    this.hide = () => {
      if (document.hidden) this.close()
    }
  }

  get speaking() {
    return !!this.output
  }

  get listening() {
    return this.enabled && !this.speaking
  }

  start() {
    if (this.listening) return
    if (!this.canListen) return this.error('此浏览器不支持语音识别，请使用文字输入。')
    if (document.hidden) return
    if (this.speaking) {
      this.#cancel()
      this.interrupt()
    }
    this.enabled = true
    document.addEventListener('visibilitychange', this.hide)
    this.#listen()
  }

  #listen() {
    if (!this.listening || this.input) return
    if (document.hidden) return this.close()
    try {
      const input = new this.Recognition()
      this.input = input
      input.lang = 'zh-CN'
      input.continuous = true
      input.interimResults = true
      // Results are cumulative within one recognition run. Consume final slots,
      // not strings: two separate turns may legitimately contain the same words.
      let consumed = 0
      input.onresult = ({ results }) => {
        if (this.input !== input) return
        let final = '',
          draft = ''
        for (let i = consumed; i < results.length; i++) {
          const text = results[i][0]?.transcript || ''
          if (results[i].isFinal) {
            final += text
            consumed = i + 1
          } else draft += text
        }
        this.draft = draft.trim()
        this.partial(this.draft)
        if (final.trim() && this.input === input) this.submit(final.trim())
      }
      input.onerror = ({ error }) => {
        if (this.input !== input || error === 'no-speech') return
        this.stop()
        this.error(
          error === 'not-allowed' || error === 'service-not-allowed'
            ? '无法使用麦克风，请检查浏览器权限或改用文字输入。'
            : '语音识别已停止，请重试或改用文字输入。',
        )
      }
      input.onend = () => {
        if (this.input !== input) return
        this.input = null
        this.draft = ''
        this.partial('')
        // Browsers may end continuous recognition after a pause.
        this.timer = setTimeout(() => this.#listen(), 300)
      }
      input.start()
      this.change()
    } catch {
      this.stop()
      this.error('无法启动麦克风，请检查权限或改用文字输入。')
    }
  }

  #pause() {
    clearTimeout(this.timer)
    const input = this.input
    this.input = null
    // Invalidate first: abort may itself dispatch error/end and delayed results.
    if (input) {
      try {
        input.abort()
      } catch {
        input.stop?.()
      }
    }
    this.draft = ''
    this.partial('')
  }

  stop() {
    if (!this.enabled) return
    this.enabled = false
    document.removeEventListener('visibilitychange', this.hide)
    this.#pause()
    this.change()
  }

  speak(text) {
    if (!text?.trim() || this.draft) return
    if (!this.canSpeak) return this.error('此浏览器无法朗读，请查看文字结果。')
    // Suspend recognition before playback. The microphone button can still
    // cancel speech immediately, without feeding the speaker back as a question.
    if (this.listening) this.#pause()
    this.#cancel()
    try {
      const output = new SpeechSynthesisUtterance(text)
      this.output = output
      output.lang = 'zh-CN'
      const local = window.speechSynthesis
        .getVoices?.()
        .find((v) => v.localService && /^zh[-_](CN|Hans)/i.test(v.lang))
      if (local) output.voice = local
      output.onend = () => {
        if (this.output === output) this.#resume()
      }
      output.onerror = () => {
        if (this.output !== output) return
        this.#resume()
        this.error('朗读失败，请查看文字结果。')
      }
      window.speechSynthesis.speak(output)
      this.change()
    } catch {
      this.#resume()
      this.error('无法启动朗读，请查看文字结果。')
    }
  }

  #resume() {
    this.output = null
    if (this.enabled) this.timer = setTimeout(() => this.#listen(), 250)
    this.change()
  }

  #cancel() {
    if (!this.output) return
    this.output = null
    window.speechSynthesis.cancel()
  }

  silence() {
    if (!this.speaking) return
    this.#cancel()
    this.#resume()
  }

  close() {
    this.stop()
    this.silence()
  }
}
