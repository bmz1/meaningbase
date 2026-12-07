import { Link, useRouterState } from '@tanstack/react-router'
import {
  ChevronRight,
  Database,
  FlaskConical,
  LayoutDashboard,
  MessageSquare,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRight,
  Plus,
  Settings,
  ShieldCheck,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { LogoMark } from '~/components/brand/logo'
import { Button } from '~/components/ui/button'
import { Separator } from '~/components/ui/separator'
import { cn } from '~/lib/utils'
import { useWorkspace } from '~/lib/workspace-context'

type SourceView = 'overview' | 'model' | 'test' | 'customer'

const sourceSubViews: ReadonlyArray<{
  view: SourceView
  label: string
  icon: typeof LayoutDashboard
}> = [
  { view: 'overview', label: 'Overview', icon: LayoutDashboard },
  { view: 'model', label: 'Business model', icon: Network },
  { view: 'test', label: 'Test & feedback', icon: FlaskConical },
  { view: 'customer', label: 'Customer & embed', icon: PanelRight },
]

export function AppShell({ children }: { children: ReactNode }) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false)
  const { sources, isLoading, sourceError } = useWorkspace()
  const { pathname, search } = useRouterState({ select: (state) => state.location })

  const sourceMatch = pathname.match(/^\/sources\/([^/]+)/)
  const activeSourceId = sourceMatch ? decodeURIComponent(sourceMatch[1]) : null
  const activeSource = activeSourceId
    ? (sources.find((item) => item.id === activeSourceId) ?? null)
    : null
  const currentView = typeof search.view === 'string' ? search.view : 'overview'

  const inAsk = pathname === '/chat' || (Boolean(activeSourceId) && currentView === 'ask')
  const inSourcesIndex = pathname === '/sources'
  const inSecurity = pathname === '/security'
  const inSettings = pathname === '/settings'

  // Auto-expand the active source, or the sole source when browsing outside a source detail page.
  const expandedSourceId =
    activeSourceId ?? (sources.length === 1 ? (sources[0]?.id ?? null) : null)

  const activeSubLabel =
    activeSource && currentView !== 'ask'
      ? (sourceSubViews.find((item) => item.view === currentView)?.label ?? 'Overview')
      : null

  const pageTitle = inAsk
    ? activeSource
      ? `Ask · ${activeSource.name}`
      : 'Ask'
    : activeSource
      ? `${activeSource.name}`
      : inSourcesIndex
        ? 'Data sources'
        : inSecurity
          ? 'Security & SQL Guard'
          : inSettings
            ? 'Settings'
            : 'meaningbase'

  function closeMobile() {
    setMobileSidebarOpen(false)
  }

  return (
    <div className="flex min-h-screen flex-col bg-sidebar text-foreground md:h-dvh md:min-h-0 md:flex-row md:overflow-hidden">
      <aside
        id="workspace-sidebar"
        className={cn(
          'shrink-0 flex-col bg-sidebar p-3 text-sidebar-foreground md:sticky md:top-0 md:flex md:h-screen md:transition-[width] md:duration-200',
          mobileSidebarOpen ? 'flex' : 'hidden',
          sidebarCollapsed ? 'md:w-16 md:px-2' : 'md:w-64 md:px-3',
        )}
      >
        {/* Brand Header */}
        <Link
          to="/sources"
          aria-label="meaningbase data sources"
          onClick={closeMobile}
          className={cn(
            'flex items-center gap-2.5 rounded-lg px-2 py-1 hover:bg-sidebar-accent/60',
            sidebarCollapsed && 'md:justify-center md:px-0',
          )}
        >
          <LogoMark />
          <span
            className={cn(
              'truncate text-[15px] font-semibold tracking-tight',
              sidebarCollapsed && 'md:sr-only',
            )}
          >
            meaning<span className="text-brand">base</span>
          </span>
        </Link>

        {/* Scrollable Middle Navigation */}
        <nav
          aria-label="App navigation"
          className="mt-4 flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto pr-0.5"
        >
          {/* Primary Links */}
          <div className="space-y-1">
            <Link
              to="/chat"
              search={{ sample: undefined }}
              title="Ask"
              aria-current={inAsk ? 'page' : undefined}
              onClick={closeMobile}
              className={cn(
                'flex min-h-9 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-ring',
                inAsk
                  ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                  : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                sidebarCollapsed && 'md:justify-center md:px-0',
              )}
            >
              <MessageSquare className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className={cn('truncate', sidebarCollapsed && 'md:sr-only')}>Ask</span>
            </Link>

            <Link
              to="/sources"
              title="Data sources"
              aria-current={inSourcesIndex ? 'page' : undefined}
              onClick={closeMobile}
              className={cn(
                'flex min-h-9 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-ring',
                inSourcesIndex
                  ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                  : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                sidebarCollapsed && 'md:justify-center md:px-0',
              )}
            >
              <Database className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className={cn('flex-1 truncate', sidebarCollapsed && 'md:sr-only')}>
                Data sources
              </span>
              {!sidebarCollapsed && sources.length > 0 && (
                <span className="rounded-full bg-background/80 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                  {sources.length}
                </span>
              )}
            </Link>
          </div>

          {/* Live Workspace Data Sources Tree */}
          {!sidebarCollapsed && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between px-2.5">
                <span className="text-[11px] font-semibold tracking-wider text-muted-foreground/80 uppercase">
                  Models
                </span>
                <Link
                  to="/sources"
                  title="Add data source"
                  aria-label="Add data source"
                  onClick={closeMobile}
                  className="inline-flex h-5 w-5 items-center justify-center rounded text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>

              {isLoading ? (
                <div className="space-y-1.5 px-2.5 py-1">
                  <div className="h-6 animate-pulse rounded-md bg-sidebar-accent/50" />
                  <div className="h-6 w-3/4 animate-pulse rounded-md bg-sidebar-accent/40" />
                </div>
              ) : sources.length === 0 ? (
                <Link
                  to="/sources"
                  onClick={closeMobile}
                  className="mx-1 block rounded-lg border border-dashed border-sidebar-border px-3 py-2.5 text-xs text-muted-foreground transition-colors hover:border-ring/50 hover:bg-sidebar-accent/40 hover:text-sidebar-foreground"
                >
                  Connect Postgres or ClickHouse to build your first model
                </Link>
              ) : (
                <ul className="space-y-1">
                  {sources.map((source) => {
                    const isSelected = source.id === activeSourceId
                    const isExpanded = source.id === expandedSourceId
                    const statusDot = source.published_version
                      ? 'bg-emerald-500'
                      : source.latest_version
                        ? 'bg-amber-500'
                        : 'bg-muted-foreground/40'
                    const versionBadge = source.published_version
                      ? `v${source.published_version.version_num}`
                      : source.latest_version
                        ? 'draft'
                        : source.dialect === 'clickhouse'
                          ? 'CH'
                          : 'PG'

                    return (
                      <li key={source.id} className="space-y-0.5">
                        <Link
                          to="/sources/$sourceId"
                          params={{ sourceId: source.id }}
                          onClick={closeMobile}
                          className={cn(
                            'flex min-h-8 items-center gap-2 rounded-md px-2.5 py-1.5 text-sm transition-colors',
                            isSelected && !inAsk
                              ? 'bg-sidebar-accent/80 font-medium text-sidebar-accent-foreground'
                              : 'text-sidebar-foreground/85 hover:bg-sidebar-accent/50 hover:text-sidebar-foreground',
                          )}
                        >
                          <span
                            className={cn('h-2 w-2 shrink-0 rounded-full', statusDot)}
                            aria-hidden="true"
                          />
                          <span className="min-w-0 flex-1 truncate">{source.name}</span>
                          <span className="shrink-0 rounded bg-background/70 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                            {versionBadge}
                          </span>
                        </Link>

                        {isExpanded && (
                          <ul className="ml-3.5 space-y-0.5 border-l border-sidebar-border pl-2.5">
                            {sourceSubViews.map(({ view, label, icon: Icon }) => {
                              const subActive =
                                isSelected &&
                                !inAsk &&
                                (view === 'overview'
                                  ? currentView === 'overview'
                                  : currentView === view)
                              return (
                                <li key={view}>
                                  <Link
                                    to="/sources/$sourceId"
                                    params={{ sourceId: source.id }}
                                    search={view === 'overview' ? {} : { view }}
                                    onClick={closeMobile}
                                    aria-current={subActive ? 'page' : undefined}
                                    className={cn(
                                      'flex min-h-8 items-center gap-2 rounded-md px-2 py-1 text-xs transition-colors',
                                      subActive
                                        ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                                        : 'text-muted-foreground hover:bg-sidebar-accent/50 hover:text-sidebar-foreground',
                                    )}
                                  >
                                    <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                    <span className="min-w-0 flex-1 truncate">{label}</span>
                                    {view === 'customer' && source.b2b2b_enabled && (
                                      <span
                                        title="Customer access enabled"
                                        className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500"
                                      />
                                    )}
                                  </Link>
                                </li>
                              )
                            })}
                          </ul>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          )}

          {/* Governance Section */}
          <div className="space-y-1">
            {!sidebarCollapsed && (
              <p className="px-2.5 text-[11px] font-semibold tracking-wider text-muted-foreground/80 uppercase">
                Governance
              </p>
            )}
            <Link
              to="/security"
              title="Security & SQL Guard"
              aria-current={inSecurity ? 'page' : undefined}
              onClick={closeMobile}
              className={cn(
                'flex min-h-9 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-ring',
                inSecurity
                  ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                  : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                sidebarCollapsed && 'md:justify-center md:px-0',
              )}
            >
              <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className={cn('truncate', sidebarCollapsed && 'md:sr-only')}>
                Security &amp; Guard
              </span>
            </Link>
          </div>
        </nav>

        {/* Footer: Settings + Live Workspace Health */}
        <div className="mt-3 space-y-1.5 border-t border-sidebar-border pt-3">
          <Link
            to="/settings"
            title="Settings (Models & API keys)"
            aria-current={inSettings ? 'page' : undefined}
            onClick={closeMobile}
            className={cn(
              'flex min-h-9 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-ring',
              inSettings
                ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
              sidebarCollapsed && 'md:justify-center md:px-0',
            )}
          >
            <Settings className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className={cn('truncate', sidebarCollapsed && 'md:sr-only')}>Settings</span>
          </Link>

          <div
            title={sourceError ? 'API unreachable' : 'API connected'}
            className={cn(
              'flex items-center gap-2 rounded-md px-2.5 py-1.5 text-[11px] text-muted-foreground',
              sidebarCollapsed && 'md:justify-center md:px-0',
            )}
          >
            <span
              className={cn(
                'h-2 w-2 shrink-0 rounded-full',
                isLoading
                  ? 'bg-muted-foreground/40'
                  : sourceError
                    ? 'bg-destructive'
                    : 'bg-emerald-500',
              )}
              aria-hidden="true"
            />
            <span className={cn('truncate', sidebarCollapsed && 'md:sr-only')}>
              {isLoading
                ? 'Connecting…'
                : sourceError
                  ? 'API unreachable'
                  : `API connected · ${sources.length} ${sources.length === 1 ? 'source' : 'sources'}`}
            </span>
          </div>
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden border border-border bg-background md:m-2 md:ml-0 md:rounded-xl md:shadow-sm">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-3 sm:px-4">
          <Button
            variant="ghost"
            size="icon"
            className="h-8 w-8 md:hidden"
            aria-label={mobileSidebarOpen ? 'Hide navigation' : 'Show navigation'}
            aria-controls="workspace-sidebar"
            aria-expanded={mobileSidebarOpen}
            onClick={() => setMobileSidebarOpen((open) => !open)}
          >
            {mobileSidebarOpen ? <PanelLeftClose /> : <PanelLeftOpen />}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="hidden h-8 w-8 md:inline-flex"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-controls="workspace-sidebar"
            aria-expanded={!sidebarCollapsed}
            onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
          >
            {sidebarCollapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
          </Button>
          <Separator orientation="vertical" className="mr-2 h-4" />
          <div className="flex min-w-0 items-center gap-1.5 text-sm">
            <span className="truncate font-medium">{pageTitle}</span>
            {activeSubLabel && (
              <>
                <ChevronRight
                  className="h-3.5 w-3.5 shrink-0 text-muted-foreground"
                  aria-hidden="true"
                />
                <span className="truncate text-muted-foreground">{activeSubLabel}</span>
              </>
            )}
          </div>
        </header>
        <div className="relative min-w-0 flex-1 md:min-h-0 md:overflow-y-auto">{children}</div>
      </main>
    </div>
  )
}
