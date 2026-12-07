import { createFileRoute } from '@tanstack/react-router'
import { KeyRound, Play, ShieldAlert, ShieldCheck, Terminal } from 'lucide-react'
import { useState } from 'react'
import { LeakAuditPanel } from '~/components/dashboard/leak-audit-panel'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '~/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import { type GuardPreviewResponse, previewSqlGuardFn } from '~/server/api'

export const Route = createFileRoute('/security')({
  component: SecurityPage,
})

const DEFAULT_PLAYGROUND_SQL = `SELECT b.booking_ref, p.full_name, f1.flight_number AS leg1, f2.flight_number AS leg2,
       f1.dest_airport AS hub, a.min_connection_minutes
FROM tbl_booking b
JOIN tbl_passenger p ON p.id = b.passenger_id
JOIN tbl_booking_segments s1 ON s1.booking_id = b.id AND s1.segment_order = 1
JOIN tbl_booking_segments s2 ON s2.booking_id = b.id AND s2.segment_order = 2
JOIN tbl_flight f1 ON f1.id = s1.flight_id
JOIN tbl_flight f2 ON f2.id = s2.flight_id
JOIN ref_airports a ON a.airport_code = f1.dest_airport
WHERE b.cabin_class = 'FIRST'`

function SecurityPage() {
  const [audience, setAudience] = useState<'internal' | 'skyline_air' | 'nordic_wings'>('internal')
  const mode = audience === 'internal' ? 'internal' : 'b2b2b'
  const activeTenant = audience === 'internal' ? 'skyline_air' : audience
  const [dialect, setDialect] = useState<'postgres' | 'clickhouse'>('postgres')
  const [sqlInput, setSqlInput] = useState(DEFAULT_PLAYGROUND_SQL)
  const [guardPreview, setGuardPreview] = useState<GuardPreviewResponse | null>(null)
  const [guardError, setGuardError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function runGuard(overrideSql?: string, overrideDialect?: 'postgres' | 'clickhouse') {
    const targetSql = overrideSql ?? sqlInput
    const targetDialect = overrideDialect ?? dialect
    setBusy(true)
    setGuardError(null)
    try {
      const res = await previewSqlGuardFn({
        data: {
          sql: targetSql,
          dialect: targetDialect,
          executionMode: mode,
          endTenantId: mode === 'b2b2b' ? activeTenant : undefined,
        },
      })
      if (res.ok) {
        setGuardPreview(res.data)
      } else {
        setGuardPreview(null)
        setGuardError(res.error)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-1 flex-col gap-5 p-4 lg:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Sample airline security lab</h2>
          <p className="text-xs text-muted-foreground">
            Verify fail-closed AST CTE-Shadowing, run the 20-attack zero-leak suite, and configure
            customer-facing Embed JWTs and FastMCP endpoints.
          </p>
        </div>
        <label className="flex items-center gap-2 text-sm">
          Preview audience
          <select
            value={audience}
            onChange={(event) => {
              const value = event.target.value
              if (value === 'internal' || value === 'skyline_air' || value === 'nordic_wings')
                setAudience(value)
              setGuardPreview(null)
              setGuardError(null)
            }}
            className="rounded border border-input bg-background p-2"
          >
            <option value="internal">Internal</option>
            <option value="skyline_air">Skyline Air</option>
            <option value="nordic_wings">Nordic Wings</option>
          </select>
        </label>
      </div>

      <Tabs defaultValue="audit" className="space-y-4">
        <TabsList>
          <TabsTrigger value="audit" className="gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5" />
            20-Attack Zero-Leak Audit
          </TabsTrigger>
          <TabsTrigger value="guard" className="gap-1.5">
            <ShieldAlert className="h-3.5 w-3.5" />
            SQL Guard Playground
          </TabsTrigger>
          <TabsTrigger value="mcp" className="gap-1.5">
            <KeyRound className="h-3.5 w-3.5" />
            Embed JWT & FastMCP
          </TabsTrigger>
        </TabsList>

        <TabsContent value="audit">
          <LeakAuditPanel activeTenant={activeTenant} />
        </TabsContent>

        <TabsContent value="guard">
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader className="pb-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">Input SQL</CardTitle>
                    <CardDescription className="text-xs">
                      Test multi-hop joins, OR-bypass attempts, or blocked internal tables.
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-1 rounded-md border border-border bg-muted p-0.5 text-xs">
                    {(['postgres', 'clickhouse'] as const).map((d) => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => {
                          setDialect(d)
                          if (d === 'clickhouse') {
                            setSqlInput(
                              'SELECT delay_reason, avg(delay_minutes) AS avg_delay FROM flight_delay_events GROUP BY delay_reason',
                            )
                          } else {
                            setSqlInput(DEFAULT_PLAYGROUND_SQL)
                          }
                        }}
                        className={`rounded px-2 py-1 font-medium ${
                          dialect === d
                            ? 'bg-background text-foreground shadow-xs'
                            : 'text-muted-foreground'
                        }`}
                      >
                        {d}
                      </button>
                    ))}
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                <textarea
                  rows={10}
                  value={sqlInput}
                  onChange={(e) => setSqlInput(e.target.value)}
                  className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs"
                />
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" disabled={busy} onClick={() => void runGuard()}>
                    <Play className="h-3.5 w-3.5" />
                    {busy ? 'Evaluating…' : 'Preview Guarded SQL'}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const attack = 'SELECT * FROM internal_billing'
                      setDialect('postgres')
                      setSqlInput(attack)
                      void runGuard(attack, 'postgres')
                    }}
                  >
                    Test Blocked Table Attack
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      const attack = "SELECT * FROM tbl_booking WHERE booking_ref = 'SK-101' OR 1=1"
                      setDialect('postgres')
                      setSqlInput(attack)
                      void runGuard(attack, 'postgres')
                    }}
                  >
                    Test OR 1=1 Bypass
                  </Button>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">CTE-Shadowed Output & Bound Claims</CardTitle>
                <CardDescription className="text-xs">
                  Fail-closed `sqlglot` AST rewrite with verified JWT claim binding.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {guardError ? (
                  <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-900">
                    <p className="font-semibold">Blocked by SQL Guard (Fail-Closed)</p>
                    <p className="mt-1 font-mono">{guardError}</p>
                  </div>
                ) : guardPreview ? (
                  <>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge variant="success">Verified Safe</Badge>
                      <Badge variant="outline" className="font-mono text-[10px]">
                        mode: {guardPreview.execution_mode}
                      </Badge>
                      <Badge variant="outline" className="font-mono text-[10px]">
                        scoped: {guardPreview.scoped_tables.join(', ') || 'none'}
                      </Badge>
                    </div>
                    <pre className="max-h-64 overflow-auto rounded-lg border border-border bg-muted/50 p-3 font-mono text-[11px] leading-relaxed">
                      {guardPreview.guarded_sql}
                    </pre>
                    <div className="rounded-lg border border-border bg-muted/30 p-2.5 font-mono text-[11px]">
                      <span className="font-semibold">Bound Params:</span>{' '}
                      {JSON.stringify(guardPreview.bound_params)}
                    </div>
                  </>
                ) : (
                  <div className="rounded-lg border border-dashed border-border py-12 text-center text-xs text-muted-foreground">
                    Click <span className="font-medium text-foreground">Preview Guarded SQL</span>{' '}
                    to inspect the CTE-shadowed AST output.
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="mcp" className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <KeyRound className="h-4 w-4" />
                B2B2B Embed Token API
              </CardTitle>
              <CardDescription className="text-xs">
                Your SaaS backend mints short-lived HS256 JWTs carrying verified end-tenant claims.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <pre className="overflow-x-auto rounded-lg border border-border bg-muted/50 p-3 font-mono text-[11px] leading-relaxed">
                {`curl -X POST http://localhost:8000/v1/embed/tokens \\
  -H "Content-Type: application/json" \\
  -d '{
    "end_tenant_id": "${activeTenant}",
    "end_user_id": "ops_lead_42",
    "claims": {"airline_org_id": "${activeTenant}"}
  }'`}
              </pre>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Terminal className="h-4 w-4" />
                White-Label FastMCP Server
              </CardTitle>
              <CardDescription className="text-xs">
                Expose your certified ontology & governed Text-to-SQL to Claude Desktop, Cursor, or
                customer agents with zero cross-tenant leakage.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <pre className="overflow-x-auto rounded-lg border border-border bg-muted/50 p-3 font-mono text-[11px] leading-relaxed">
                {`{
  "mcpServers": {
    "meaningbase": {
      "command": "just",
      "args": ["mcp"],
      "env": {
        "MEANINGBASE_API_URL": "http://localhost:8000",
        "MEANINGBASE_EMBED_TOKEN": "<minted-b2b2b-jwt>"
      }
    }
  }
}`}
              </pre>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  )
}
