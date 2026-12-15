function run({ chart, points }) {
  if (!['bar', 'line', 'table'].includes(chart) || points.length > 10000)
    throw new Error('不支持的图表或超过上限')
  if (points.some((p) => p.value !== null && !Number.isFinite(p.value))) throw new Error('图表值不是数值')
  const limit = chart === 'bar' ? 20 : chart === 'line' ? 120 : 200
  const shown = chart === 'line' ? points.slice(-limit) : points.slice(0, limit)
  const nums = shown.map((p) => p.value).filter((v) => v !== null)
  const min = Math.min(0, ...nums),
    max = Math.max(0, ...nums)
  return {
    chart,
    domain: [min, min === max ? 1 : max],
    total: points.length,
    omitted: points.length - shown.length,
    points: shown.map((p) => ({ label: p.label == null ? '（空值）' : String(p.label), value: p.value })),
  }
}

// The same dependency-free ES module works in Mint Host and in a JS application.
export { run }
export default {
  activate(ctx) {
    ctx.tool(
      {
        name: 'data_visualize',
        kind: 'think',
        description: '生成可渲染的柱图、折线图或表格规格，标明截取和空值。',
        input_schema: {
          type: 'object',
          properties: {
            chart: { type: 'string' },
            points: {
              type: 'array',
              items: {
                type: 'object',
                properties: {
                  label: { oneOf: [{ type: 'number' }, { type: 'string' }, { type: 'null' }] },
                  value: { oneOf: [{ type: 'number' }, { type: 'null' }] },
                },
                required: ['label', 'value'],
                additionalProperties: false,
              },
            },
          },
          required: ['chart', 'points'],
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
