import {
  Activity,
  Database,
  GitBranch,
  KeyRound,
  Layers,
  LayoutDashboard,
  MessageSquareText,
  PlusCircle,
  Settings,
  ShieldCheck,
  Terminal,
} from 'lucide-react'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'

export type NavSection = 'overview' | 'ask' | 'sources' | 'ontology' | 'guard' | 'b2b2b'

interface AppSidebarProps {
  activeSection: NavSection
  onSelectSection: (section: NavSection) => void
  isCollapsed: boolean
  workosConfigured: boolean
}

const PRIMARY_NAV: Array<{ id: NavSection; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'ask', label: 'Ask Your Data', icon: MessageSquareText },
  { id: 'sources', label: 'Data Sources & Draft', icon: Database },
  { id: 'ontology', label: 'Ontology Graph', icon: GitBranch },
  { id: 'guard', label: 'SQL Guard Playground', icon: ShieldCheck },
  { id: 'b2b2b', label: 'B2B2B Embed & MCP', icon: KeyRound },
]

const INFRA_ITEMS = [
  { label: 'PostgreSQL + ClickHouse', icon: Database, tag: '2 DBs' },
  { label: 'Provenance Ledger', icon: Activity, tag: 'Live' },
  { label: 'MCP Server (FastMCP)', icon: Terminal, tag: 'Ready' },
]

export function AppSidebar({
  activeSection,
  onSelectSection,
  isCollapsed,
  workosConfigured,
}: AppSidebarProps) {
  return (
    <aside
      className={cn(
        'flex shrink-0 flex-col justify-between bg-sidebar text-sidebar-foreground transition-all duration-200',
        isCollapsed ? 'w-16 px-2 py-3' : 'w-64 px-3 py-4',
      )}
    >
      <div className="space-y-5">
        {/* Brand Header */}
        <div className={cn('flex items-center gap-2.5 px-2', isCollapsed && 'justify-center px-0')}>
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Layers className="h-4 w-4" />
          </div>
          {!isCollapsed && (
            <div className="min-w-0">
              <div className="truncate text-sm font-semibold tracking-tight">meaningbase</div>
              <div className="truncate text-[11px] text-muted-foreground">
                Internal + B2B2B Studio
              </div>
            </div>
          )}
        </div>

        {/* Quick Create CTA (dashboard-01 pattern) */}
        {!isCollapsed && (
          <div className="px-1">
            <Button
              size="sm"
              className="w-full justify-start gap-2"
              onClick={() => onSelectSection('ask')}
            >
              <PlusCircle className="h-4 w-4" />
              Ask Your Data (Text-to-SQL)
            </Button>
          </div>
        )}

        {/* Primary Navigation */}
        <nav className="space-y-1">
          {!isCollapsed && (
            <p className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Workspace
            </p>
          )}
          {PRIMARY_NAV.map((item) => {
            const Icon = item.icon
            const isActive = activeSection === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectSection(item.id)}
                className={cn(
                  'flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors',
                  isCollapsed && 'justify-center px-0',
                  isActive
                    ? 'bg-sidebar-accent text-sidebar-accent-foreground'
                    : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                )}
                title={item.label}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!isCollapsed && <span className="truncate">{item.label}</span>}
              </button>
            )
          })}
        </nav>

        {/* Platform Connectors & Governance */}
        {!isCollapsed && (
          <div className="space-y-1">
            <p className="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Platform Plane
            </p>
            {INFRA_ITEMS.map((item) => {
              const Icon = item.icon
              return (
                <div
                  key={item.label}
                  className="flex items-center justify-between rounded-md px-2.5 py-1.5 text-xs text-muted-foreground"
                >
                  <span className="flex items-center gap-2 truncate">
                    <Icon className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{item.label}</span>
                  </span>
                  <Badge variant="outline" className="text-[10px]">
                    {item.tag}
                  </Badge>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Footer: WorkOS User Session */}
      <div
        className={cn(
          'flex items-center gap-2.5 rounded-lg border border-sidebar-border bg-card p-2',
          isCollapsed && 'justify-center p-1.5',
        )}
      >
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-secondary text-xs font-semibold">
          OS
        </div>
        {!isCollapsed && (
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-medium">Dev Steward</div>
            <div className="truncate text-[11px] text-muted-foreground">
              {workosConfigured ? 'WorkOS AuthKit' : 'WorkOS Dev Bypass'}
            </div>
          </div>
        )}
        {!isCollapsed && <Settings className="h-3.5 w-3.5 text-muted-foreground" />}
      </div>
    </aside>
  )
}
