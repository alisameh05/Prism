import assert from 'node:assert/strict'
import { createServer, request } from 'node:http'
import { test } from 'node:test'
import next from 'next'

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => resolve(`http://127.0.0.1:${server.address().port}`))
  })
}

function close(server) {
  return new Promise((resolve) => server.close(resolve))
}

function send(url, { method, headers, body } = {}) {
  return new Promise((resolve, reject) => {
    const client = request(url, { method, headers }, async (response) => {
      try {
        const chunks = []
        for await (const chunk of response) chunks.push(chunk)
        resolve({ status: response.statusCode, headers: response.headers, body: Buffer.concat(chunks) })
      } catch (error) {
        reject(error)
      }
    })
    client.on('error', reject)
    client.end(body)
  })
}

test('dashboard origin preserves upstream HTTP responses and guards access', async (t) => {
  const seen = []
  const attachment = Buffer.from([0, 13, 10, 128, 255])
  const upstream = createServer(async (req, res) => {
    const chunks = []
    for await (const chunk of req) chunks.push(chunk)
    seen.push({ method: req.method, url: req.url, headers: req.headers, body: Buffer.concat(chunks) })
    if (req.method === 'GET') {
      res.writeHead(200, {
        'Content-Type': 'application/octet-stream',
        'Content-Disposition': 'attachment; filename="results.bin"',
        'Content-Length': attachment.length,
        'Cache-Control': 'no-store',
      })
      res.end(attachment)
      return
    }
    res.writeHead(422, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
    res.end('{"error":{"code":"INVALID_INPUT","message":"Request input is invalid."}}')
  })
  process.env.PRISM_BACKEND_URL = await listen(upstream)
  t.after(async () => { if (upstream.listening) await close(upstream) })

  const dashboard = createServer((req, res) => handler(req, res))
  const origin = await listen(dashboard)
  process.env.PRISM_ALLOWED_ORIGIN = origin
  const address = new URL(origin)
  const app = next({ dev: true, webpack: true, hostname: address.hostname, port: Number(address.port) })
  const handler = app.getRequestHandler()
  t.after(async () => {
    await app.close()
    await close(dashboard)
  })
  await app.prepare()

  const path = '/api/v1/evidence/files/results/?tag=one%20two&tag=three'
  const download = await send(origin + path)
  assert.equal(download.status, 200)
  assert.equal(download.headers['content-type'], 'application/octet-stream')
  assert.equal(download.headers['content-disposition'], 'attachment; filename="results.bin"')
  assert.equal(download.headers['content-length'], String(attachment.length))
  assert.equal(download.headers['cache-control'], 'no-store')
  assert.deepEqual(download.body, attachment)
  const target = new URL(seen[0].url, origin)
  assert.equal(target.pathname, '/api/v1/evidence/files/results/')
  assert.deepEqual(target.searchParams.getAll('tag'), ['one two', 'three'])
  assert.equal(seen[0].headers.host, new URL(process.env.PRISM_BACKEND_URL).host)

  const mutation = origin + '/api/v1/predictions'
  const body = Buffer.from('{"request_text":"Example café"}')
  const rejectedHost = await send(mutation, { method: 'POST', headers: { Host: 'example.test', Origin: 'http://example.test' } })
  assert.equal(rejectedHost.status, 400)
  assert.equal(JSON.parse(rejectedHost.body).error.code, 'INVALID_HOST')
  const rejectedOrigin = await send(mutation, { method: 'POST', headers: { Origin: 'http://example.test' } })
  assert.equal(rejectedOrigin.status, 403)
  assert.equal(JSON.parse(rejectedOrigin.body).error.code, 'ORIGIN_FORBIDDEN')
  assert.equal(seen.length, 1)

  const admitted = await send(mutation, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json', 'Content-Length': body.length },
    body,
  })
  assert.equal(admitted.status, 422)
  assert.equal(admitted.headers['cache-control'], 'no-store')
  assert.deepEqual(JSON.parse(admitted.body), { error: { code: 'INVALID_INPUT', message: 'Request input is invalid.' } })
  assert.equal(seen[1].method, 'POST')
  assert.equal(seen[1].headers.origin, origin)
  assert.equal(seen[1].headers['content-type'], 'application/json')
  assert.deepEqual(seen[1].body, body)

  const unavailable = origin + '/api/v1/models'
  await close(upstream)
  const failed = await send(unavailable)
  assert.equal(failed.status, 502)
  assert.equal(failed.headers['cache-control'], 'no-store')
  assert.equal(JSON.parse(failed.body).error.code, 'BACKEND_UNREACHABLE')
})
