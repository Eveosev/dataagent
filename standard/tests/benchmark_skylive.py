"""Opt-in local performance/reordering checks. No upstream account or audio device needed."""

import random
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import browser
import test_realtime as rt

from dataagent_standard.duplex import DuplexGate

app = browser.app
live = rt.live


def test_local_chrome_feedback(app):
    """Synthetic chart click to visible marker, submission to preview, WebAudio stop to next frame."""
    browser.button(app, "启动 SkyLive").click()
    browser.button(app, "展开 SkyLive").wait_for()
    samples = app.evaluate("""async () => {
        const {Playback} = await import('/web/voice-playback.js')
        const clock = new AudioContext()
        await clock.resume()
        const player = new Playback(clock, () => {}, () => {})
        const silence = btoa('\\0'.repeat(24000))
        const $ = selector => document.querySelector(selector)
        const frame = () => new Promise(resolve => requestAnimationFrame(resolve))
        async function until(predicate, name) {
            const start = performance.now()
            do {
                await frame()
                if (performance.now() - start > 5000) throw new Error(name + ' timed out')
            } while (!predicate())
        }
        const times = {select: [], preview: [], stop: []}
        for (let n=-3; n<100; n++) {
            if ($('.da-co-mark')) $('[data-co=deselect]').click()
            await until(() => $('.da-hit') && !$('.da-co-mark'), 'reset selection')
            const t0 = performance.now()
            $('.da-hit').dispatchEvent(new MouseEvent('click', {bubbles:true}))
            await until(() => $('.da-co-mark')?.getBoundingClientRect().width > 0, 'select')
            const t1 = performance.now()
            $('#ask textarea').value = '只看这个，按渠道分组'
            $('#ask textarea').dispatchEvent(new Event('input', {bubbles:true}))
            $('#ask').requestSubmit()
            await until(() => $('.da-preview-bar')?.innerText.includes('未保存')
              && $('.da-result h1').innerText.includes('渠道') && $('.da-hit'), 'preview')
            const t2 = performance.now()
            $('[data-act=undo-preview]').click()
            await until(() => !$('.da-preview-bar') && $('.da-hit'), 'revert')
            player.append({response:String(n),seq:0,format:'pcm16',data:silence},24000)
            await frame()
            await frame()
            if (!player.playing || clock.state !== 'running') throw Error('audio not running')
            const t3 = performance.now()
            player.stop()
            await until(() => !player.playing && !player.queue.length, 'stop')
            if (n>=0) {
                times.select.push(t1-t0)
                times.preview.push(t2-t1)
                times.stop.push(performance.now()-t3)
            }
        }
        await clock.close()
        return times
    }""")
    p95 = {name: round(sorted(values)[94], 1) for name, values in samples.items()}
    print("100 warm local cycles, p95 (ms)", p95)
    assert p95["select"] <= 100 and p95["preview"] <= 500 and p95["stop"] <= 150, p95


def test_100_late_results(live, monkeypatch):
    """Release the old query after replacement, with out-of-order media and tool events."""
    c, ws, key, path, start = live
    rng = random.Random(24)
    real = ws.preview
    ready, release = Event(), Event()

    def delayed(*args, **kwargs):
        result = real(*args, **kwargs)
        if result["current"]["total"]["value"] == 2310893:
            ready.set()
            assert release.wait(10)
            time.sleep(rng.uniform(0, 0.005))
        return result

    monkeypatch.setattr(ws, "preview", delayed)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i in range(100):
            if i:
                start = c.post(rt.API + "/sessions", json={"run": start["base"]["run"]}).json()
                path = rt.API + "/sessions/" + start["session"]
            gate = DuplexGate()
            gate.begin(1, "east")
            ready.clear()
            release.clear()
            old = pool.submit(
                c.post, path + "/turns", json=rt.turn(start, 1, "只看华东，按渠道分组")
            )
            try:
                assert ready.wait(5)
                gate.stop(1)
                gate.begin(2, "south")
                kinds = ["text", "tool", "audio", "ack"]
                rng.shuffle(kinds)
                stale = [pool.submit(gate.accept, 1, "east", kind, i) for kind in kinds]
                updated = rt.turn(start, 2, "等等，换华南", replaces="op-1", collaboration={})
                assert c.post(path + "/turns", json=updated).status_code == 202
                assert rt.get_preview(c, path)["current"]["total"]["value"] == 1877020
            finally:
                release.set()
            assert old.result().status_code == 202
            assert not any(f.result() for f in stale)
            assert rt.get_preview(c, path)["current"]["total"]["value"] == 1877020
            events = c.get(rt.API + "/traces/" + start["session"]).json()["events"]
            assert [e["generation"] for e in events if e["kind"] == "preview"] == [2]
            assert events[-1]["kind"] == "stale"
            c.delete(path)
    assert len(ws.context(key)["history"]) == 1
