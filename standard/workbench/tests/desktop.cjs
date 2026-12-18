// macOS integration test. Uses the existing Playwright installation and an empty profile.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { _electron } = require(
  execFileSync(
    path.resolve('../.venv/bin/python'),
    [
      '-B',
      '-c',
      'from pathlib import Path;import playwright;print(Path(playwright.__file__).parent/"driver/package")'
    ],
    { encoding: 'utf8' }
  ).trim()
)

const target = process.argv[2]
const executablePath = target
  ? path.resolve(target, 'Contents/MacOS/DataAgent')
  : require('electron')
const scratch = fs.mkdtempSync(
  path.join(process.env.DATAAGENT_SMOKE_ROOT || os.tmpdir(), 'dataagent-desktop-')
)
const errors = []
const env = Object.fromEntries(
  Object.entries(process.env).filter(([key]) => !key.startsWith('DATAAGENT_'))
)
env.ORCA_BACKGROUND_LAUNCH = '1'
env.DATAAGENT_WORKBENCH_HOME = path.join(scratch, '独立项目')
env.HOME = scratch
const button = (p, name) => p.getByRole('button', { name, exact: true }).first()
const capture = async (app, file) => {
  const frame = await app.evaluate(async ({ BrowserWindow }) => {
    const win = BrowserWindow.getAllWindows()[0]
    return (await win.webContents.capturePage(undefined, { stayHidden: true, stayAwake: true }))
      .toPNG()
      .toString('base64')
  })
  assert.ok(frame.length > 10000)
  fs.writeFileSync(path.join(scratch, file + '.png'), Buffer.from(frame, 'base64'))
}
async function exercise(reopen) {
  const app = await _electron.launch({
    executablePath,
    cwd: target ? scratch : path.resolve('.'),
    args: target ? [] : ['.'],
    env,
    timeout: 18000
  })
  try {
    const p = await app.firstWindow({ timeout: 12000 })
    p.setDefaultTimeout(7500)
    p.on('pageerror', (error) => errors.push(error.message))
    p.on('request', (req) => {
      if (/^https?:/.test(req.url()) && new URL(req.url()).hostname !== '127.0.0.1')
        errors.push('unexpected external request')
    })
    await p.locator('[data-desktop="darwin"] .project-view').waitFor()
    assert.equal(
      await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible()),
      false
    )
    assert.equal(await p.evaluate(() => typeof window.require), 'undefined')
    if (!reopen) {
      await capture(app, 'empty')
      await button(p, '打开示例项目').click()
      await p.getByText('城市图书馆', { exact: true }).last().click()
      await p.locator('.response.analysis').first().waitFor()
      await p.getByRole('tab', { name: '数据关系画布', exact: true }).click()
      await p.locator('.asset-node').first().waitFor()
      assert.equal(await p.locator('.asset-node').count(), 5)
      await p.waitForTimeout(350)
      await capture(app, 'graph')
      assert.equal(
        await p
          .locator('[data-sidebar-content-viewport]')
          .evaluate((el) => el.scrollWidth > el.clientWidth),
        false
      )
      await p.locator('.project.chosen .project-row').hover()
      await button(p, '在城市图书馆新建对话').click()
      const editor = p.locator('[data-native-chat-prompt-editor]').last()
      await editor.fill('@借阅记录 按类别读者编号去重计数')
      await editor.press('Enter')
      await p.locator('.response.analysis').filter({ hasText: '119' }).first().waitFor()
      await p.locator('.bars button').first().click()
      await p.locator('.evidence-list').waitFor()
      await p.waitForTimeout(420)
      await capture(app, 'analysis')
      await editor.fill('保留这条未发出的草稿')
      await p.waitForTimeout(280)
    } else {
      await p.locator('.response.analysis').filter({ hasText: '119' }).first().waitFor()
      await p.getByText('保留这条未发出的草稿', { exact: true }).last().waitFor()
      await capture(app, 'reopen')
    }
  } finally {
    await app.close()
  }
}
;(async () => {
  console.log('Desktop fixture:', scratch)
  await exercise(false)
  await exercise(true)
  assert.deepEqual(errors, [])
  console.log(
    'PASS two isolated desktop launches, source graph, distinct counts, evidence and draft restore'
  )
})().catch((e) => {
  console.error(e.message.replace(/\/enter\?key=\S+/g, '/'))
  process.exitCode = 1
})
