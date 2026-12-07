import { Link } from '@tanstack/react-router'
import { BookOpen, Check, Code2, Loader2, Plus, Shield, Table2, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '~/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import { cn } from '~/lib/utils'
import {
  type DataSourceItem,
  type GoldenQueryItem,
  type SourceBusinessRuleItem,
  type SourceTableItem,
  createGoldenQueryFn,
  createSourceBusinessRuleFn,
  deleteGoldenQueryFn,
  deleteSourceBusinessRuleFn,
  listGoldenQueriesFn,
  listSourceBusinessRulesFn,
  listSourceTablesFn,
  updateTableAnnotationFn,
} from '~/server/api'

const AUDIENCE_LABEL: Record<string, string> = {
  b2b2b_exposed: 'Customers and your team',
  internal_only: 'Your team only',
}

const ISOLATION_LABEL: Record<string, string> = {
  direct: 'Filtered by customer column',
  inherited: 'Filtered through a parent table',
  shared_reference: 'Same for every customer',
  blocked: 'Hidden from customers',
}
export function SourceAnnotations({
  activeSource,
  initialTab = 'rules',
  versionId,
  editable = true,
  accessOnly = false,
  onChange,
}: {
  activeSource: DataSourceItem
  initialTab?: 'rules' | 'tables' | 'golden'
  versionId?: string
  editable?: boolean
  accessOnly?: boolean
  onChange: () => void
}) {
  const [tables, setTables] = useState<Array<SourceTableItem>>([])
  const [goldenQueries, setGoldenQueries] = useState<Array<GoldenQueryItem>>([])
  const [businessRules, setBusinessRules] = useState<Array<SourceBusinessRuleItem>>([])
  const [loading, setLoading] = useState(false)
  const [savingId, setSavingId] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<{ kind: 'success' | 'error'; text: string } | null>(null)

  // Editable draft state per table
  const [tableEdits, setTableEdits] = useState<
    Record<
      string,
      {
        audience: 'internal_only' | 'b2b2b_exposed'
        isolationMode: 'direct' | 'inherited' | 'shared_reference' | 'blocked'
        tenantColumn: string
        parentTable: string
        joinOn: string
      }
    >
  >({})

  // New Saved questions form
  const [gqQuestion, setGqQuestion] = useState('')
  const [gqSql, setGqSql] = useState('')
  const [gqMode, setGqMode] = useState<'b2b2b' | 'internal'>('internal')

  // New Business Rule form
  const [ruleName, setRuleName] = useState('')
  const [ruleDesc, setRuleDesc] = useState('')
  const [ruleSql, setRuleSql] = useState('')
  const [ruleAudience, setRuleAudience] = useState<'b2b2b_exposed' | 'internal_only'>(
    'b2b2b_exposed',
  )

  const loadSourceData = useCallback(
    async (sourceId: string) => {
      setLoading(true)
      try {
        const [tbls, gqs, rules] = await Promise.all([
          listSourceTablesFn({ data: { sourceId } }),
          listGoldenQueriesFn({ data: { sourceId } }),
          listSourceBusinessRulesFn({ data: { sourceId } }),
        ])
        setTables(tbls)
        setGoldenQueries(versionId ? gqs.filter((item) => item.version_id === versionId) : gqs)
        setBusinessRules(versionId ? rules.filter((item) => item.version_id === versionId) : rules)

        const nextEdits: typeof tableEdits = {}
        for (const tbl of tbls) {
          const tenantCol =
            tbl.isolation_rule.filters?.[0]?.column ??
            tbl.columns.find((c) => c.is_candidate_tenant_field)?.column_name ??
            ''
          nextEdits[tbl.id] = {
            audience: tbl.audience,
            isolationMode: tbl.isolation_rule.mode,
            tenantColumn: tenantCol,
            parentTable: tbl.isolation_rule.parent_table ?? '',
            joinOn: tbl.isolation_rule.join_on ?? '',
          }
        }
        setTableEdits(nextEdits)
      } finally {
        setLoading(false)
      }
    },
    [versionId],
  )

  useEffect(() => {
    if (activeSource?.id) {
      void loadSourceData(activeSource.id)
    } else {
      setTables([])
      setGoldenQueries([])
      setBusinessRules([])
    }
  }, [activeSource?.id, loadSourceData])

  async function handleSaveTable(tbl: SourceTableItem) {
    if (!activeSource) return
    const draft = tableEdits[tbl.id]
    if (!draft) return
    setSavingId(tbl.id)
    setFeedback(null)
    try {
      const res = await updateTableAnnotationFn({
        data: {
          sourceId: activeSource.id,
          tableId: tbl.id,
          audience: draft.audience,
          isolationMode: draft.isolationMode,
          tenantColumn: draft.tenantColumn || null,
          parentTable: draft.parentTable || null,
          joinOn: draft.joinOn || null,
        },
      })
      if (res.ok) {
        setFeedback({
          kind: 'success',
          text: `Saved isolation & audience annotation for ${tbl.table_name}.`,
        })
        await loadSourceData(activeSource.id)
        onChange()
      } else {
        setFeedback({ kind: 'error', text: res.error })
      }
    } finally {
      setSavingId(null)
    }
  }

  async function handleAddGoldenQuery(e: React.FormEvent) {
    e.preventDefault()
    if (!editable || !activeSource || !gqQuestion.trim() || !gqSql.trim()) return
    setSavingId('add-gq')
    setFeedback(null)
    try {
      const res = await createGoldenQueryFn({
        data: {
          sourceId: activeSource.id,
          versionId,
          question: gqQuestion.trim(),
          certifiedSql: gqSql.trim(),
          dialect: activeSource.dialect,
          executionMode: gqMode,
        },
      })
      if (res.ok) {
        setGqQuestion('')
        setGqSql('')
        setFeedback({
          kind: 'success',
          text: 'Verified example saved to this draft.',
        })
        await loadSourceData(activeSource.id)
        onChange()
      } else {
        setFeedback({ kind: 'error', text: res.error })
      }
    } finally {
      setSavingId(null)
    }
  }

  async function handleDeleteGoldenQuery(queryId: string) {
    if (!activeSource) return
    setSavingId(queryId)
    try {
      const res = await deleteGoldenQueryFn({ data: { queryId } })
      if (res.ok) {
        await loadSourceData(activeSource.id)
        onChange()
      }
    } finally {
      setSavingId(null)
    }
  }

  async function handleAddRule(e: React.FormEvent) {
    e.preventDefault()
    if (!editable || !activeSource || !ruleName.trim() || !ruleDesc.trim() || !ruleSql.trim())
      return
    setSavingId('add-rule')
    setFeedback(null)
    try {
      const res = await createSourceBusinessRuleFn({
        data: {
          sourceId: activeSource.id,
          name: ruleName.trim(),
          description: ruleDesc.trim(),
          sqlPredicate: ruleSql.trim(),
          audience: ruleAudience,
        },
      })
      if (res.ok) {
        setRuleName('')
        setRuleDesc('')
        setRuleSql('')
        setFeedback({ kind: 'success', text: `Saved business rule "${res.data.name}".` })
        await loadSourceData(activeSource.id)
        onChange()
      } else {
        setFeedback({ kind: 'error', text: res.error })
      }
    } finally {
      setSavingId(null)
    }
  }

  async function handleDeleteRule(ruleId: string) {
    if (!activeSource) return
    setSavingId(ruleId)
    try {
      const res = await deleteSourceBusinessRuleFn({ data: { ruleId } })
      if (res.ok) {
        await loadSourceData(activeSource.id)
        onChange()
      }
    } finally {
      setSavingId(null)
    }
  }

  return (
    <div className="flex flex-1 flex-col gap-5 p-4 lg:p-6">
      {feedback && (
        <div
          className={cn(
            'rounded-lg border px-4 py-2.5 text-xs',
            feedback.kind === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-red-200 bg-red-50 text-red-900',
          )}
        >
          {feedback.text}
        </div>
      )}

      <Tabs defaultValue={initialTab} className="space-y-4">
        {!accessOnly && (
          <TabsList>
            <TabsTrigger hidden value="tables" className="gap-1.5">
              <Table2 className="h-3.5 w-3.5" />
              Tables & Isolation ({tables.length})
            </TabsTrigger>
            <TabsTrigger value="golden" className="gap-1.5">
              <Code2 className="h-3.5 w-3.5" />
              Saved questions ({goldenQueries.length})
            </TabsTrigger>
            <TabsTrigger value="rules" className="gap-1.5">
              <BookOpen className="h-3.5 w-3.5" />
              Business Rules ({businessRules.length})
            </TabsTrigger>
          </TabsList>
        )}

        {/* TAB 1: Tables & B2B2B Isolation Annotations */}
        <TabsContent value="tables" className="space-y-4">
          {loading ? (
            <div className="flex items-center gap-2 py-8 text-xs text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading profiled tables…
            </div>
          ) : tables.length === 0 ? (
            <Card className="border-dashed">
              <CardContent className="flex flex-col items-center justify-center py-10 text-center">
                <p className="text-sm font-medium">
                  No tables profiled yet for {activeSource.name}
                </p>
                <Link
                  to="/sources/$sourceId"
                  params={{ sourceId: activeSource.id }}
                  className="mt-3 inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
                >
                  Go to Overview to profile schema
                </Link>
              </CardContent>
            </Card>
          ) : (
            tables.map((tbl) => {
              const edit = tableEdits[tbl.id]
              const isSaving = savingId === tbl.id
              return (
                <Card key={tbl.id}>
                  <CardHeader className="pb-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Shield className="h-4 w-4 text-muted-foreground" />
                        <CardTitle className="font-mono text-sm">
                          {tbl.schema_name}.{tbl.table_name}
                        </CardTitle>
                        <Badge variant={tbl.audience === 'b2b2b_exposed' ? 'success' : 'outline'}>
                          {AUDIENCE_LABEL[tbl.audience]}
                        </Badge>
                        <Badge variant="outline">{ISOLATION_LABEL[tbl.isolation_rule.mode]}</Badge>
                      </div>
                      <span className="text-xs text-muted-foreground">
                        {tbl.columns.length} columns
                        {tbl.row_count_estimate != null
                          ? ` · ~${tbl.row_count_estimate.toLocaleString()} rows`
                          : ''}
                      </span>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    {/* Annotation Editor Controls */}
                    {edit && (
                      <div className="grid grid-cols-1 gap-3 rounded-lg border border-border bg-muted/30 p-3 md:grid-cols-12">
                        <div className="space-y-1 md:col-span-3">
                          <label className="text-[11px] font-medium text-muted-foreground">
                            Who can see it
                          </label>
                          <select
                            value={edit.audience}
                            onChange={(e) =>
                              setTableEdits((prev) => ({
                                ...prev,
                                [tbl.id]: {
                                  ...edit,
                                  audience: e.target.value as 'internal_only' | 'b2b2b_exposed',
                                },
                              }))
                            }
                            className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs"
                          >
                            <option value="b2b2b_exposed">{AUDIENCE_LABEL.b2b2b_exposed}</option>
                            <option value="internal_only">{AUDIENCE_LABEL.internal_only}</option>
                          </select>
                        </div>

                        <div className="space-y-1 md:col-span-3">
                          <label className="text-[11px] font-medium text-muted-foreground">
                            Customer rows
                          </label>
                          <select
                            value={edit.isolationMode}
                            onChange={(e) =>
                              setTableEdits((prev) => ({
                                ...prev,
                                [tbl.id]: {
                                  ...edit,
                                  isolationMode: e.target.value as
                                    | 'direct'
                                    | 'inherited'
                                    | 'shared_reference'
                                    | 'blocked',
                                },
                              }))
                            }
                            className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs"
                          >
                            <option value="direct">{ISOLATION_LABEL.direct}</option>
                            <option value="inherited">{ISOLATION_LABEL.inherited}</option>
                            <option value="shared_reference">
                              {ISOLATION_LABEL.shared_reference}
                            </option>
                            <option value="blocked">{ISOLATION_LABEL.blocked}</option>
                          </select>
                        </div>

                        {edit.isolationMode === 'direct' && (
                          <div className="space-y-1 md:col-span-4">
                            <label className="text-[11px] font-medium text-muted-foreground">
                              Customer column
                            </label>
                            <select
                              value={edit.tenantColumn}
                              onChange={(e) =>
                                setTableEdits((prev) => ({
                                  ...prev,
                                  [tbl.id]: { ...edit, tenantColumn: e.target.value },
                                }))
                              }
                              className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 font-mono text-xs"
                            >
                              <option value="">Choose a column…</option>
                              {tbl.columns.map((col) => (
                                <option key={col.column_name} value={col.column_name}>
                                  {col.column_name}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}

                        {edit.isolationMode === 'inherited' && (
                          <>
                            <div className="space-y-1 md:col-span-2">
                              <label className="text-[11px] font-medium text-muted-foreground">
                                Parent table
                              </label>
                              <input
                                type="text"
                                value={edit.parentTable}
                                onChange={(e) =>
                                  setTableEdits((prev) => ({
                                    ...prev,
                                    [tbl.id]: { ...edit, parentTable: e.target.value },
                                  }))
                                }
                                placeholder="tbl_booking"
                                className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 font-mono text-xs"
                              />
                            </div>
                            <div className="space-y-1 md:col-span-2">
                              <label className="text-[11px] font-medium text-muted-foreground">
                                Joined on
                              </label>
                              <input
                                type="text"
                                value={edit.joinOn}
                                onChange={(e) =>
                                  setTableEdits((prev) => ({
                                    ...prev,
                                    [tbl.id]: { ...edit, joinOn: e.target.value },
                                  }))
                                }
                                placeholder="booking_id = id"
                                className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 font-mono text-xs"
                              />
                            </div>
                          </>
                        )}

                        {(edit.isolationMode === 'shared_reference' ||
                          edit.isolationMode === 'blocked') && (
                          <div className="flex items-end text-[11px] text-muted-foreground md:col-span-4">
                            {edit.isolationMode === 'blocked'
                              ? 'Customers can never query this table.'
                              : 'Every customer sees all rows. Use this for lookup tables.'}
                          </div>
                        )}

                        <div className="flex items-end justify-end md:col-span-2">
                          <Button
                            size="sm"
                            disabled={isSaving}
                            onClick={() => void handleSaveTable(tbl)}
                          >
                            {isSaving ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Check className="h-3.5 w-3.5" />
                            )}
                            Save
                          </Button>
                        </div>
                      </div>
                    )}

                    {/* Column Schema & Sample Values */}
                    <div className="overflow-x-auto rounded-lg border border-border">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead className="bg-muted/50 text-[11px] text-muted-foreground">
                          <tr>
                            <th className="px-3 py-2 font-medium">Column</th>
                            <th className="px-3 py-2 font-medium">Type</th>
                            <th className="px-3 py-2 font-medium">Flags</th>
                            <th className="px-3 py-2 font-medium">PII-Safe Samples</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {tbl.columns.map((col) => (
                            <tr key={col.id} className="hover:bg-muted/20">
                              <td className="px-3 py-1.5 font-mono font-medium">
                                {col.column_name}
                              </td>
                              <td className="px-3 py-1.5 font-mono text-[11px] text-muted-foreground">
                                {col.data_type}
                              </td>
                              <td className="px-3 py-1.5">
                                <div className="flex flex-wrap gap-1">
                                  {col.is_primary_key && <Badge variant="secondary">PK</Badge>}
                                  {col.is_candidate_tenant_field && (
                                    <Badge variant="warning">Tenant Key</Badge>
                                  )}
                                </div>
                              </td>
                              <td className="px-3 py-1.5 font-mono text-[11px] text-muted-foreground">
                                {col.sample_values.length > 0
                                  ? col.sample_values.slice(0, 4).map(String).join(', ')
                                  : '—'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </CardContent>
                </Card>
              )
            })
          )}
        </TabsContent>

        {/* TAB 2: Saved questions Q&A Pairs */}
        <TabsContent
          hidden={accessOnly}
          value="golden"
          className="grid grid-cols-1 gap-6 lg:grid-cols-12"
        >
          <Card className="lg:col-span-5">
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Add Verified Example</CardTitle>
                  <CardDescription className="text-xs">
                    Teach the model exact SQL patterns for your highest-value questions.
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleAddGoldenQuery(e)} className="space-y-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium">Business Question</label>
                  <input
                    type="text"
                    value={gqQuestion}
                    onChange={(e) => setGqQuestion(e.target.value)}
                    placeholder="e.g., What first class bookings have at-risk connections?"
                    className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">
                    Certified SQL ({activeSource.dialect})
                  </label>
                  <textarea
                    rows={7}
                    value={gqSql}
                    onChange={(e) => setGqSql(e.target.value)}
                    placeholder="SELECT ..."
                    className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Execution Audience</label>
                  <select
                    value={gqMode}
                    onChange={(e) => setGqMode(e.target.value as 'b2b2b' | 'internal')}
                    className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs"
                  >
                    <option value="b2b2b">B2B2B & Internal (Shared pattern)</option>
                    <option value="internal">Internal Only</option>
                  </select>
                </div>
                <Button
                  type="submit"
                  className="w-full"
                  disabled={!editable || savingId !== null || !gqQuestion.trim() || !gqSql.trim()}
                >
                  {savingId === 'add-gq' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Plus className="h-4 w-4" />
                  )}
                  Save verified example
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="lg:col-span-7">
            <CardHeader>
              <CardTitle className="text-base">
                Verified examples ({goldenQueries.length})
              </CardTitle>
              <CardDescription className="text-xs">
                Retrieved as verified few-shot examples during synthesis and Chat.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {goldenQueries.length === 0 ? (
                <div className="rounded-lg border border-dashed border-border py-10 text-center text-xs text-muted-foreground">
                  No verified examples yet. Add one on the left or save an answer directly from Chat
                  or Test questions.
                </div>
              ) : (
                goldenQueries.map((gq) => (
                  <div key={gq.id} className="space-y-2 rounded-lg border border-border p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-1">
                        <p className="text-xs font-semibold">{gq.question}</p>
                        <div className="flex items-center gap-1.5">
                          <Badge variant="outline" className="font-mono text-[10px]">
                            {gq.dialect}
                          </Badge>
                          <Badge variant={gq.execution_mode === 'b2b2b' ? 'success' : 'secondary'}>
                            {gq.execution_mode}
                          </Badge>
                        </div>
                      </div>
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-7 w-7 text-muted-foreground hover:text-destructive"
                        disabled={!editable || savingId === gq.id}
                        onClick={() => void handleDeleteGoldenQuery(gq.id)}
                        aria-label="Delete golden query"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                    <pre className="overflow-x-auto rounded-md bg-muted/60 p-2.5 font-mono text-[11px] leading-relaxed">
                      {gq.certified_sql}
                    </pre>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* TAB 3: Domain Business Rules */}
        <TabsContent
          hidden={accessOnly}
          value="rules"
          className="grid grid-cols-1 gap-6 lg:grid-cols-12"
        >
          <Card className="lg:col-span-5">
            <CardHeader>
              <div className="flex items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Add Business Rule Annotation</CardTitle>
                  <CardDescription className="text-xs">
                    Encode business definitions (e.g., At-Risk Connection, Active Churn) as reusable
                    SQL predicates.
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <form onSubmit={(e) => void handleAddRule(e)} className="space-y-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium">Rule Name</label>
                  <input
                    type="text"
                    value={ruleName}
                    onChange={(e) => setRuleName(e.target.value)}
                    placeholder="e.g., At-Risk Connection"
                    className="w-full rounded-md border border-input bg-background px-3 py-2 text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Business Definition</label>
                  <textarea
                    rows={3}
                    value={ruleDesc}
                    onChange={(e) => setRuleDesc(e.target.value)}
                    placeholder="Describe what this domain rule means in plain English…"
                    className="w-full rounded-md border border-input bg-background p-2.5 text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">SQL Predicate</label>
                  <textarea
                    rows={3}
                    value={ruleSql}
                    onChange={(e) => setRuleSql(e.target.value)}
                    placeholder="e.g., EXTRACT(EPOCH FROM (f2.departure_time - f1.arrival_time)) / 60 < a.min_connection_minutes"
                    className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Audience</label>
                  <select
                    value={ruleAudience}
                    onChange={(e) =>
                      setRuleAudience(e.target.value as 'b2b2b_exposed' | 'internal_only')
                    }
                    className="w-full rounded-md border border-input bg-background px-3 py-1.5 text-xs"
                  >
                    <option value="b2b2b_exposed">{AUDIENCE_LABEL.b2b2b_exposed}</option>
                    <option value="internal_only">{AUDIENCE_LABEL.internal_only}</option>
                  </select>
                </div>
                <Button
                  type="submit"
                  className="w-full"
                  disabled={
                    !editable ||
                    savingId !== null ||
                    !ruleName.trim() ||
                    !ruleDesc.trim() ||
                    !ruleSql.trim()
                  }
                >
                  {savingId === 'add-rule' ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Plus className="h-4 w-4" />
                  )}
                  Save Business Rule
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="lg:col-span-7">
            <CardHeader>
              <CardTitle className="text-base">
                Domain Business Rules ({businessRules.length})
              </CardTitle>
              <CardDescription className="text-xs">
                Applied by the ontology compiler and Text-to-SQL agent when answering questions.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {businessRules.length === 0 ? (
                <div className="rounded-lg border border-dashed border-border py-10 text-center text-xs text-muted-foreground">
                  No custom business rules yet. Add one on the left or generate a draft to extract
                  domain rules automatically.
                </div>
              ) : (
                businessRules.map((rule) => (
                  <div key={rule.id} className="space-y-2 rounded-lg border border-border p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold">{rule.name}</span>
                          <Badge
                            variant={rule.audience === 'b2b2b_exposed' ? 'success' : 'outline'}
                          >
                            {AUDIENCE_LABEL[rule.audience]}
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">{rule.description}</p>
                      </div>
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-7 w-7 text-muted-foreground hover:text-destructive"
                        disabled={!editable || savingId === rule.id}
                        onClick={() => void handleDeleteRule(rule.id)}
                        aria-label="Delete business rule"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                    <pre className="overflow-x-auto rounded-md bg-muted/60 p-2 font-mono text-[11px]">
                      {rule.sql_predicate}
                    </pre>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  )
}
