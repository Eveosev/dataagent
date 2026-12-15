// Only identifiers from the caller's declared schema and fixed SQL tokens enter SQL.
function run({ columns, plan }) {
  if (
    !Array.isArray(columns) ||
    columns.length > 256 ||
    columns.some(
      (c) =>
        !c.name?.trim() ||
        c.name.includes('\0') ||
        ['rowid', '_rowid_', 'oid'].includes(c.name.toLowerCase()) ||
        !['date', 'number', 'text'].includes(c.kind),
    ) ||
    new Set(columns.map((c) => c.name.toLowerCase())).size !== columns.length
  )
    throw new Error('字段不唯一、名称保留或字段类型无效')
  const schema = new Map(columns.map((c) => [c.name, c.kind]))
  if (schema.size !== columns.length || !schema.size) throw new Error('数据列不唯一或为空')
  function keys(obj, names) {
    if (
      !obj ||
      typeof obj !== 'object' ||
      Array.isArray(obj) ||
      Object.keys(obj).some((k) => !names.includes(k))
    )
      throw new Error('查询中有不支持的参数')
  }
  function col(name, kind) {
    if (
      typeof name !== 'string' ||
      !name ||
      name.includes('\0') ||
      !schema.has(name) ||
      (kind && schema.get(name) !== kind)
    )
      throw new Error('请检查字段是否存在、类型是否符合口径')
    return 'd."' + name.replace(/"/g, '""') + '"'
  }
  keys(plan, ['op', 'field', 'subtract', 'group', 'bucket', 'filters', 'date', 'start', 'end'])
  const { op, field, subtract, group, bucket, filters = [], date, start, end } = plan
  if (!['count', 'distinct', 'sum', 'avg', 'max', 'min'].includes(op)) throw new Error('不支持的汇总方式')
  if (op === 'count' && field) throw new Error('记录数不指定数值列')
  if (subtract && (!['avg', 'sum', 'min', 'max'].includes(op) || field === subtract))
    throw new Error('请给出不同的数值列')
  const expression =
    op === 'count'
      ? '1'
      : col(field, op === 'distinct' ? null : 'number') + (subtract ? ' - ' + col(subtract, 'number') : '')
  const agg =
    op === 'distinct'
      ? 'COUNT(DISTINCT ' + expression + ')'
      : op === 'count'
        ? 'COUNT(*)'
        : op.toUpperCase() + '(' + expression + ')'
  let label = group ? col(group) : "'全部'"
  if (bucket) {
    const c = col(group, 'date')
    if (bucket === 'month') label = 'substr(' + c + ',1,7)'
    else if (bucket === 'year') label = 'substr(' + c + ',1,4)'
    else if (bucket === 'quarter')
      label = 'substr(' + c + ",1,4) || '-Q' || ((CAST(substr(" + c + ',6,2) AS INTEGER) + 2) / 3)'
    else if (bucket !== 'day') throw new Error('未知时间粒度')
  }
  const where = [],
    params = []
  if (!Array.isArray(filters) || filters.length > 8) throw new Error('筛选条件过多')
  for (const item of filters) {
    keys(item, ['field', 'value'])
    if (!['string', 'number'].includes(typeof item.value)) throw new Error('无效筛选值')
    where.push(col(item.field) + ' = ?')
    params.push(item.value)
  }
  for (const [value, sign] of [
    [start, '>='],
    [end, '<'],
  ]) {
    if (!value) continue
    if (
      typeof value !== 'string' ||
      !/^\d{4}-\d{2}-\d{2}$/.test(value) ||
      !Number.isFinite(Date.parse(value)) ||
      new Date(value).toISOString().slice(0, 10) !== value
    )
      throw new Error('请选择有效日期')
    where.push(col(date, 'date') + ' ' + sign + ' ?')
    params.push(value)
  }
  if (start && end && start >= end) throw new Error('截止日期应晚于开始日期')
  const from = ' FROM "data" AS d' + (where.length ? ' WHERE ' + where.join(' AND ') : '')
  const summary = agg + ' AS "value", COUNT(*) AS "rows", COUNT(' + expression + ') AS "used"'
  return {
    sql:
      'SELECT ' +
      label +
      ' AS "label", ' +
      summary +
      from +
      (group ? ' GROUP BY 1 ORDER BY ' + (bucket || schema.get(group) === 'date' ? '1' : '2 DESC, 1') : ''),
    totalSql: 'SELECT ' + summary + from,
    detailSql: 'SELECT d.rowid, ' + expression + from + ' ORDER BY d.rowid',
    params,
  }
}

// The same dependency-free ES module works in Mint Host and in a JS application.
export { run }
export default {
  activate(ctx) {
    ctx.tool(
      {
        name: 'data_query',
        kind: 'think',
        description: '把已选字段、聚合和筛选编译成只读 SQLite 查询与绑定参数。',
        input_schema: {
          type: 'object',
          properties: {
            columns: {
              type: 'array',
              items: {
                type: 'object',
                properties: { name: { type: 'string' }, kind: { type: 'string' } },
                required: ['name', 'kind'],
                additionalProperties: false,
              },
            },
            plan: {
              type: 'object',
              properties: {
                field: { type: 'string' },
                subtract: { type: 'string' },
                op: { type: 'string' },
                group: { type: 'string' },
                bucket: { type: 'string' },
                date: { type: 'string' },
                start: { type: 'string' },
                end: { type: 'string' },
                filters: {
                  type: 'array',
                  items: {
                    type: 'object',
                    properties: { field: { type: 'string' }, value: {} },
                    required: ['field', 'value'],
                    additionalProperties: false,
                  },
                },
              },
              required: ['op'],
              additionalProperties: false,
            },
          },
          required: ['columns', 'plan'],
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
