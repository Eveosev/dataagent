"""Exercise the browser voice adapter with synthetic events and no device access."""

from urllib.parse import urljoin

import browser
import pytest
from browser import button, shot
from playwright.sync_api import expect

app = browser.app

MOCK_SPEECH = """(() => {
      const define = (key, value) => Object.defineProperty(window, key, { configurable: true, value })
      const log = window.log = {
        inputs: [], outputs: [], submitted: [], partial: [], errors: [], changes: [], interrupts: 0,
        canceled: 0
      }
      class Recognition {
        start() { log.inputs.push(this) }
        abort() { this.aborted = true; this.onerror?.({error:'aborted'}); this.onend?.() }
      }
      define('SpeechRecognition', undefined)
      define('webkitSpeechRecognition', Recognition)
      define('speechSynthesis', {
        speak(msg) { log.outputs.push(msg) },
        cancel() { log.canceled++; log.outputs.at(-1).onerror?.({error:'canceled'}) }
      })
      define('SpeechSynthesisUtterance', class { constructor(text) { this.text = text } })
      window.results = (...parts) => ({
        resultIndex: 0,
        results: parts.map(([transcript, isFinal]) => Object.assign([{transcript}], {isFinal}))
      })
    })()"""


@pytest.fixture
def tab(app):
    # Use the app's real static module on a blank same-origin page. Override both
    # browser dialects before the module evaluates. No speech service is involved.
    app.route(
        "**/voice-test",
        lambda route: route.fulfill(content_type="text/html", body="<title>Test</title>"),
    )
    app.goto(urljoin(app.url, "/voice-test"))
    app.clock.install()
    app.evaluate(MOCK_SPEECH)
    app.evaluate("""async () => {
      const {Voice} = await import('/web/voice.js')
      window.makeVoice = () => new Voice({
        partial: text => log.partial.push(text),
        submit: text => log.submitted.push(text),
        error: message => log.errors.push(message),
        change: () => log.changes.push([voice.listening, voice.speaking]),
        interrupt: () => log.interrupts++,
      })
      window.voice = makeVoice()
    }""")
    return app


def test_continuous_chinese_finals_are_consumed_once(tab):
    assert tab.evaluate("[voice.canListen, voice.canSpeak, voice.listening, voice.speaking]") == [
        True,
        True,
        False,
        False,
    ]
    assert tab.evaluate("[log.inputs.length, log.outputs.length]") == [0, 0]
    tab.evaluate("""() => {
      voice.start(); voice.start()
      window.r = log.inputs[0]
      r.onresult(results(['华',false]))
    }""")
    assert tab.evaluate(
        "[log.inputs.length,r.lang,r.interimResults,r.continuous,voice.listening]"
    ) == [
        1,
        "zh-CN",
        True,
        True,
        True,
    ]
    assert tab.evaluate("[log.partial.at(-1),log.submitted]") == ["华", []]
    tab.evaluate("""() => {
      const first = results(['  华东 ',true], ['看华',false])
      r.onresult(first); r.onresult(first)
    }""")
    assert tab.evaluate("[log.partial.at(-1),log.submitted]") == ["看华", ["华东"]]
    tab.evaluate("""() => {
      r.onresult(results(['华东',true], ['看华南',true]))
      r.onend()
    }""")
    tab.clock.run_for(1200)
    assert tab.evaluate("[log.inputs.length, log.submitted]") == [2, ["华东", "看华南"]]
    tab.evaluate("""() => {
      const active = log.inputs[1]
      const stale = active.onresult, ended = active.onend
      voice.stop()
      stale(results(['迟到',true])); ended()
    }""")
    tab.clock.run_for(1200)
    assert tab.evaluate("[log.inputs.length,voice.listening,log.submitted,log.errors]") == [
        2,
        False,
        ["华东", "看华南"],
        [],
    ]


