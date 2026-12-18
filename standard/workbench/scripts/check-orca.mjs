// Compare the vendored sources with the reviewed revision. No access to an Orca checkout is required at runtime.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'

const lock = JSON.parse(readFileSync('vendor/orca.lock.json'))
const from = process.argv[2]
const local = (name) => resolve('vendor/orca', name)
const hash = (data) => createHash('sha256').update(data).digest('hex')
if (from) {
  const sha = execFileSync('git', ['-C', from, 'rev-parse', 'HEAD'], {
    encoding: 'utf8',
    env: { ...process.env, GIT_OPTIONAL_LOCKS: '0' }
  }).trim()
  if (sha !== lock.commit) throw new Error('Verify against Orca at ' + lock.commit)
}
for (const [file, expected] of Object.entries(lock.files)) {
  if (from) {
    const bytes = readFileSync(resolve(from, file))
    if (hash(bytes) !== expected) throw new Error('Upstream mismatch: ' + file)
    if (process.argv.includes('--restore')) {
      mkdirSync(dirname(local(file)), { recursive: true })
      writeFileSync(local(file), bytes)
    }
  }
  if (hash(readFileSync(local(file))) !== expected) throw new Error('Orca source mismatch: ' + file)
}
console.log(Object.keys(lock.files).length - 1, 'Orca files verified', lock.commit)
