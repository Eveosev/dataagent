function run({ op, values, actual }) {
  if (!['count', 'distinct', 'sum', 'avg', 'min', 'max'].includes(op)) throw new Error('未知口径')
  if (!Array.isArray(values) || values.length > 10000) throw new Error('单次复核上限为 10000 行')
  const items = values.filter((v) => v !== null)
  if (!['count', 'distinct'].includes(op) && !items.every(Number.isFinite)) throw new Error('需要数字')
  let expected = null
  if (op === 'count') expected = values.length
  else if (op === 'distinct') expected = new Set(items).size
  else if (items.length) {
    if (op === 'min') expected = Math.min(...items)
    else if (op === 'max') expected = Math.max(...items)
    else {
      let total = 0,
        correction = 0
      for (const item of items) {
        const next = total + item
        correction += Math.abs(total) >= Math.abs(item) ? total - next + item : item - next + total
        total = next
      }
      expected = (total + correction) / (op === 'avg' ? items.length : 1)
    }
  }
  const ok =
    actual === expected ||
    (Number.isFinite(expected) &&
      Number.isFinite(actual) &&
      Math.abs(expected - actual) <= Math.max(1e-9, Math.abs(expected) * 1e-12))
  return {
    ok,
    expected,
    rows: values.length,
    used: op === 'count' ? values.length : items.length,
    missing: op === 'count' ? 0 : values.length - items.length,
    empty: expected == null || !values.length,
  }
}

// The same dependency-free ES module works in Mint Host and in a JS application.
export { run }
export default {
  activate(ctx) {
    ctx.tool(
      {
        name: 'data_validate',
        kind: 'think',
        description: '独立复算指标并区分空值、无数据和数值不一致。',
        input_schema: {
          type: 'object',
          properties: {
            op: { type: 'string' },
            values: {
              type: 'array',
              items: { oneOf: [{ type: 'number' }, { type: 'string' }, { type: 'null' }] },
            },
            actual: { oneOf: [{ type: 'number' }, { type: 'null' }] },
          },
          required: ['op', 'values', 'actual'],
          additionalProperties: false,
        },
        capabilities: [],
        timeout_hint_ms: 4000,
      },
      (args, call) => {
        call.signal.throwIfAborted()
        try {
          return run(args)
        } catch (error) {
          throw new mint.MintError('invalid_args', error.message)
        }
      },
    )
  },
}
