/** Turns long-format rows (one per x × series pair) into one chart row per x value. */

export const MAX_SERIES = 8

export interface PivotedSeries {
  /** One row per x value: `{ [xKey]: label, s0: number, s1: number, … }`. */
  data: Array<Record<string, string | number>>
  /** Series labels; series `i` is stored under the data key `s${i}`. */
  series: Array<string>
}

export function seriesDataKey(index: number): string {
  return `s${index}`
}

/**
 * Picks the column that splits the chart into series: the agent's `series_key` when it names a
 * label column, otherwise the other label column when x values repeat (two label columns, one
 * measure). Returns null when the data has a single series.
 */
export function detectSeriesKey(
  rows: ReadonlyArray<Record<string, unknown>>,
  xKey: string,
  labelColumns: ReadonlyArray<string>,
  requested: string | null | undefined,
): string | null {
  if (requested && requested !== xKey && labelColumns.includes(requested)) return requested
  const others = labelColumns.filter((col) => col !== xKey)
  if (others.length !== 1) return null
  const xValues = rows.map((row) => JSON.stringify(row[xKey] ?? null))
  return new Set(xValues).size < xValues.length ? others[0] : null
}

/**
 * Pivots rows on `seriesKey`, keeping x and series values in first-seen order (the SQL's ORDER
 * BY). Missing pairs become 0 so stacks stay aligned. Returns null above `MAX_SERIES` series,
 * where a chart stops being readable.
 */
export function pivotSeries(
  rows: ReadonlyArray<Record<string, unknown>>,
  xKey: string,
  seriesKey: string,
  yKey: string,
  toNumber: (value: unknown) => number | null,
  label: (column: string, value: unknown) => string,
): PivotedSeries | null {
  const series: Array<string> = []
  const seriesIndex = new Map<string, number>()
  const byX = new Map<string, Record<string, string | number>>()

  for (const row of rows) {
    const seriesLabel = label(seriesKey, row[seriesKey])
    let index = seriesIndex.get(seriesLabel)
    if (index === undefined) {
      index = series.length
      if (index >= MAX_SERIES) return null
      series.push(seriesLabel)
      seriesIndex.set(seriesLabel, index)
    }
    const xLabel = label(xKey, row[xKey])
    let point = byX.get(xLabel)
    if (!point) {
      point = { [xKey]: xLabel }
      byX.set(xLabel, point)
    }
    const key = seriesDataKey(index)
    point[key] = (typeof point[key] === 'number' ? point[key] : 0) + (toNumber(row[yKey]) ?? 0)
  }

  const data = [...byX.values()].map((point) => {
    const filled = { ...point }
    series.forEach((_, index) => {
      const key = seriesDataKey(index)
      if (typeof filled[key] !== 'number') filled[key] = 0
    })
    return filled
  })
  return { data, series }
}
