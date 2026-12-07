import {
  BarChart3,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Database,
  Download,
  Loader2,
  ShieldAlert,
  Sparkles,
  Table2,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { MAX_SERIES, detectSeriesKey, pivotSeries, seriesDataKey } from '~/lib/chart-series'
import { formatNumber, formatValue, humanizeColumn, toNumber } from '~/lib/format'
import { cn } from '~/lib/utils'

export interface InspectOntologyOutput {
  execution_mode: 'internal' | 'b2b2b'
  end_tenant_id?: string | null
  decision_model: string
  answerability: string
  target_dialect: 'postgres' | 'clickhouse'
  is_safe_read_intent: boolean
  relevant_candidate_ids: Array<string>
  candidate_scores: Record<string, number>
  concepts?: Array<Record<string, unknown>>
  business_rules?: Array<Record<string, unknown>>
}

export interface AnswerTrust {
  level: 'verified' | 'certified' | 'draft'
  reason: string
  matched_example?: string | null
}

export interface ExecuteGovernedSqlOutput {
  status: 'answered' | 'sql_preview_only' | 'blocked'
  trust?: AnswerTrust
  title: string
  dialect: 'postgres' | 'clickhouse'
  visualization?: 'auto' | 'bar' | 'stacked_bar' | 'line' | 'pie' | 'kpi' | 'table'
  x_key?: string | null
  y_key?: string | null
  series_key?: string | null
  note?: string | null
  error?: string | null
  generated_sql?: string | null
  guarded_sql?: string | null
  columns: Array<string>
  rows: Array<Record<string, unknown>>
  provenance?: {
    execution_mode: 'internal' | 'b2b2b'
    end_tenant_id?: string | null
    concepts_considered?: Array<string>
    rules_applied?: Array<string>
    scoped_tables?: Array<string>
    bound_params?: Record<string, unknown>
    scoped_sql_hash?: string | null
    execution_ms?: number
  }
}

export interface GoldenExampleItem {
  question: string
  dialect: string
  audience: string
  sql: string
}

/** Tool 1 Generative UI: Ontology Subgraph & Decision API Gate */
export function InspectOntologyCard({
  state,
  output,
  errorText,
}: {
  state: string
  output?: InspectOntologyOutput
  errorText?: string
}) {
  const [expanded, setExpanded] = useState(false)

  if (state === 'input-streaming' || state === 'input-available') {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/30 px-3.5 py-2.5 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
        <span>Checking which business definitions apply…</span>
      </div>
    )
  }

  if (state === 'output-error' || !output) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-900">
        Could not check the business model: {errorText || 'No output returned'}
      </div>
    )
  }

  const topScores = Object.entries(output.candidate_scores || {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4)

  const answerable = output.answerability === 'answerable'

  return (
    <div className="rounded-xl border border-border bg-muted/20 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((e) => !e)}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left hover:bg-muted/40"
      >
        <div className="flex flex-wrap items-center gap-2">
          <CheckCircle2
            className={cn(
              'h-3.5 w-3.5 shrink-0',
              answerable ? 'text-emerald-600' : 'text-amber-600',
            )}
          />
          <span className="font-medium">
            {answerable
              ? 'The model covers this question'
              : 'The model may not fully cover this question'}
          </span>
        </div>
        {expanded ? (
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
        )}
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-border/70 px-3.5 py-2.5">
          {topScores.length > 0 && (
            <div className="space-y-1">
              <p className="text-[11px] font-medium text-muted-foreground">
                Most relevant definitions
              </p>
              <div className="flex flex-wrap gap-1.5">
                {topScores.map(([id, score]) => (
                  <span
                    key={id}
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-background px-2 py-0.5 font-mono text-[10px]"
                  >
                    <span>{id}</span>
                    <span className="font-semibold text-emerald-700">
                      {(score * 100).toFixed(0)}%
                    </span>
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
            <span>
              Mode:{' '}
              <strong className="text-foreground">
                {output.execution_mode === 'b2b2b'
                  ? `Customer view (${output.end_tenant_id ?? 'scoped'})`
                  : 'Full workspace access'}
              </strong>
            </span>
            <span>·</span>
            <span>{output.concepts?.length ?? 0} concepts in scope</span>
            <span>·</span>
            <span>{output.business_rules?.length ?? 0} business rules</span>
          </div>
        </div>
      )}
    </div>
  )
}

const TRUST_BADGES: Record<
  AnswerTrust['level'],
  { label: string; variant: 'success' | 'info' | 'warning' }
> = {
  verified: { label: 'Verified answer', variant: 'success' },
  certified: { label: 'Reviewed definitions', variant: 'info' },
  draft: { label: 'Unreviewed — double-check', variant: 'warning' },
}

export function TrustBadge({ trust }: { trust: AnswerTrust }) {
  const badge = TRUST_BADGES[trust.level]
  const detail = trust.matched_example
    ? `${trust.reason} (“${trust.matched_example}”)`
    : trust.reason
  return (
    <Badge variant={badge.variant} className="text-[10px]" title={detail}>
      {badge.label}
      <span className="sr-only">: {detail}</span>
    </Badge>
  )
}

function escapeCsvCell(value: unknown): string {
  if (value === null || value === undefined) return ''
  const str =
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean' ||
    typeof value === 'bigint'
      ? String(value)
      : JSON.stringify(value)
  if (/[",\r\n]/.test(str)) {
    return `"${str.replaceAll('"', '""')}"`
  }
  return str
}

function downloadRowsAsCsv(
  title: string,
  columns: ReadonlyArray<string>,
  rows: ReadonlyArray<Record<string, unknown>>,
) {
  const header = columns.map(escapeCsvCell).join(',')
  const body = rows.map((row) => columns.map((col) => escapeCsvCell(row[col])).join(','))
  const csv = [header, ...body].join('\r\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const slug =
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || 'query-results'
  const link = document.createElement('a')
  link.href = url
  link.download = `${slug}.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

/** Result of a governed query: chart or KPI, table, SQL and details. */
export function GovernedSqlResultCard({
  state,
  input,
  output,
  errorText,
  hideSql = false,
  hideDetails = hideSql,
  compact = false,
}: {
  state: string
  input?: Record<string, unknown>
  output?: ExecuteGovernedSqlOutput
  errorText?: string
  hideSql?: boolean
  hideDetails?: boolean
  compact?: boolean
}) {
  const [copied, setCopied] = useState(false)

  // Determine best default view and chart keys
  const chartInfo = useMemo(() => {
    if (!output || output.rows.length === 0 || output.columns.length === 0) {
      return {
        canChart: false,
        isKpi: false,
        xKey: '',
        yKeys: [] as Array<string>,
        seriesKey: null as string | null,
      }
    }

    const numericCols = output.columns.filter((col) => toNumber(output.rows[0]?.[col]) !== null)
    const labelCols = output.columns.filter((col) => !numericCols.includes(col))

    const isKpi =
      output.visualization === 'kpi' ||
      (output.rows.length === 1 && numericCols.length >= 1 && output.columns.length <= 3)

    const xKey =
      (output.x_key && output.columns.includes(output.x_key) ? output.x_key : labelCols[0]) ??
      output.columns[0]

    const seriesKey = detectSeriesKey(output.rows, xKey, labelCols, output.series_key)
    const requestedY = output.y_key && output.columns.includes(output.y_key) ? output.y_key : null
    const preferredY = requestedY ? [requestedY] : numericCols.slice(0, seriesKey ? 1 : 2)

    const canChart =
      output.rows.length >= 2 &&
      preferredY.length > 0 &&
      output.visualization !== 'table' &&
      output.visualization !== 'kpi'

    return { canChart, isKpi, xKey, yKeys: preferredY, seriesKey }
  }, [output])

  const numericColumns = useMemo(
    () =>
      new Set(
        (output?.columns ?? []).filter((col) =>
          (output?.rows ?? []).some((row) => toNumber(row[col]) !== null),
        ),
      ),
    [output],
  )

  const defaultTab = useMemo<'visual' | 'table' | 'sql' | 'provenance'>(() => {
    if (!output) return 'table'
    if ((output.status === 'sql_preview_only' || output.rows.length === 0) && !hideSql) return 'sql'
    if (chartInfo.canChart || chartInfo.isKpi) return 'visual'
    return 'table'
  }, [output, chartInfo.canChart, chartInfo.isKpi, hideSql])

  // Null until the user picks a tab: the default depends on output, which arrives after mount.
  const [chosenTab, setActiveTab] = useState<'visual' | 'table' | 'sql' | 'provenance' | null>(null)
  const activeTab = chosenTab ?? defaultTab

  if (state === 'input-streaming' || state === 'input-available') {
    const pendingTitle = typeof input?.title === 'string' ? input.title : 'Running governed query'
    return (
      <div className="space-y-2 rounded-xl border border-border bg-card p-4 shadow-xs">
        <div className="flex items-center gap-2 text-xs font-medium">
          <Loader2 className="h-4 w-4 animate-spin text-primary" />
          <span>{pendingTitle}…</span>
        </div>
        <p className="text-[11px] text-muted-foreground">
          Applying access rules and running a read-only query.
        </p>
      </div>
    )
  }

  if (state === 'output-error' || !output) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-900">
        The query could not run: {errorText || 'unknown error'}
      </div>
    )
  }

  if (output.status === 'blocked') {
    return (
      <div className="space-y-2.5 rounded-xl border border-red-200 bg-red-50/70 p-4 text-xs text-red-950 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200">
        <div className="flex items-center gap-2 font-semibold text-red-900 dark:text-red-300">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>This query isn't allowed</span>
        </div>
        <p className="text-red-900/90 dark:text-red-200/90">{output.error}</p>
        {!hideSql && output.generated_sql && (
          <pre className="overflow-x-auto rounded-md border border-red-200 bg-white/80 p-2.5 font-mono text-[11px] text-red-950 dark:border-red-900/60 dark:bg-black/30 dark:text-red-100">
            {output.generated_sql}
          </pre>
        )}
      </div>
    )
  }

  const pivot =
    chartInfo.seriesKey && chartInfo.yKeys[0]
      ? pivotSeries(
          output.rows,
          chartInfo.xKey,
          chartInfo.seriesKey,
          chartInfo.yKeys[0],
          toNumber,
          formatValue,
        )
      : null
  const stacked =
    output.visualization === 'stacked_bar' || (output.visualization === 'auto' && pivot !== null)
  // Plotted series: one per pivoted value, or one per measure column.
  const plotted = pivot
    ? pivot.series.map((label, index) => ({ dataKey: seriesDataKey(index), label }))
    : chartInfo.yKeys.map((yk) => ({ dataKey: yk, label: humanizeColumn(yk) }))
  const measureKey = chartInfo.yKeys[0] ?? ''
  // A pie shows shares of one measure; with a second dimension or too many slices, use bars.
  const showPie =
    output.visualization === 'pie' && pivot === null && output.rows.length <= MAX_SERIES
  const chartColor = (index: number) => `var(--chart-${(index % MAX_SERIES) + 1})`
  const tooltipFormatter = (value: unknown, name: unknown) => [
    formatValue(pivot ? measureKey : String(name), value),
    pivot ? String(name) : humanizeColumn(String(name)),
  ]

  const rowChartData = output.rows.map((row) => {
    const next: Record<string, string | number> = {}
    for (const col of output.columns) {
      const val = row[col]
      if (chartInfo.yKeys.includes(col)) {
        next[col] = toNumber(val) ?? 0
      } else {
        next[col] = formatValue(col, val)
      }
    }
    return next
  })
  const normalizedChartData = pivot ? pivot.data : rowChartData

  async function copySql() {
    const sqlText = output?.guarded_sql || output?.generated_sql || ''
    if (!sqlText) return
    await navigator.clipboard.writeText(sqlText)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  const effectiveTab =
    (activeTab === 'visual' && !chartInfo.canChart && !chartInfo.isKpi) ||
    (activeTab === 'sql' && hideSql) ||
    (activeTab === 'provenance' && hideDetails)
      ? 'table'
      : activeTab

  const tooltipStyle = {
    borderRadius: '8px',
    border: '1px solid var(--border)',
    backgroundColor: 'var(--popover)',
    color: 'var(--popover-foreground)',
    fontSize: '12px',
  }

  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card shadow-xs">
      {/* Card Header */}
      <div
        className={cn(
          'flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/30',
          compact ? 'px-3 py-2' : 'px-4 py-2.5',
        )}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="truncate text-xs font-semibold">{output.title || 'Query result'}</span>
          {output.trust && <TrustBadge trust={output.trust} />}
          <span className="text-[10px] text-muted-foreground">
            {output.rows.length.toLocaleString()} row{output.rows.length === 1 ? '' : 's'}
          </span>
        </div>

        {/* Interactive View Switcher + CSV Export */}
        <div className="flex items-center gap-1.5">
          <div className="flex items-center gap-1 rounded-lg border border-border bg-background p-0.5 text-[11px]">
            {(chartInfo.canChart || chartInfo.isKpi) && (
              <button
                type="button"
                onClick={() => setActiveTab('visual')}
                className={cn(
                  'inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition-colors',
                  effectiveTab === 'visual'
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <BarChart3 className="h-3 w-3" />
                {chartInfo.isKpi ? 'KPI' : 'Chart'}
              </button>
            )}
            <button
              type="button"
              onClick={() => setActiveTab('table')}
              className={cn(
                'inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition-colors',
                effectiveTab === 'table'
                  ? 'bg-primary text-primary-foreground'
                  : 'text-muted-foreground hover:text-foreground',
              )}
            >
              <Table2 className="h-3 w-3" />
              Table
            </button>
            {!hideSql && (
              <button
                type="button"
                onClick={() => setActiveTab('sql')}
                className={cn(
                  'inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition-colors',
                  effectiveTab === 'sql'
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Code2 className="h-3 w-3" />
                SQL
              </button>
            )}
            {!hideDetails && (
              <button
                type="button"
                onClick={() => setActiveTab('provenance')}
                className={cn(
                  'inline-flex items-center gap-1 rounded-md px-2 py-1 font-medium transition-colors',
                  effectiveTab === 'provenance'
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Sparkles className="h-3 w-3" />
                Details
              </button>
            )}
          </div>
          {output.rows.length > 0 && (
            <button
              type="button"
              title="Export CSV"
              aria-label="Export CSV"
              onClick={() =>
                downloadRowsAsCsv(output.title || 'query-results', output.columns, output.rows)
              }
              className="inline-flex h-7 items-center gap-1 rounded-lg border border-border bg-background px-2 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <Download className="h-3 w-3" />
              {!compact && <span>CSV</span>}
            </button>
          )}
        </div>
      </div>

      {/* Optional Note */}
      {output.note && (
        <div className="border-b border-amber-200 bg-amber-50 px-4 py-2 text-[11px] text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
          {output.note}
        </div>
      )}

      {/* Body */}
      <div className={compact ? 'p-3' : 'p-4'}>
        {effectiveTab === 'visual' && chartInfo.isKpi && output.rows[0] && (
          <div className={cn('grid gap-3', compact ? 'grid-cols-2' : 'grid-cols-1 sm:grid-cols-3')}>
            {output.columns.map((col) => (
              <div
                key={col}
                className={cn(
                  'rounded-lg border border-border bg-muted/20',
                  compact ? 'p-3' : 'p-4',
                )}
              >
                <p className="truncate text-xs text-muted-foreground">{humanizeColumn(col)}</p>
                <p
                  className={cn(
                    'mt-1 font-bold tracking-tight tabular-nums',
                    compact ? 'text-xl' : 'text-2xl',
                  )}
                >
                  {formatValue(col, output.rows[0][col])}
                </p>
              </div>
            ))}
          </div>
        )}

        {effectiveTab === 'visual' && !chartInfo.isKpi && chartInfo.canChart && (
          <div className={cn('w-full', compact ? 'h-52' : 'h-64')}>
            <ResponsiveContainer width="100%" height="100%">
              {showPie ? (
                <PieChart>
                  <Tooltip
                    formatter={(value) => formatValue(measureKey, value)}
                    contentStyle={tooltipStyle}
                  />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 11 }} />
                  <Pie
                    data={normalizedChartData}
                    dataKey={measureKey}
                    nameKey={chartInfo.xKey}
                    innerRadius="55%"
                    outerRadius="85%"
                    paddingAngle={1.5}
                    stroke="var(--card)"
                  >
                    {normalizedChartData.map((_, index) => (
                      <Cell key={index} fill={chartColor(index)} />
                    ))}
                  </Pie>
                </PieChart>
              ) : output.visualization === 'line' ? (
                <LineChart
                  data={normalizedChartData}
                  margin={{ top: 8, right: 16, left: 0, bottom: 8 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    dataKey={chartInfo.xKey}
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                    tickFormatter={(value: number) => formatNumber(chartInfo.yKeys[0] ?? '', value)}
                  />
                  <Tooltip formatter={tooltipFormatter} contentStyle={tooltipStyle} />
                  {plotted.length > 1 && (
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 11 }} />
                  )}
                  {plotted.map(({ dataKey, label }, idx) => (
                    <Line
                      key={dataKey}
                      type="monotone"
                      dataKey={dataKey}
                      name={label}
                      stroke={chartColor(idx)}
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                  ))}
                </LineChart>
              ) : (
                <BarChart
                  data={normalizedChartData}
                  margin={{ top: 8, right: 16, left: 0, bottom: 8 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    dataKey={chartInfo.xKey}
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
                    tickFormatter={(value: number) => formatNumber(chartInfo.yKeys[0] ?? '', value)}
                  />
                  <Tooltip formatter={tooltipFormatter} contentStyle={tooltipStyle} />
                  {plotted.length > 1 && (
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 11 }} />
                  )}
                  {plotted.map(({ dataKey, label }, idx) => (
                    <Bar
                      key={dataKey}
                      dataKey={dataKey}
                      name={label}
                      stackId={stacked ? 'stack' : undefined}
                      fill={chartColor(idx)}
                      radius={!stacked || idx === plotted.length - 1 ? [6, 6, 0, 0] : [0, 0, 0, 0]}
                    />
                  ))}
                </BarChart>
              )}
            </ResponsiveContainer>
          </div>
        )}

        {effectiveTab === 'table' && (
          <div className="-mx-4 -my-4 max-h-72 overflow-auto">
            {output.rows.length === 0 ? (
              <div className="p-6 text-center text-xs text-muted-foreground">
                Query returned 0 rows.
              </div>
            ) : (
              <table className="w-full border-collapse text-left text-xs">
                <thead className="sticky top-0 bg-muted/80 text-[11px] text-muted-foreground backdrop-blur">
                  <tr>
                    {output.columns.map((col) => (
                      <th
                        key={col}
                        title={col}
                        className={cn(
                          'whitespace-nowrap px-3 py-2 font-medium',
                          numericColumns.has(col) && 'text-right',
                        )}
                      >
                        {humanizeColumn(col)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {output.rows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-muted/20">
                      {output.columns.map((col) => (
                        <td
                          key={col}
                          className={cn(
                            'whitespace-nowrap px-3 py-1.5 tabular-nums',
                            numericColumns.has(col) && 'text-right',
                          )}
                        >
                          {formatValue(col, row[col])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {effectiveTab === 'sql' && (
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium text-muted-foreground">
                SQL as run, with access rules applied ({output.dialect})
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 text-xs"
                onClick={() => void copySql()}
              >
                {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                {copied ? 'Copied' : 'Copy SQL'}
              </Button>
            </div>
            <pre className="max-h-64 overflow-auto rounded-lg border border-border bg-muted/50 p-3 font-mono text-[11px] leading-relaxed">
              {output.guarded_sql || output.generated_sql}
            </pre>
            {output.provenance?.bound_params &&
              Object.keys(output.provenance.bound_params).length > 0 && (
                <div className="rounded-md border border-border bg-muted/30 px-3 py-2 font-mono text-[11px]">
                  <span className="font-semibold">Scoped to:</span>{' '}
                  {JSON.stringify(output.provenance.bound_params)}
                </div>
              )}
          </div>
        )}

        {effectiveTab === 'provenance' && output.provenance && (
          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
            <div className="space-y-1 rounded-lg border border-border bg-muted/20 p-3">
              <p className="text-[11px] font-medium text-muted-foreground">Access</p>
              <p className="font-medium">
                {output.provenance.execution_mode === 'b2b2b'
                  ? `Customer view (${output.provenance.end_tenant_id ?? 'scoped'})`
                  : 'Full workspace access'}
              </p>
              <p className="font-mono text-[11px] text-muted-foreground">
                Filtered tables: {output.provenance.scoped_tables?.join(', ') || 'none'}
              </p>
            </div>
            <div className="space-y-1 rounded-lg border border-border bg-muted/20 p-3">
              <p className="text-[11px] font-medium text-muted-foreground">Based on</p>
              <p className="text-[11px]">
                Concepts: {output.provenance.concepts_considered?.join(', ') || 'Not specified'}
              </p>
              <p className="text-[11px] text-muted-foreground">
                Rules: {output.provenance.rules_applied?.join(', ') || 'None'}
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

/** Verified example questions the model found for this question. */
export function GoldenExamplesCard({
  state,
  output,
}: {
  state: string
  output?: Array<GoldenExampleItem>
}) {
  const [open, setOpen] = useState(false)

  if (state === 'input-streaming' || state === 'input-available') {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/30 px-3.5 py-2 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        <span>Looking up verified example questions…</span>
      </div>
    )
  }

  const items = Array.isArray(output) ? output : []
  return (
    <div className="rounded-xl border border-border bg-muted/20 text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2 text-left hover:bg-muted/40"
      >
        <div className="flex items-center gap-2">
          <BookOpen className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="font-medium">Verified examples ({items.length})</span>
        </div>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
        )}
      </button>
      {open && (
        <div className="space-y-2 border-t border-border/70 p-3">
          {items.map((item, idx) => (
            <div key={idx} className="space-y-1 rounded-md border border-border bg-background p-2">
              <div className="flex items-center gap-1.5">
                <Database className="h-3 w-3 text-muted-foreground" />
                <span className="font-medium">{item.question}</span>
                <Badge variant="outline" className="font-mono text-[10px]">
                  {item.dialect}
                </Badge>
              </div>
              <pre className="overflow-x-auto font-mono text-[10px] text-muted-foreground">
                {item.sql}
              </pre>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
