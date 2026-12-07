import { createMiddleware, createStart } from '@tanstack/react-start'

const selfHostedAccess = createMiddleware().server(async ({ request, next }) => {
  const credential = process.env.MEANINGBASE_STUDIO_API_TOKEN
  const operator = process.env.MEANINGBASE_STUDIO_USER
  const password = process.env.MEANINGBASE_STUDIO_PASSWORD
  if (!credential && !operator && !password) return next()
  if (
    !credential ||
    credential.length < 32 ||
    !operator ||
    operator.includes(':') ||
    !password ||
    password.length < 20
  ) {
    return new Response('Complete the self-hosted authentication settings on the server.', {
      status: 503,
    })
  }

  const { createHash, timingSafeEqual } = await import('node:crypto')
  const expected = `Basic ${Buffer.from(`${operator}:${password}`).toString('base64')}`
  const digest = (value: string) => createHash('sha256').update(value).digest()
  if (!timingSafeEqual(digest(request.headers.get('Authorization') ?? ''), digest(expected))) {
    return new Response('Sign in to meaningbase.', {
      status: 401,
      headers: {
        'WWW-Authenticate': 'Basic realm="meaningbase", charset="UTF-8"',
        'Cache-Control': 'no-store',
      },
    })
  }
  if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method)) {
    const site = request.headers.get('Sec-Fetch-Site')
    if (site && site !== 'same-origin') return new Response('Forbidden', { status: 403 })
  }
  return next()
})

export const startInstance = createStart(() => ({ requestMiddleware: [selfHostedAccess] }))
