import {
  HeadContent,
  Outlet,
  Scripts,
  createRootRoute,
  useRouterState,
} from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { AppShell } from '~/components/layout/app-shell'
import { WorkspaceProvider } from '~/lib/workspace-context'
import appCss from '~/styles/app.css?url'

export const Route = createRootRoute({
  head: () => ({
    meta: [
      { charSet: 'utf-8' },
      { name: 'viewport', content: 'width=device-width, initial-scale=1' },
      { title: 'meaningbase — governed answers from your data' },
    ],
    links: [
      { rel: 'stylesheet', href: appCss },
      { rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg' },
    ],
  }),
  component: RootComponent,
})

function RootComponent() {
  const pathname = useRouterState({ select: (state) => state.location.pathname })
  const isFramelessEmbed = pathname === '/embed'

  if (isFramelessEmbed) {
    return (
      <RootDocument>
        <Outlet />
      </RootDocument>
    )
  }

  return (
    <RootDocument>
      <WorkspaceProvider>
        <AppShell>
          <Outlet />
        </AppShell>
      </WorkspaceProvider>
    </RootDocument>
  )
}

function RootDocument({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <HeadContent />
      </head>
      <body>
        {children}
        <Scripts />
      </body>
    </html>
  )
}