def test_read_aloud_does_not_capture_itself_and_can_be_interrupted(tab):
    tab.evaluate("voice.speak('朗读测试')")
    assert tab.evaluate("[voice.speaking,log.inputs.length,log.outputs[0].lang]") == [
        True,
        0,
        "zh-CN",
    ]
    tab.evaluate("log.outputs[0].onend()")
    tab.clock.run_for(1000)
    assert tab.evaluate("[voice.speaking,log.inputs.length]") == [False, 0]
    tab.evaluate("""() => {
      voice.start()
      const late = log.inputs[0].onresult
      voice.speak('第一版')
      window.oldEnd = log.outputs.at(-1).onend
      late(results(['第一版',true]))
      voice.speak('第二版')
      oldEnd()
    }""")
    assert tab.evaluate("[voice.listening,voice.speaking,log.submitted,log.canceled]") == [
        False,
        True,
        [],
        1,
    ]
    tab.evaluate("""() => {
      const end = log.outputs.at(-1).onend
      voice.start()
      end()
      log.inputs.at(-1).onresult(results(['改看华南', true]))
    }""")
    assert tab.evaluate(
        "[voice.listening,voice.speaking,log.canceled,log.interrupts,log.submitted]"
    ) == [
        True,
        False,
        2,
        1,
        ["改看华南"],
    ]
    tab.evaluate("voice.speak('新答案'); log.outputs.at(-1).onend()")
    tab.clock.run_for(1000)
    assert tab.evaluate("[voice.listening,voice.speaking,log.errors]") == [True, False, []]
    tab.evaluate("voice.speak('最后一条'); voice.stop(); log.outputs.at(-1).onend()")
    tab.clock.run_for(1000)
    assert tab.evaluate("[voice.listening,voice.speaking,log.inputs.length]") == [False, False, 3]


def test_close_and_permission_denial_are_terminal_until_restart(tab):
    tab.evaluate("""() => {
      voice.start()
      const input = log.inputs.at(-1)
      const ended = input.onend
      input.onerror({error:'not-allowed'})
      ended()
    }""")
    tab.clock.run_for(2000)
    assert tab.evaluate("[voice.listening,log.inputs.length,log.errors.length]") == [False, 1, 1]
    assert "麦克风" in tab.evaluate("log.errors[0]")
    tab.evaluate("""() => {
      voice.start(); voice.speak('华东')
      const end = log.outputs[0].onend
      voice.close(); end()
    }""")
    tab.clock.run_for(2000)
    assert tab.evaluate("[voice.listening, voice.speaking, log.inputs.length]") == [False, False, 2]
    tab.evaluate("voice.start(); log.inputs.at(-1).onend(); voice.close()")
    tab.clock.run_for(2000)
    assert tab.evaluate("[log.inputs.length,log.canceled,log.changes.at(-1)]") == [
        3,
        1,
        [False, False],
    ]
    tab.evaluate("voice.start(); voice.stop(); voice.speak('可以再次朗读'); voice.silence()")
    assert tab.evaluate("[log.inputs.length,log.canceled,log.errors.length]") == [4, 2, 1]


def test_missing_speech_capabilities_leave_text_available(tab):
    tab.evaluate("""() => {
      delete window.webkitSpeechRecognition
      Object.defineProperty(window, 'webkitSpeechRecognition', {value: undefined})
      Object.defineProperty(window, 'speechSynthesis', {value: undefined})
      window.voice = makeVoice()
      voice.start()
      voice.speak("测试")
      voice.close()
    }""")
    assert (
        tab.evaluate("[voice.canListen,voice.canSpeak,voice.listening,voice.speaking]")
        == [False] * 4
    )
    assert tab.evaluate("[log.inputs,log.outputs,log.submitted]") == [[], [], []]


def test_hide_drops_late_callbacks_and_does_not_reopen_the_microphone(tab):
    tab.evaluate("""() => {
      Object.defineProperty(window, 'SpeechRecognition', {value: window.webkitSpeechRecognition})
      Object.defineProperty(window, 'webkitSpeechRecognition', {value: undefined})
      window.voice = makeVoice()
      voice.start()
      const late = log.inputs[0].onresult
      late(results(['还要', false]))
      voice.speak('迟到的播报')
      Object.defineProperty(document, 'hidden', {value: true, configurable: true})
      document.dispatchEvent(new Event('visibilitychange'))
      late(results(['还要对比同比', true]))
      delete document.hidden
      document.dispatchEvent(new Event('visibilitychange'))
    }""")
    tab.clock.run_for(2000)
    assert tab.evaluate("[voice.listening, voice.speaking, log.inputs.length]") == [False, False, 1]
    assert tab.evaluate("[log.outputs, log.submitted, log.partial.at(-1)]") == [[], [], ""]


def expand(page):
    if not page.get_by_label("协作指令", exact=True).is_visible():
        page.keyboard.press("Control+Shift+Space")


def start_dictation(page, count):
    expand(page)
    button(page, "语音输入").click()
    if not count or button(page, "开始听写").is_visible():
        expect(button(page, "开始听写")).to_be_visible()
        assert page.evaluate("log.inputs.length") == count
        shot(page, "mic-permission")
        button(page, "开始听写").click()
    expect(button(page, "停止听写")).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("log.inputs.length") == count + 1


