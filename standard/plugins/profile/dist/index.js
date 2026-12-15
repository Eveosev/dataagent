function run({ values }) {
  if (!Array.isArray(values) || values.length > 10000) throw new Error('每列最多 10000 行')
  const nonempty = values.filter((v) => v != null && String(v).trim() !== '')
  const text = nonempty.map((v) => String(v).trim())
  const numeric =
    text.length &&
    text.every(
      (v) =>
        /^[+-]?(?:0|[1-9]\d*)(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(v) &&
        Number.isFinite(Number(v)) &&
        Math.abs(Number(v)) <= Number.MAX_SAFE_INTEGER,
    )
  const date =
    text.length &&
    text.every((v) => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return false
      const d = new Date(v + 'T00:00:00Z')
      return !isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v
    })
  const kind = numeric ? 'number' : date ? 'date' : 'text'
  const distinct = new Map()
  for (const v of nonempty) {
    const key = numeric ? Number(v) : String(v)
    distinct.set(key, (distinct.get(key) || 0) + 1)
  }
  const keys = [...distinct.keys()]
  const sorted = kind === 'text' ? [] : numeric ? keys.sort((a, b) => a - b) : keys.sort()
  return {
    kind,
    rows: values.length,
    missing: values.length - nonempty.length,
    distinct: keys.length,
    min: sorted[0] ?? null,
    max: sorted.at(-1) ?? null,
    examples: [...distinct]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5)
      .map(([value, count]) => ({ value: String(value).slice(0, 100), count })),
  }
}

// The same dependency-free ES module works in Mint Host and in a JS application.
export { run }
export default {
  activate(ctx) {
    ctx.tool(
      {
        name: 'data_profile',
        kind: 'think',
        description: '探查单列的类型、缺失与分布，保留前导零。',
        input_schema: {
          type: 'object',
          properties: {
            values: {
              type: 'array',
              items: {
                oneOf: [{ type: 'number' }, { type: 'string' }, { type: 'boolean' }, { type: 'null' }],
              },
            },
          },
          required: ['values'],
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
