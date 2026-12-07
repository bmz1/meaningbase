export const backendUrl = process.env.BACKEND_URL || 'http://localhost:8000'

export function backendHeaders(headers?: HeadersInit): Headers {
  const requestHeaders = new Headers(headers)
  const credential = process.env.MEANINGBASE_STUDIO_API_TOKEN
  if (credential && !requestHeaders.has('Authorization') && !requestHeaders.has('X-Embed-Token')) {
    requestHeaders.set('Authorization', `Bearer ${credential}`)
  }
  return requestHeaders
}
