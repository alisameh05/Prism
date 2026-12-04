import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import next from 'next'

async function startBackend(t, origin) {
  const dir = await mkdtemp(join(tmpdir(), 'prism-csv-'))
  const env = {
    ...process.env,
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: join(dir, 'test.sqlite3'),
    PRISM_BUNDLE_DIR: join(dir, 'bundle'),
    PRISM_SAMPLES_DIR: join(dir, 'samples'),
    PRISM_ALLOW_MOCKS: 'true',
  }
  delete env.PRISM_INSTALL_DIR
  // Reserve the listener before configuring FastAPI's Host check with its port.
  const serve = `
import socket
import sys
from dataclasses import replace
import uvicorn
from backend.main import create_app, load_settings

with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    host, port = listener.getsockname()
    settings = replace(load_settings(), host=host, port=port)
    print(f'Prism API at http://{host}:{port}', file=sys.stderr, flush=True)
    app = create_app(settings)
    uvicorn.Server(uvicorn.Config(app, access_log=False, use_colors=False)).run(sockets=[listener])
`
  const child = spawn(process.env.PRISM_TEST_PYTHON ?? 'python', ['-c', serve], {
    cwd: new URL('../../', import.meta.url), env, stdio: ['ignore', 'ignore', 'pipe'],
  })
  const closed = new Promise((resolve) => child.once('close', resolve))
  t.after(async () => {
    child.kill()
    await closed
    await rm(dir, { recursive: true, force: true })
  })

  return new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', reject)
    let output = ''
    let address
    const timer = setTimeout(() => reject(new Error(`FastAPI did not start\n${output}`)), 15_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) address = bound[1]
      if (address && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolve(address)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      reject(new Error(`FastAPI exited with status ${code}\n${output}`))
    })
  })
}

const boundary = 'prism-csv-acceptance'

function multipart(csv) {
  return Buffer.concat([
    Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="batch.csv"\r\n\r\n`),
    csv,
    Buffer.from(`\r\n--${boundary}--\r\n`),
  ])
}

test('stages CSVs and enforces exact upload limits through the dashboard origin', { timeout: 90_000 }, async (t) => {
  let handler
  const dashboard = createServer((req, res) => handler(req, res))
  dashboard.listen(0, '127.0.0.1')
  await once(dashboard, 'listening')
  t.after(() => new Promise((resolve) => dashboard.close(resolve)))
  const { port } = dashboard.address()
  const origin = `http://127.0.0.1:${port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin
  process.env.PRISM_BACKEND_URL = await startBackend(t, origin)
  const app = next({ dev: true, webpack: true, hostname: '127.0.0.1', port })
  handler = app.getRequestHandler()
  t.after(() => app.close())
  await app.prepare()

  async function upload(content, { form = false, status = 200, error } = {}) {
    const response = await fetch(`${origin}/api/v1/bulk/validate`, {
      method: 'POST',
      headers: { Origin: origin, 'Content-Type': form ? `multipart/form-data; boundary=${boundary}` : 'text/csv' },
      body: content,
    })
    const result = await response.json()
    assert.equal(response.status, status, JSON.stringify(result))
    assert.equal(response.headers.get('cache-control'), 'no-store')
    if (error) assert.deepEqual(result, { error })
    else assert.ok(result.staging_id)
    return result
  }

  const invalid = (message) => ({ status: 422, error: { code: 'INVALID_INPUT', message } })
  const tooLarge = (message) => ({ status: 413, error: { code: 'PAYLOAD_TOO_LARGE', message } })
  const sample = Buffer.from('Full_HTTP_Request,Label\r\n"GET / HTTP/1.1\r\nHost: local.test",normal\r\n ,normal\r\nsecond,unknown\r\nthird,\r\n')
  const mixed = await upload(multipart(sample), { form: true })
  assert.deepEqual(mixed, {
    staging_id: mixed.staging_id,
    file_name: 'batch.csv',
    data_records: 4,
    usable_records: 3,
    rejected_records: 1,
    rejections: [{ record_number: 3, reason: 'blank_request' }],
    label_coverage: { eligible_count: 1, unrecognized_count: 1, absent_count: 1 },
  })
  await upload('request\n"unclosed', invalid('CSV contains invalid quoting.'))
  await upload('request\n \n', invalid('CSV contains no usable request records.'))

  const fileLimit = 5_242_880
  const prefix = 'raw_request,ignored\nGET / HTTP/1.1,'
  const exact = Buffer.from(prefix.padEnd(fileLimit, 'x'))
  const over = Buffer.concat([exact, Buffer.from('x')])
  for (const form of [false, true]) {
    const encode = form ? multipart : (csv) => csv
    assert.equal((await upload(encode(exact), { form })).usable_records, 1)
    await upload(encode(over), { form, ...tooLarge('CSV exceeds the 5 MiB limit.') })
  }

  const form = multipart(exact)
  const envelope = Buffer.concat([form, Buffer.alloc(5_308_416 - form.length, 'e')])
  await upload(envelope, { form: true })
  await upload(Buffer.concat([envelope, Buffer.from('e')]), {
    form: true, ...tooLarge('Multipart body exceeds the 5 MiB plus 64 KiB limit.'),
  })

  const records = `http_request\n"first\nline two"\n${'\n'.repeat(999)}`
  const counted = await upload(records)
  assert.equal(counted.data_records, 1000)
  assert.equal(counted.rejected_records, 999)
  assert.deepEqual(counted.rejections.at(-1), { record_number: 1001, reason: 'blank_request' })
  await upload(`${records}\n`, tooLarge('CSV exceeds the 1,000-data-record limit.'))

  const exactRequest = 'é'.repeat(32_768)
  const sized = await upload(`request\n${exactRequest}\n${exactRequest}x\n`)
  assert.equal(sized.usable_records, 1)
  assert.deepEqual(sized.rejections, [{ record_number: 3, reason: 'request_too_large' }])
})
