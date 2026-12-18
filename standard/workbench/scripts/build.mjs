import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { build } from 'esbuild'
import { orcaHost } from './orca-host.mjs'
import './check-orca.mjs'

const read = (f) => fs.readFileSync(f, 'utf8')
fs.mkdirSync('dist', { recursive: true })
const result = await build({
  entryPoints: ['src/main.jsx'],
  bundle: true,
  format: 'esm',
  jsx: 'automatic',
  target: 'chrome132',
  minify: true,
  metafile: true,
  plugins: [orcaHost],
  outfile: 'dist/workbench.js',
  legalComments: 'eof',
  define: { 'process.env.NODE_ENV': '"production"', ORCA_LAYOUT_OWNER: '"window"' }
})
const rendered = Object.entries(result.metafile.outputs['dist/workbench.js'].inputs).filter(
  ([file, detail]) => file.startsWith('vendor/orca/') && detail.bytesInOutput > 0
)
fs.writeFileSync(
  'dist/inputs.json',
  JSON.stringify({ orca: Object.fromEntries(rendered), ...result.metafile }, null, 2)
)
console.log(rendered.length, 'original Orca modules contribute to JS')

// Orca foundation, strip docking, split handles. Keep terminal and webview CSS out of this host.
const lines = read('vendor/orca/src/renderer/src/assets/main.css').split('\n')
const theme = [
  [27, 674],
  [1667, 1746],
  [2232, 2546]
]
  .map(([start, end]) => lines.slice(start - 1, end).join('\n'))
  .join('\n')
const componentCss = fs.existsSync('dist/workbench.css') ? read('dist/workbench.css') : ''
fs.writeFileSync(
  'dist/input.css',
  [
    '@import "tailwindcss" source(none);',
    '@source "../vendor/orca/src/renderer/src";',
    '@source "../src";',
    theme,
    componentCss,
    ...fs
      .readdirSync('src/styles')
      .sort()
      .map((name) => read(path.join('src/styles', name)))
  ].join('\n')
)
execFileSync(
  process.execPath,
  [
    'node_modules/@tailwindcss/cli/dist/index.mjs',
    '-i',
    'dist/input.css',
    '-o',
    'dist/workbench.css',
    '--minify'
  ],
  { stdio: 'inherit' }
)
for (const name of ['index.html', 'icon.svg']) fs.copyFileSync('src/' + name, 'dist/' + name)
fs.copyFileSync('../web/voice-capture.js', 'dist/voice-capture.js')
const licenses = new Map([['Orca · stablyai/orca', read('vendor/orca/LICENSE')]])
for (const f of Object.keys(result.metafile.inputs)) {
  if (!f.includes('node_modules/')) continue
  let dir = path.dirname(f)
  while (dir !== '.' && !fs.existsSync(dir + '/package.json')) dir = path.dirname(dir)
  for (const name of [
    'LICENSE',
    'LICENSE.md',
    'LICENSE.txt',
    'LICENSE-MIT',
    'LICENSE-MIT.txt',
    'license'
  ]) {
    if (fs.existsSync(dir + '/' + name)) {
      licenses.set(dir.replace(/^node_modules\//, ''), read(dir + '/' + name))
      break
    }
  }
}
fs.writeFileSync('dist/notices.txt', Array.from(licenses, ([k, v]) => k + '\n' + v).join('\n\n'))
