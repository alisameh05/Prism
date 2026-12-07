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
  const dir = await mkdtemp(join(tmpdir(), 'prism-bulk-run-'))
  const env = {
    ...process.env,
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: join(dir, 'test.sqlite3'),
    PRISM_BUNDLE_DIR: join(dir, 'bundle'),
    PRISM_SAMPLES_DIR: join(dir, 'samples'),
    PRISM_ALLOW_MOCKS: 'true',
  }
  delete env.PRISM_INSTALL_DIR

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

test('runs, recovers, pages, and scopes history for bulk batches through the dashboard origin', { timeout: 90_000 }, async (t) => {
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

  const rows = ['Full_HTTP_Request,Label', ' ,normal']
  for (let i = 0; i < 54; i += 1) {
    if (i % 3 === 0) rows.push(`GET /ok/${i} HTTP/1.1,normal`)
    else if (i % 3 === 1) rows.push(`GET /attack/${i}?id=' OR 1=1 HTTP/1.1,malicious`)
    else rows.push(`GET /extra/${i} HTTP/1.1,${i % 2 === 0 ? '' : 'unknown-label'}`)
  }

  const stageRes = await fetch(`${origin}/api/v1/bulk/validate`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'text/csv' },
    body: `${rows.join('\n')}\n`,
  })
  assert.equal(stageRes.status, 200)
  const stage = await stageRes.json()
  assert.equal(stage.data_records, 55)
  assert.equal(stage.usable_records, 54)
  assert.equal(stage.rejected_records, 1)

  const startBody = {
    operation_key: 'bulk-e2e-start-1',
    staging_id: stage.staging_id,
    model_id: 'ann',
    expected_model_version: 'mock-ann-v1',
    expected_source: 'mock',
  }
  const startRes = await fetch(`${origin}/api/v1/runs/bulk`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify(startBody),
  })
  assert.equal(startRes.status, 201)
  const started = await startRes.json()

  // Recover via original operation key as if Start response had been dropped.
  const recoveryRes = await fetch(`${origin}/api/v1/operations/${startBody.operation_key}`)
  assert.equal(recoveryRes.status, 200)
  const recovered = await recoveryRes.json()
  assert.equal(recovered.kind, 'bulk_start')
  assert.equal(recovered.state, 'committed')
  assert.equal(recovered.result.run_id, started.run_id)

  // Poll until completed.
  let settled = recovered.result
  const deadline = Date.now() + 15_000
  while (settled.state === 'starting' || settled.state === 'running') {
    assert.ok(Date.now() < deadline, 'Bulk batch did not complete in time')
    await new Promise((resolve) => setTimeout(resolve, 100))
    const pollRes = await fetch(`${origin}/api/v1/runs/bulk/${settled.run_id}?page=1&page_size=50`)
    assert.equal(pollRes.status, 200)
    settled = await pollRes.json()
  }

  assert.equal(settled.state, 'completed')
  assert.deepEqual(settled.counts, {
    data_records: 55,
    rejected_at_validation: 1,
    submitted_for_inference: 54,
    predicted: 54,
    failed_at_inference: 0,
    saved: 54,
    failed_at_save: 0,
  })
  assert.equal(settled.observed.verdict_denominator, 54)
  assert.equal(settled.evaluation.eligible_for_evaluation, 36)
  assert.equal(settled.evaluation.coverage_denominator, 54)
  assert.notEqual(settled.evaluation.accuracy, null)
  assert.notEqual(settled.evaluation.macro_f1, null)

  // Page 2 remains readable after stage cleanup with preserved record numbers and saved links.
  const pageTwoRes = await fetch(`${origin}/api/v1/runs/bulk/${settled.run_id}?page=2&page_size=50`)
  assert.equal(pageTwoRes.status, 200)
  const pageTwo = await pageTwoRes.json()
  assert.equal(pageTwo.items.page, 2)
  assert.equal(pageTwo.items.total_pages, 2)
  assert.deepEqual(pageTwo.items.rows.map((row) => row.record_number), [52, 53, 54, 55, 56])
  const linkedRow = pageTwo.items.rows[0]
  assert.ok(linkedRow.request_id)

  const detailRes = await fetch(`${origin}/api/v1/requests/${linkedRow.request_id}`)
  assert.equal(detailRes.status, 200)
  const detail = await detailRes.json()
  assert.equal(detail.summary.run_id, settled.run_id)
  assert.equal(detail.summary.mode, 'bulk')

  // Scoped Request History query and page route reflect the bulk batch.
  const historyRes = await fetch(`${origin}/api/v1/requests/query`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ run_id: settled.run_id, mode: 'bulk', page: 1 }),
  })
  assert.equal(historyRes.status, 200)
  const history = await historyRes.json()
  assert.equal(history.matching_count, 54)

  const trafficPageRes = await fetch(`${origin}/traffic?view=history&run_id=${encodeURIComponent(settled.run_id)}&mode=bulk`)
  assert.equal(trafficPageRes.status, 200)
  const trafficHtml = await trafficPageRes.text()
  assert.match(trafficHtml, /Bulk batch/)
  assert.ok(trafficHtml.includes(settled.run_id))

  // Expired/missing stage returns 404, requiring revalidation to a new stage and fresh key.
  const expiredStart = await fetch(`${origin}/api/v1/runs/bulk`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...startBody, operation_key: 'bulk-e2e-expired-1', staging_id: 'expired-stage-id' }),
  })
  assert.equal(expiredStart.status, 404)

  const unlabeledStageRes = await fetch(`${origin}/api/v1/bulk/validate`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'text/csv' },
    body: 'request\nGET /first HTTP/1.1\nGET /second HTTP/1.1\n',
  })
  assert.equal(unlabeledStageRes.status, 200)
  const unlabeledStage = await unlabeledStageRes.json()
  const unlabeledStart = await fetch(`${origin}/api/v1/runs/bulk`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...startBody,
      operation_key: 'bulk-e2e-unlabeled-1',
      staging_id: unlabeledStage.staging_id,
    }),
  })
  assert.equal(unlabeledStart.status, 201)
  let unlabeledRun = await unlabeledStart.json()
  while (unlabeledRun.state === 'starting' || unlabeledRun.state === 'running') {
    await new Promise((resolve) => setTimeout(resolve, 100))
    const poll = await fetch(`${origin}/api/v1/runs/bulk/${unlabeledRun.run_id}`)
    unlabeledRun = await poll.json()
  }
  assert.equal(unlabeledRun.state, 'completed')
  assert.equal(unlabeledRun.observed.verdict_denominator, 2)
  assert.equal(unlabeledRun.evaluation.eligible_for_evaluation, 0)
  assert.equal(unlabeledRun.evaluation.accuracy, null)
  assert.equal(unlabeledRun.evaluation.macro_f1, null)
  assert.equal(unlabeledRun.evaluation.unavailable_reason, 'no_eligible_predictions')
})
