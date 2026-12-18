// Show an intelligible magnitude even when the number is much smaller than 0.01.
const integers = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 })
const decimals = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const fractions = new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 5 })
export function nfmt(value) {
  if (value == null) return '—'
  const n = Number(value),
    abs = Math.abs(n)
  if (!Number.isFinite(n)) return '—'
  if (abs === 0) return '0'
  if (abs < 0.0001 || abs >= 1e15) return n.toExponential(4).replace(/\.?0+e/, 'e')
  if (Number.isInteger(n)) return integers.format(n)
  return abs < 1 ? fractions.format(n) : decimals.format(n)
}
