import { test } from 'node:test'
import assert from 'node:assert/strict'
import { replyReader } from '../src/host/reply.js'

test('Orca reconstructs text and ignores redelivery within a single request', () => {
  const read = replyReader('r1')
  const first = { type: 'delta', requestId: 'r1', sequence: 1, text: '🌏', from: 0 }
  assert.equal(read(first).text, '🌏')
  assert.equal(read(first), null)
  assert.equal(read({ ...first, sequence: 2, from: 2, text: '你好' }).text, '🌏你好')
  assert.equal(read({ ...first, sequence: 3, type: 'done' }).type, 'done')
})
test('gaps, stale bases and foreign request IDs fail closed', () => {
  const first = { type: 'delta', requestId: 'r1', sequence: 1, text: '测试', from: 0 }
  assert.throws(() => replyReader('r1')({ ...first, sequence: 2 }), /不连续/)
  assert.throws(() => replyReader('r1')({ ...first, from: 2 }), /位置/)
  assert.throws(() => replyReader('r2')(first), /不属于/)
})
