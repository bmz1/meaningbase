/** Display helpers for query results: readable column labels and rounded numbers. */

const ACRONYMS = new Set(['id', 'mrr', 'arr', 'sql', 'kpi', 'url', 'utc', 'avg', 'ltv', 'roi'])
const RATE_PATTERN = /(^|_)(rate|ratio|pct|percent|percentage|share)($|_)/i
const PERCENT_PATTERN = /(^|_)(pct|percent|percentage)($|_)/i
const RAW_NUMBER_PATTERN = /(^|_)(id|year|yr|code|zip|postcode|phone)$/i
const ISO_DATE =
  /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/

/** `survival_rate` → `Survival rate`, `avg_fare_usd` → `AVG fare USD`. */
export function humanizeColumn(column: string): string {
  const words = column
    .replace(/([a-z])([A-Z])/g, '$1_$2')
    .split(/[_\s]+/)
    .filter(Boolean)
    .map((word) => (ACRONYMS.has(word.toLowerCase()) ? word.toUpperCase() : word.toLowerCase()))
  if (words.length === 0) return column
  const [first, ...rest] = words
  return [first.charAt(0).toUpperCase() + first.slice(1), ...rest].join(' ')
}

/** Numeric value of a cell, accepting numeric strings (databases return DECIMAL as text). */
export function toNumber(value: unknown): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (
    typeof value === 'string' &&
    value.trim() !== '' &&
    /^-?\d+(\.\d+)?(e[+-]?\d+)?$/i.test(value.trim())
  ) {
    return Number(value)
  }
  return null
}

export function isRateColumn(column: string): boolean {
  return RATE_PATTERN.test(column)
}

export function formatNumber(column: string, value: number): string {
  if (RAW_NUMBER_PATTERN.test(column)) return String(value)
  if (PERCENT_PATTERN.test(column) && Math.abs(value) <= 100) {
    return `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value)}%`
  }
  if (isRateColumn(column) && Math.abs(value) <= 1) {
    return new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 }).format(
      value,
    )
  }
  const abs = Math.abs(value)
  const maximumFractionDigits = Number.isInteger(value) ? 0 : abs >= 100 ? 1 : 2
  return new Intl.NumberFormat(undefined, { maximumFractionDigits }).format(value)
}

/** Format any result cell for display. */
export function formatValue(column: string, value: unknown): string {
  if (value == null || value === '') return '—'
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  const number = toNumber(value)
  if (number !== null) return formatNumber(column, number)
  if (typeof value === 'string') {
    if (ISO_DATE.test(value)) {
      const date = new Date(value)
      if (!Number.isNaN(date.getTime())) {
        return value.length <= 10
          ? date.toLocaleDateString(undefined, { timeZone: 'UTC' })
          : date.toLocaleString()
      }
    }
    return value
  }
  return JSON.stringify(value)
}
