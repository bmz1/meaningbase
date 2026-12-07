import { createFileRoute } from '@tanstack/react-router'

import { backendHeaders, backendUrl } from '~/server/backend'

export const Route = createFileRoute('/api/chat')({
  server: {
    handlers: {
      POST: async ({ request }) => {
        const bodyText = await request.text()
        const headers: Record<string, string> = {
          'Content-Type': request.headers.get('Content-Type') || 'application/json',
          Accept: request.headers.get('Accept') || 'text/event-stream',
        }
        const embedToken = request.headers.get('X-Embed-Token')
        if (embedToken) {
          headers['X-Embed-Token'] = embedToken
        }
        const auth = request.headers.get('Authorization')
        if (auth?.toLowerCase().startsWith('bearer ')) {
          headers.Authorization = auth
        }
        const decisionModel = request.headers.get('X-Decision-Model')
        if (decisionModel) {
          headers['X-Decision-Model'] = decisionModel
        }
        const ontologyVersion = request.headers.get('X-Ontology-Version')
        if (ontologyVersion) {
          headers['X-Ontology-Version'] = ontologyVersion
        }

        let upstream: Response
        try {
          upstream = await fetch(`${backendUrl}/v1/chat/vercel`, {
            method: 'POST',
            headers: backendHeaders(headers),
            body: bodyText,
            signal: request.signal,
          })
        } catch (err) {
          return new Response(
            JSON.stringify({
              error: `meaningbase API unreachable at ${backendUrl}: ${err instanceof Error ? err.message : String(err)}`,
            }),
            {
              status: 502,
              headers: { 'Content-Type': 'application/json' },
            },
          )
        }

        if (!upstream.ok || !upstream.body) {
          const errText = await upstream.text().catch(() => 'Upstream Vercel AI stream failed')
          return new Response(errText, {
            status: upstream.status || 502,
            headers: {
              'Content-Type': upstream.headers.get('Content-Type') || 'application/json',
            },
          })
        }

        const outHeaders = new Headers({
          'Content-Type':
            upstream.headers.get('Content-Type') || 'text/event-stream; charset=utf-8',
          'Cache-Control': 'no-cache, no-transform',
          Connection: 'keep-alive',
        })
        const vercelStreamHeader = upstream.headers.get('x-vercel-ai-ui-message-stream')
        if (vercelStreamHeader) {
          outHeaders.set('x-vercel-ai-ui-message-stream', vercelStreamHeader)
        }

        return new Response(upstream.body, {
          status: upstream.status,
          headers: outHeaders,
        })
      },
    },
  },
})
