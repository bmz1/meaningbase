import { describe, expect, it } from 'vite-plus/test'
import { MAX_SERIES, detectSeriesKey, pivotSeries } from './chart-series'

const toNumber = (value: unknown) => (typeof value === 'number' ? value : null)
const label = (_column: string, value: unknown) => (typeof value === 'string' ? value : 'Unknown')

const rows = [
  { sex: 'female', age_group: '0-17', survivors: 38 },
  { sex: 'male', age_group: '0-17', survivors: 23 },
  { sex: 'female', age_group: '18-29', survivors: 67 },
  { sex: 'male', age_group: '18-29', survivors: 28 },
  { sex: 'female', age_group: '60+', survivors: 4 },
]

describe('detectSeriesKey', () => {
  it('uses the requested label column', () => {
    expect(detectSeriesKey(rows, 'age_group', ['sex', 'age_group'], 'sex')).toBe('sex')
  })

  it('ignores a requested key that is the x axis or not a label column', () => {
    expect(detectSeriesKey(rows, 'age_group', ['sex', 'age_group'], 'survivors')).toBe('sex')
    expect(detectSeriesKey(rows, 'age_group', ['age_group'], 'age_group')).toBeNull()
  })

  it('infers the other label column when x values repeat', () => {
    expect(detectSeriesKey(rows, 'age_group', ['sex', 'age_group'], null)).toBe('sex')
  })

  it('returns null when x values are unique or there are several candidates', () => {
    const unique = [
      { age_group: 'a', sex: 'f', n: 1 },
      { age_group: 'b', sex: 'm', n: 2 },
    ]
    expect(detectSeriesKey(unique, 'age_group', ['sex', 'age_group'], null)).toBeNull()
    expect(detectSeriesKey(rows, 'age_group', ['sex', 'age_group', 'class'], null)).toBeNull()
  })
})

describe('pivotSeries', () => {
  it('keeps first-seen order and fills missing pairs with 0', () => {
    const pivot = pivotSeries(rows, 'age_group', 'sex', 'survivors', toNumber, label)
    expect(pivot?.series).toEqual(['female', 'male'])
    expect(pivot?.data).toEqual([
      { age_group: '0-17', s0: 38, s1: 23 },
      { age_group: '18-29', s0: 67, s1: 28 },
      { age_group: '60+', s0: 4, s1: 0 },
    ])
  })

  it('sums duplicate pairs and treats non-numbers as 0', () => {
    const dupes = [
      { x: 'a', s: 'f', y: 2 },
      { x: 'a', s: 'f', y: 3 },
      { x: 'a', s: 'm', y: 'n/a' },
    ]
    expect(pivotSeries(dupes, 'x', 's', 'y', toNumber, label)?.data).toEqual([
      { x: 'a', s0: 5, s1: 0 },
    ])
  })

  it('gives up above the series cap', () => {
    const many = Array.from({ length: MAX_SERIES + 1 }, (_, i) => ({ x: 'a', s: `s${i}`, y: 1 }))
    expect(pivotSeries(many, 'x', 's', 'y', toNumber, label)).toBeNull()
  })
})
