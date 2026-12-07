import { Link, useRouterState } from '@tanstack/react-router'
import {
  Database,
  Layers,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
} from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { Button } from '~/components/ui/button'
import { Separator } from '~/components/ui/separator'
import { cn } from '~/lib/utils'

const navigation = [
  { to: '/chat', label: 'Ask', icon: MessageSquare },
  { to: '/sources', label: 'Data sources', icon: Database },
  { to: '/settings', label: 'Settings', icon: Settings },
] as const

export function AppShell({ children }: { children: ReactNode }) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false)
  const { pathname, search } = useRouterState({ select: (state) => state.location })
  const inSources = pathname === '/sources' || pathname.startsWith('/sources/')
  const inAsk = pathname === '/chat' || (inSources && search.view === 'ask')
  const activeDestination = inAsk ? '/chat' : inSources ? '/sources' : pathname
  const title = navigation.find(({ to }) => to === activeDestination)?.label ?? 'OntoSQL'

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
        <Link
          to="/sources"
          aria-label="OntoSQL data sources"
          onClick={() => setMobileSidebarOpen(false)}
          className={cn(
            'flex items-center gap-2.5 rounded-lg px-2 py-1 hover:bg-sidebar-accent/60',
            sidebarCollapsed && 'md:justify-center md:px-0',
          )}
        >
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Layers className="h-4 w-4" aria-hidden="true" />
          </span>
          <span className={cn('truncate text-sm font-semibold', sidebarCollapsed && 'md:sr-only')}>
            OntoSQL
          </span>
        </Link>

        <nav aria-label="App navigation" className="mt-5 flex flex-1 flex-col gap-1">
          {navigation.map(({ to, label, icon: Icon }) => {
            const active = to === activeDestination
            return (
              <Link
                key={to}
                to={to}
                title={label}
                activeOptions={{ exact: to !== '/sources' || inAsk }}
                aria-current={active ? 'page' : undefined}
                onClick={() => setMobileSidebarOpen(false)}
                className={cn(
                  'flex min-h-9 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm transition-colors',
                  'focus-visible:outline-2 focus-visible:outline-ring',
                  active
                    ? 'bg-sidebar-accent font-medium text-sidebar-accent-foreground'
                    : 'text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground',
                  sidebarCollapsed && 'md:justify-center md:px-0',
                  to === '/settings' && 'md:mt-auto',
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className={cn('truncate', sidebarCollapsed && 'md:sr-only')}>{label}</span>
              </Link>
            )
          })}
        </nav>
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
          <span className="text-sm font-medium">{title}</span>
        </header>
        <div className="min-w-0 flex-1 md:min-h-0 md:overflow-y-auto">{children}</div>
      </main>
    </div>
  )
}
