import { Cpu, Database, ShieldCheck, Sparkles } from 'lucide-react'
import { Badge } from '~/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '~/components/ui/card'
import type { DemoOntologyResponse, HealthResponse } from '~/server/api'

interface SectionCardsProps {
  ontology: DemoOntologyResponse | null
  health: HealthResponse | null
  mode: 'internal' | 'b2b2b'
  activeTenant: string
}

export function SectionCards({ ontology, health, mode, activeTenant }: SectionCardsProps) {
  const conceptsCount = ontology?.concepts.length ?? 0
  const tablesCount = ontology?.tables.length ?? 0
  const rulesCount = ontology?.business_rules.length ?? 0
  const exposedTables = ontology?.tables.filter((t) => t.audience === 'b2b2b_exposed').length ?? 0

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <Card>
        <CardHeader className="pb-2">
          <div className="flex items-center justify-between">
            <CardDescription>Certified Concepts</CardDescription>
            <Badge variant="success" className="gap-1">
              <Sparkles className="h-3 w-3" />
              100%
            </Badge>
          </div>
          <CardTitle className="text-2xl font-semibold tabular-nums">{conceptsCount}</CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {rulesCount} domain rule{rulesCount === 1 ? '' : 's'} attached (at-risk connection)
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <div className="flex items-center justify-between">
            <CardDescription>Visible Tables</CardDescription>
            <Badge variant="info" className="gap-1">
              <Database className="h-3 w-3" />
              PG + CH
            </Badge>
          </div>
          <CardTitle className="text-2xl font-semibold tabular-nums">{tablesCount}</CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {exposedTables} B2B2B-exposed · Fail-closed default deny
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <div className="flex items-center justify-between">
            <CardDescription>Decision &amp; Embeddings</CardDescription>
            <Badge variant="secondary" className="gap-1">
              <Cpu className="h-3 w-3" />
              1024d
            </Badge>
          </div>
          <CardTitle className="truncate text-lg font-semibold font-mono">
            {health?.decision_model ?? 'gemini-decision-1'}
          </CardTitle>
        </CardHeader>
        <CardContent className="truncate text-xs text-muted-foreground font-mono">
          {health?.embedding_model ?? 'gemini-embedding-2'}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-2">
          <div className="flex items-center justify-between">
            <CardDescription>Active Isolation Context</CardDescription>
            <Badge variant={mode === 'internal' ? 'info' : 'warning'} className="gap-1">
              <ShieldCheck className="h-3 w-3" />
              {mode === 'internal' ? 'Internal' : 'B2B2B'}
            </Badge>
          </div>
          <CardTitle className="truncate text-lg font-semibold">
            {mode === 'internal' ? 'WorkOS Workspace' : activeTenant}
          </CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          {mode === 'internal'
            ? 'Full internal_only + b2b2b_exposed visibility'
            : 'Strict CTE-Shadowing via signed et_jwt'}
        </CardContent>
      </Card>
    </div>
  )
}
