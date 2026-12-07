import { createFileRoute } from '@tanstack/react-router'

import { backendHeaders, backendUrl } from '~/server/backend'

const MAX_BODY_BYTES = 32_000

export const Route = createFileRoute('/api/chat-feedback')({
  server: {
    handlers: {
      POST: async ({ request }) => {
        const bodyText = await request.text()
        if (bodyText.length > MAX_BODY_BYTES) {
          return new Response(JSON.stringify({ detail: 'Feedback is too large.' }), {
            status: 413,
            headers: { 'Content-Type': 'application/json' },
          })
        }
        const headers: Record<string, string> = { 'Content-Type': 'application/json' }
        const embedToken = request.headers.get('X-Embed-Token')
        if (embedToken) headers['X-Embed-Token'] = embedToken
        const auth = request.headers.get('Authorization')
        if (auth?.toLowerCase().startsWith('bearer ')) headers.Authorization = auth

        try {
          const upstream = await fetch(`${backendUrl}/v1/chat/feedback`, {
            method: 'POST',
            headers: backendHeaders(headers),
            body: bodyText,
            signal: AbortSignal.timeout(8000),
          })
          return new Response(upstream.status === 204 ? null : await upstream.text(), {
            status: upstream.status,
            headers: { 'Content-Type': 'application/json' },
          })
        } catch {
          return new Response(JSON.stringify({ detail: 'Feedback could not be saved.' }), {
            status: 502,
            headers: { 'Content-Type': 'application/json' },
          })
        }
      },
    },
  },
})
