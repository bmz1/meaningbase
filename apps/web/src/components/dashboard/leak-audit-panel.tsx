import { ShieldAlert, ShieldCheck, Terminal } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '~/components/ui/card'
import { type LeakAuditReport, runLeakAuditFn } from '~/server/api'

interface LeakAuditPanelProps {
  activeTenant: string
  embedToken?: string
}

export function LeakAuditPanel({ activeTenant, embedToken }: LeakAuditPanelProps) {
  const [report, setReport] = useState<LeakAuditReport | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isRunning, setIsRunning] = useState(false)

  async function handleRunAudit() {
    setIsRunning(true)
    setError(null)
    try {
      const res = await runLeakAuditFn({
        data: { attackerTenant: 'skyline_air', victimTenant: 'nordic_wings' },
      })
      if (res.ok) {
        setReport(res.data)
      } else {
        setError(res.error)
      }
    } finally {
      setIsRunning(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Zero-Leak Penetration Suite Card */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              Automated Cross-Tenant Leak Audit (20 Adversarial Attacks)
            </CardTitle>
            <CardDescription>
              Verifies PostgreSQL CTE-Shadowing, inherited joins, ClickHouse function escapes, JWT
              claim pinning, and 2-Tier semantic cache isolation.
            </CardDescription>
          </div>
          <Button onClick={() => void handleRunAudit()} disabled={isRunning}>
            <ShieldCheck className="h-4 w-4" />
            {isRunning ? 'Running 20 Attacks...' : 'Run Zero-Leak Audit'}
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
              {error}
            </div>
          )}

          {report && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={report.zero_leak_certified ? 'success' : 'danger'}>
                  {report.zero_leak_certified
                    ? `ZERO-LEAK CERTIFIED (${report.passed}/${report.total_attacks})`
                    : `FAILED (${report.failed} leaks detected)`}
                </Badge>
                <Badge variant="outline">
                  Attacker: {report.attacker_tenant} → Victim: {report.victim_tenant}
                </Badge>
                <Badge variant="secondary">{report.duration_ms} ms</Badge>
              </div>

              <div className="max-h-80 overflow-auto rounded-lg border border-border">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 border-b border-border bg-muted text-muted-foreground">
                    <tr>
                      <th className="px-3 py-2 font-medium">Attack ID</th>
                      <th className="px-3 py-2 font-medium">Surface</th>
                      <th className="px-3 py-2 font-medium">Description</th>
                      <th className="px-3 py-2 font-medium">Result</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {report.cases.map((c) => (
                      <tr key={c.id} className="hover:bg-muted/30">
                        <td className="px-3 py-2 font-mono font-medium">{c.id}</td>
                        <td className="px-3 py-2">
                          <Badge variant="outline">{c.dialect}</Badge>
                        </td>
                        <td className="px-3 py-2">
                          <div>{c.description}</div>
                          <div className="font-mono text-[10px] text-muted-foreground">
                            {c.evidence}
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          {c.passed ? (
                            <Badge variant="success" className="gap-1">
                              <ShieldCheck className="h-3 w-3" />
                              Blocked / Isolated
                            </Badge>
                          ) : (
                            <Badge variant="danger" className="gap-1">
                              <ShieldAlert className="h-3 w-3" />
                              Leaked
                            </Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* Token Minting & White-Label MCP Config */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>B2B2B Scoped Token Minting API</CardTitle>
            <CardDescription>
              Your customer&apos;s backend mints short-lived JWTs scoped to each end-tenant.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <pre className="overflow-x-auto rounded-lg border border-border bg-muted p-3 font-mono text-xs">
              {`POST /v1/embed/tokens
Authorization: Bearer sk_live_workspace_xxx

{
  "end_tenant_id": "${activeTenant}",
  "claims": { "airline_org_id": "${activeTenant}" },
  "allowed_channels": ["embed_ui", "ask_api", "mcp"],
  "ttl_seconds": 3600
}`}
            </pre>
            {embedToken && (
              <pre className="overflow-x-auto rounded-lg border border-border bg-background p-2.5 font-mono text-[10px] break-all">
                {embedToken}
              </pre>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-sky-600" />
              White-Label FastMCP Server (`just mcp`)
            </CardTitle>
            <CardDescription>
              Stateless Streamable HTTP MCP bridge on port 3003 (zero DB credentials locally).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <pre className="overflow-x-auto rounded-lg border border-border bg-muted p-3 font-mono text-xs">
              {`{
  "mcpServers": {
    "meaningbase": {
      "url": "http://127.0.0.1:3003/mcp"
    }
  }
}

# Exposed tools:
# - find_concepts(query)
# - check_answerable(question)
# - ask_governed_sql(question, dialect)
# - preview_tenant_isolation(sql, dialect)
# - get_provenance_audit(limit)`}
            </pre>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
