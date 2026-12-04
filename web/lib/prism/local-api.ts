import { request as httpRequest } from 'node:http'
import type { NextApiRequest, NextApiResponse } from 'next'

const defaultOrigin = 'http://127.0.0.1:3000'
const defaultBackend = 'http://127.0.0.1:8000'
const mutationMethods = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])
const requestHeaders = [
  'accept', 'content-encoding', 'content-length', 'content-type', 'origin', 'range',
  'if-range', 'if-none-match', 'if-modified-since',
]
const hopByHopHeaders = [
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'proxy-connection', 'te', 'trailer', 'transfer-encoding', 'upgrade',
]

function localOrigin(value: string, protocols: readonly string[]) {
  const url = new URL(value)
  const loopback = url.hostname === 'localhost' || url.hostname === '[::1]' || /^127(?:\.\d{1,3}){3}$/.test(url.hostname)
  if (!loopback || !protocols.includes(url.protocol) || url.username || url.password || url.pathname !== '/' || url.search || url.hash) {
    throw new Error('Expected a loopback origin.')
  }
  return url
}

function apiError(status: number, code: string, message: string) {
  return Response.json({ error: { code, message } }, {
    status,
    headers: { 'Cache-Control': 'no-store' },
  })
}

export function guardDashboardRequest(request: Request) {
  let origin: URL
  try {
    origin = localOrigin(process.env.PRISM_ALLOWED_ORIGIN ?? defaultOrigin, ['http:', 'https:'])
  } catch {
    return apiError(503, 'DASHBOARD_ORIGIN_INVALID', 'Configure PRISM_ALLOWED_ORIGIN as the local dashboard origin.')
  }
  if (request.headers.get('host')?.toLowerCase() !== origin.host) {
    return apiError(400, 'INVALID_HOST', 'Host header is not allowed.')
  }
  const suppliedOrigin = request.headers.get('origin')
  if (mutationMethods.has(request.method) && suppliedOrigin !== null && suppliedOrigin !== origin.origin) {
    return apiError(403, 'ORIGIN_FORBIDDEN', 'Request origin is not allowed.')
  }
}

export async function forwardLocalApi(request: NextApiRequest, response: NextApiResponse) {
  response.setHeader('Cache-Control', 'no-store')
  if (request.headersDistinct.host?.length !== 1) {
    response.status(400).json({ error: { code: 'INVALID_HOST', message: 'Host header is not allowed.' } })
    return
  }
  let backend: URL
  try {
    backend = localOrigin(process.env.PRISM_BACKEND_URL ?? defaultBackend, ['http:'])
  } catch {
    response.status(503).json({ error: { code: 'BACKEND_URL_INVALID', message: 'Configure PRISM_BACKEND_URL as the loopback API origin.' } })
    return
  }

  const port = backend.port || '80'
  const headers: Record<string, string | string[]> = { host: `${backend.hostname}:${port}` }
  const connection = connectionHeaders(request.headers.connection)
  for (const name of requestHeaders) {
    const value = request.headers[name]
    if (value !== undefined && !connection.includes(name)) headers[name] = value
  }

  try {
    // Stream through Node's HTTP interfaces to preserve attachment bytes and headers.
    await new Promise<void>((resolve, reject) => {
      const upstream = httpRequest({
        hostname: backend.hostname === 'localhost' ? '127.0.0.1' : backend.hostname.replace(/^\[|\]$/g, ''),
        port,
        path: request.url,
        method: request.method,
        headers,
      }, (result) => {
        const connection = connectionHeaders(result.headers.connection)
        for (const [name, values] of Object.entries(result.headersDistinct)) {
          if (values && !hopByHopHeaders.includes(name) && !connection.includes(name)) {
            response.setHeader(name, values)
          }
        }
        response.statusCode = result.statusCode ?? 502
        result.once('error', (error) => {
          response.destroy()
          reject(error)
        })
        result.pipe(response)
      })
      upstream.once('error', reject)
      upstream.setTimeout(30_000, () => upstream.destroy())
      upstream.once('close', () => {
        request.unpipe(upstream)
        request.resume()
      })
      response.once('finish', resolve)
      response.once('close', () => {
        if (!response.writableFinished) upstream.destroy()
      })
      request.once('error', (error) => upstream.destroy(error))
      request.pipe(upstream)
    })
  } catch {
    if (!response.headersSent && !response.destroyed) {
      response.status(502).json({ error: { code: 'BACKEND_UNREACHABLE', message: 'Start or restart the local Prism API, then try again.' } })
    }
  }
}

function connectionHeaders(value: string | undefined) {
  return value?.toLowerCase().split(',').map((name) => name.trim()) ?? []
}
