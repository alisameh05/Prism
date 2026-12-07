import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import next from 'next'
import {
  buildAlertDetailHref,
  buildThreatsHref,
  buildTrafficHref,
  deriveOverviewViewState,
  parseOverviewSnapshot,
} from '../lib/prism/overview-service.ts'

const python = process.env.PRISM_TEST_PYTHON ?? 'python'
const repoRoot = new URL('../../', import.meta.url)

function runPython(script, env) {
  const result = spawnSync(python, ['-c', script], { cwd: repoRoot, env, encoding: 'utf8' })
  assert.equal(result.status, 0, result.stderr || result.stdout)
}

async function startBackend(t, origin, env) {
  const serve = `
import socket, sys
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
  const child = spawn(python, ['-c', serve], {
    cwd: repoRoot,
    env: { ...env, PRISM_ALLOWED_ORIGIN: origin },
    stdio: ['ignore', 'ignore', 'pipe'],
  })
  const closed = new Promise((resolve) => child.once('close', resolve))
  const stop = async () => {
    if (child.exitCode === null) {
      child.kill()
      await closed
    }
  }
  t.after(stop)

  const address = await new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', reject)
    let output = ''
    let boundAddress
    const timer = setTimeout(() => reject(new Error(`FastAPI did not start\n${output}`)), 15_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) boundAddress = bound[1]
      if (boundAddress && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolve(boundAddress)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      reject(new Error(`FastAPI exited with status ${code}\n${output}`))
    })
  })

  return { address, stop }
}

test('Overview exercises empty, loaded, filtered-empty, partial-failure and unavailable states through dashboard origin', { timeout: 90_000 }, async (t) => {
  const dir = await mkdtemp(join(tmpdir(), 'prism-overview-'))
  t.after(() => rm(dir, { recursive: true, force: true }))

  const env = {
    ...process.env,
    PRISM_DB_PATH: join(dir, 'test.sqlite3'),
    PRISM_BUNDLE_DIR: join(dir, 'bundle'),
    PRISM_SAMPLES_DIR: join(dir, 'samples'),
    PRISM_ALLOW_MOCKS: 'false',
  }
  delete env.PRISM_INSTALL_DIR

  // Build valid bundle with Logistic Regression + Decision Tree (ANN omitted so unavailable model state is real)
  // and matching held-out benchmark summary for Decision Tree.
  runPython(`
import json, os
from pathlib import Path
from backend.tests.test_bundle_and_readiness import (
    build_valid_bundle, default_decision_tree_arrays, update_benchmark_digest, write_valid_benchmark_evidence
)

bundle_dir = Path(os.environ['PRISM_BUNDLE_DIR'])
manifest = build_valid_bundle(bundle_dir, decision_tree=default_decision_tree_arrays(), ann=None)
evidence_path = write_valid_benchmark_evidence(bundle_dir, manifest)
artifact = json.loads(evidence_path.read_bytes())
artifact['held_out'] = {
    'decision_tree': {
        'dataset_revision': artifact['dataset_revision'],
        'split_id': artifact['split_id'],
        'sample_count': 12,
        'model_version': artifact['models']['decision_tree']['model_version'],
        'protocol': {
            'id': 'overview-origin-v1',
            'class_ids': [entry['class_id'] for entry in artifact['classes']],
            'averaging': {'precision': 'macro', 'recall': 'macro', 'f1': 'macro', 'macro_f1': 'macro', 'weighted_f1': 'weighted'},
            'undefined_class': 'zero',
        },
        'metrics': {
            'accuracy': 0.875, 'precision': 0.85, 'recall': 0.86, 'f1': 0.855,
            'macro_f1': 0.842, 'weighted_f1': 0.87, 'attack_false_positive_rate': 0.04, 'attack_false_negative_rate': 0.08,
        },
        'metric_reasons': {},
    }
}
evidence_path.write_text(json.dumps(artifact), encoding='utf-8')
update_benchmark_digest(bundle_dir)
`, env)

  let handler
  const dashboard = createServer((req, res) => handler(req, res))
  dashboard.listen(0, '127.0.0.1')
  await once(dashboard, 'listening')
  t.after(() => new Promise((resolve) => dashboard.close(resolve)))
  const { port } = dashboard.address()
  const origin = `http://127.0.0.1:${port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin

  const backend = await startBackend(t, origin, env)
  process.env.PRISM_BACKEND_URL = backend.address

  const app = next({ dev: true, webpack: true, hostname: '127.0.0.1', port })
  handler = app.getRequestHandler()
  t.after(() => app.close())
  await app.prepare()

  const pageRes = await fetch(`${origin}/`)
  assert.equal(pageRes.status, 200)
  assert.match(await pageRes.text(), /<h1[^>]*>Overview<\/h1>/)

  async function readOverview(query = '') {
    const response = await fetch(`${origin}/api/v1/overview${query}`, { cache: 'no-store' })
    assert.equal(response.headers.get('cache-control'), 'no-store')
    return { status: response.status, body: await response.json() }
  }

  // 1. Empty state with matching Decision Tree benchmark & unavailable ANN model
  const emptyRes = await readOverview('?selected_model_id=decision_tree')
  assert.equal(emptyRes.status, 200)
  const emptySnapshot = parseOverviewSnapshot(emptyRes.body)
  const emptyView = deriveOverviewViewState(emptySnapshot)
  assert.equal(emptyView.activityState, 'empty')
  assert.equal(emptyView.alertsState, 'empty')
  assert.equal(emptyView.readiness.service.state, 'ready')
  assert.equal(emptyView.readiness.storage.state, 'ready')
  assert.equal(emptyView.readiness.sampleTraffic.state, 'unavailable')
  assert.equal(emptyView.readiness.models.find((m) => m.model_id === 'ann')?.status, 'unavailable')
  assert.equal(emptyView.heldOutSummary?.metrics.macro_f1, 0.842)
  assert.equal(emptyView.heldOutSummary?.metrics.accuracy, 0.875)

  const annUnavailableRes = await readOverview('?selected_model_id=ann')
  const annView = deriveOverviewViewState(parseOverviewSnapshot(annUnavailableRes.body))
  assert.equal(annView.heldOutSummary, null)
  assert.equal(annView.benchmarkReason?.code, 'MODEL_UNAVAILABLE')

  // 2. Loaded state: seed 1 normal + 6 malicious records
  runPython(`
import json, os
from pathlib import Path
from backend.storage import connect_database, insert_prediction_records

db_path = Path(os.environ['PRISM_DB_PATH'])
with connect_database(db_path) as db:
    insert_prediction_records(
        db, request_id='req-normal-1', alert_id=None, analyzed_at='2026-12-07T10:00:00.000Z',
        model_id='decision_tree', model_revision='dt-1', provider='trained',
        classification='normal', class_id='normal', class_label='Normal',
        confidence=0.98, inference_time_ms=2.0, request_text='GET /health HTTP/1.1',
        parsed_metadata=json.dumps({'endpoint': '/health'}), mode='manual', run_id=None,
    )
    for i in range(6):
        insert_prediction_records(
            db, request_id=f'req-attack-{i}', alert_id=f'alert-attack-{i}',
            analyzed_at=f'2026-12-07T10:0{i + 1}:00.000Z',
            model_id='decision_tree', model_revision='dt-1', provider='trained',
            classification='malicious', class_id='sql_injection', class_label='SQL Injection',
            confidence=0.91, inference_time_ms=4.0, request_text='GET /search?q=1 HTTP/1.1',
            parsed_metadata=json.dumps({'endpoint': None if i == 5 else '/search'}), mode='manual', run_id=None,
        )
`, env)

  const loadedRes = await readOverview('?selected_model_id=decision_tree')
  assert.equal(loadedRes.status, 200)
  const loadedSnapshot = parseOverviewSnapshot(loadedRes.body)
  const loadedView = deriveOverviewViewState(loadedSnapshot)
  assert.equal(loadedView.activityState, 'loaded')
  assert.equal(loadedSnapshot.activity.data.total_predictions, 7)
  assert.equal(loadedSnapshot.activity.data.normal_predictions, 1)
  assert.equal(loadedSnapshot.activity.data.malicious_predictions, 6)
  assert.equal(loadedSnapshot.activity.data.mean_inference_sample_count, 7)
  assert.equal(loadedView.recentAlerts.length, 5)
  assert.equal(loadedView.recentAlerts[0].alert_id, 'alert-attack-5')
  assert.equal(buildAlertDetailHref(loadedView.recentAlerts[0].alert_id), '/threats/alerts/alert-attack-5')
  assert.match(buildTrafficHref(loadedSnapshot.activity.data.history_filter), /as_of_commit_seq=7/)
  assert.match(buildThreatsHref(loadedSnapshot.activity.data.categories[0].alert_filter), /category=sql_injection/)

  // 3. Filtered-empty state
  const filteredRes = await readOverview('?from_ts=2026-12-07T12:00:00.000Z&to_ts=2026-12-07T13:00:00.000Z&selected_model_id=decision_tree')
  const filteredView = deriveOverviewViewState(parseOverviewSnapshot(filteredRes.body))
  assert.equal(filteredView.activityState, 'filtered-empty')
  assert.equal(filteredView.alertsState, 'empty')
  assert.equal(filteredView.heldOutSummary?.metrics.macro_f1, 0.842)

  // 4. Partial failure: break alerts table while preserving activity, readiness, and benchmark
  runPython(`
import os
from pathlib import Path
from backend.storage import connect_database

with connect_database(Path(os.environ['PRISM_DB_PATH'])) as db:
    db.execute('ALTER TABLE alerts RENAME TO alerts_unavailable')
`, env)

  const partialRes = await readOverview('?selected_model_id=decision_tree')
  assert.equal(partialRes.status, 200)
  const partialView = deriveOverviewViewState(parseOverviewSnapshot(partialRes.body))
  assert.equal(partialView.activityState, 'loaded')
  assert.equal(partialView.alertsState, 'unavailable')
  assert.equal(partialView.readiness.service.state, 'ready')
  assert.equal(partialView.heldOutSummary?.metrics.macro_f1, 0.842)

  // 5. Stopped backend returns 502 BACKEND_UNREACHABLE
  await backend.stop()
  const downRes = await readOverview('?selected_model_id=decision_tree')
  assert.equal(downRes.status, 502)
  assert.equal(downRes.body.error.code, 'BACKEND_UNREACHABLE')
})
