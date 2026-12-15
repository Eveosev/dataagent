// Plain ESM use: no Studio, project database, Python, FDE or API key.
import assert from 'node:assert/strict'
import { run as profile } from '../plugins/profile/dist/index.js'
import { run as compile } from '../plugins/query/dist/index.js'
import { run as validate } from '../plugins/validate/dist/index.js'
import { run as visualize } from '../plugins/visualize/dist/index.js'

const source = [
  { team: 'A', score: 8 },
  { team: 'B', score: 4 },
  { team: 'A', score: 7 },
]
const columns = Object.keys(source[0]).map((name) => ({
  name,
  kind: profile({ values: source.map((row) => row[name]) }).kind,
}))
const query = compile({
  columns,
  plan: { op: 'sum', field: 'score', filters: [{ field: 'team', value: 'A' }] },
})
assert.deepEqual(query.params, ['A'])
assert.ok(query.sql.includes('d."team" = ?'))
const values = source.filter((r) => r.team === query.params[0]).map((r) => r.score)
const check = validate({ op: 'sum', values, actual: 15 })
assert.equal(check.ok, true)
console.log(JSON.stringify(visualize({ chart: 'bar', points: [{ label: 'A', value: check.expected }] })))
