import { createFileRoute } from '@tanstack/react-router'

import { backendHeaders, backendUrl } from '~/server/backend'

export const Route = createFileRoute('/api/ask-stream')({
  server: {
    handlers: {
      POST: async ({ request }) => {
        const bodyText = await request.text()
        const headers: Record<string, string> = {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
        }
        const embedToken = request.headers.get('X-Embed-Token')
        if (embedToken) {
          headers['X-Embed-Token'] = embedToken
        }
        const auth = request.headers.get('Authorization')
        if (auth?.toLowerCase().startsWith('bearer ')) {
          headers.Authorization = auth
        }

        let upstream: Response
        try {
          upstream = await fetch(`${backendUrl}/v1/ask/stream`, {
            method: 'POST',
            headers: backendHeaders(headers),
            body: bodyText,
            signal: request.signal,
          })
        } catch {
          return new Response('The query service is unavailable.', { status: 502 })
        }

        if (!upstream.ok || !upstream.body) {
          const errText = await upstream.text().catch(() => 'Upstream stream failed')
          return new Response(errText, { status: upstream.status || 502 })
        }

        return new Response(upstream.body, {
          status: 200,
          headers: {
            'Content-Type': 'text/event-stream; charset=utf-8',
            'Cache-Control': 'no-cache, no-transform',
            Connection: 'keep-alive',
          },
        })
      },
    },
  },
})
