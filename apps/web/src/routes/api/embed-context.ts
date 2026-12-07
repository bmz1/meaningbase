import { createFileRoute } from '@tanstack/react-router'

import { backendUrl } from '~/server/backend'

/**
 * Fail-closed proxy for `/embed` bootstrap context.
 * Strictly forwards `X-Embed-Token` only — never attaches internal studio credentials.
 */
export const Route = createFileRoute('/api/embed-context')({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const embedToken = request.headers.get('X-Embed-Token')
        if (!embedToken) {
          return new Response(JSON.stringify({ detail: 'A customer embed token is required.' }), {
            status: 401,
            headers: { 'Content-Type': 'application/json' },
          })
        }

        const url = new URL(request.url)
        const versionId = url.searchParams.get('version_id')
        const upstreamUrl = new URL(`${backendUrl}/v1/embed/context`)
        if (versionId) {
          upstreamUrl.searchParams.set('version_id', versionId)
        }

        try {
          const upstream = await fetch(upstreamUrl, {
            method: 'GET',
            headers: {
              Accept: 'application/json',
              'X-Embed-Token': embedToken,
            },
            signal: AbortSignal.timeout(8000),
          })
          return new Response(await upstream.text(), {
            status: upstream.status,
            headers: {
              'Content-Type': upstream.headers.get('Content-Type') || 'application/json',
              'Cache-Control': 'no-store',
            },
          })
        } catch {
          return new Response(JSON.stringify({ detail: 'Embed context service is unavailable.' }), {
            status: 502,
            headers: { 'Content-Type': 'application/json' },
          })
        }
      },
    },
  },
})