def test_workbench_voice_boundaries_and_barge_in(app):
    page = app
    payload = page.request.get(urljoin(page.url, "/api/workspace")).json()
    payload["platform"].update(model=True, model_name="mock-voice", model_revision="a" * 32)
    page.add_init_script(MOCK_SPEECH)
    page.route("**/api/workspace", lambda route: route.fulfill(json=payload))
    page.reload()
    button(page, "启动 SkyLive").click()
    remote = page.get_by_label("协作使用模型")
    expect(remote).not_to_be_checked()
    assert page.evaluate("[log.inputs.length, log.outputs.length]") == [0, 0]
    calls = []
    page.on("request", lambda req: calls.append(req.url) if req.method == "POST" else None)
    count = 0
    expand(page)
    button(page, "语音输入").click()
    button(page, "暂不开启").click()
    assert page.evaluate("log.inputs.length") == 0
    for action in ("导入数据", "搜索页面", "模型", "直接试算", "收起协作", "取消", "Escape"):
        start_dictation(page, count)
        count += 1
        shot(page, "listening")
        page.evaluate("""() => {
          window.late = log.inputs.at(-1).onresult
          window.ended = log.inputs.at(-1).onend
          late(results(['仅本地草稿', false]))
        }""")
        expect(page.locator(".da-co-reply")).to_contain_text("仅本地草稿")
        if action in ("模型", "直接试算", "收起协作"):
            page.keyboard.press("Control+Shift+Space")
            expand(page)
            if action == "收起协作":
                button(page, action).click()
            else:
                button(page, "协作选项").click()
                (remote if action == "模型" else page.locator(".da-co [name=direct]")).check()
                button(page, "关闭选项").click()
        elif action == "取消":
            page.evaluate("late(results(['哪个区域营收最高',true]))")
            expect(page.get_by_label("协作指令", exact=True)).to_have_value("哪个区域营收最高")
            button(page, "取消转写").click()
        elif action == "Escape":
            page.keyboard.press("Escape")
        else:
            page.locator(
                "#openSearch" if action == "搜索页面" else "[data-act=upload]"
            ).first.click()
            expect(page.locator("dialog[open]")).to_be_visible()
        assert page.evaluate("log.inputs.at(-1).aborted === true"), action
        page.evaluate("late(results(['仅本地草稿',true])); ended()")
        if action in ("导入数据", "搜索页面"):
            page.keyboard.press("Escape")
            expect(page.locator("dialog[open]")).to_have_count(0)
        expect(page.locator(".da-co-reply")).not_to_contain_text("仅本地草稿")
        assert page.evaluate("log.inputs.length") == count, action
        assert not calls, action

    expand(page)
    button(page, "协作选项").click()
    remote.uncheck()
    page.locator(".da-co [name=read]").check()
    button(page, "关闭选项").click()
    for i, action in enumerate(("停止", "Escape", "插话"), 1):
        start_dictation(page, count)
        count += 1
        before = len(calls)
        page.evaluate("log.inputs.at(-1).onresult(results(['哪个区营收最高',true]))")
        draft = page.get_by_label("协作指令", exact=True)
        expect(draft).to_have_value("哪个区营收最高")
        assert len(calls) == before
        assert page.evaluate("log.inputs.at(-1).aborted === true")
        draft.fill("哪个区域营收最高？")
        shot(page, "transcribed")
        button(page, "发送协作指令").click()
        expect(button(page, "插话")).to_be_visible(timeout=20000)
        expect(page.locator(".da-co-reply")).to_contain_text("2,310,893")
        assert page.evaluate("log.outputs.length") == i
        page.evaluate("() => { window.lateEnd = log.outputs.at(-1).onend }")
        if action == "Escape":
            page.keyboard.press("Escape")
        else:
            button(page, action).click()
        page.evaluate("lateEnd()")
        assert page.evaluate("log.canceled") == i, action
        if action == "插话":
            expect(button(page, "停止听写")).to_have_attribute("aria-pressed", "true")
            assert page.evaluate("log.inputs.length") == count + 1
            page.evaluate("log.inputs.at(-1).onresult(results(['等等，换华南',false]))")
            expect(page.locator(".da-co-reply")).to_have_text("等等，换华南")
            button(page, "停止听写").click()
        else:
            assert page.evaluate("log.inputs.length") == count, action
