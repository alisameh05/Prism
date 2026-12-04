import assert from 'node:assert/strict'
import { test } from 'node:test'
import { validateManualRequest } from '../lib/prism/manual-prediction.ts'

test('manual input applies the UTF-8 byte limit without trimming the submitted request', () => {
  assert.equal(validateManualRequest(' \t\r\n'), 'Enter a request before analysis.')
  assert.equal(validateManualRequest('\u0085\u001f'), 'Enter a request before analysis.')
  assert.equal(validateManualRequest('é'.repeat(32768)), null)
  assert.match(validateManualRequest('é'.repeat(32768) + ' '), /65,536/)
})

test('tracked submission sends exact text and immutable model identity in the same-origin body', async (t) => {
  const { submitManualPrediction } = await import('../lib/prism/manual-prediction.ts')
  const attempt = {
    operation_key: 'manual-operation-1',
    request_text: '  GET / HTTP/1.1\r\nHost: example.test\r\n\r\n',
    model_id: 'decision_tree',
    expected_model_version: 'tree-42',
    expected_source: 'trained',
  }
  const prediction = {
    model_id: 'decision_tree', model_version: 'tree-42', source: 'trained',
    class_id: 'normal', class_label: 'Normal', classification: 'normal', confidence: 0.9,
    inference_time_ms: 1.25,
    save_receipt: { operation_key: 'manual-operation-1', save_status: 'saved', request_id: 'req-1', alert_id: null },
  }
  const fetch = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/predictions')
    assert.equal(init.method, 'POST')
    assert.equal(init.headers['Content-Type'], 'application/json')
    assert.deepEqual(JSON.parse(init.body), attempt)
    return Response.json(prediction)
  })
  assert.deepEqual(await submitManualPrediction(attempt), { kind: 'prediction', prediction })
  assert.equal(fetch.mock.callCount(), 1)
})

test('recovery with the original key holds uncertain outcomes and recognizes verified retries', async (t) => {
  const { recoverManualPrediction } = await import('../lib/prism/manual-prediction.ts')
  const attempt = {
    operation_key: 'manual-operation-2', request_text: 'GET / HTTP/1.1',
    model_id: 'logistic_regression', expected_model_version: 'lr-1', expected_source: 'trained',
  }
  let state = 'uncertain'
  let eligible = true
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/operations/manual-operation-2')
    assert.equal(init.method, undefined)
    return Response.json({
      operation_key: attempt.operation_key, kind: 'prediction', state, retry_eligible: eligible, result: null,
    })
  })
  assert.equal((await recoverManualPrediction(attempt)).kind, 'blocked')
  state = 'interrupted'
  eligible = false
  assert.equal((await recoverManualPrediction(attempt)).kind, 'blocked')
  eligible = true
  assert.equal((await recoverManualPrediction(attempt)).kind, 'retry')
})

test('reload recovers the committed prediction and its original request and alert IDs', async (t) => {
  const { recoverManualPrediction, retainManualAttempt, readManualAttempt } = await import('../lib/prism/manual-prediction.ts')
  const stored = new Map()
  const storage = { setItem: (key, value) => stored.set(key, value), getItem: (key) => stored.get(key) ?? null }
  const attempt = {
    operation_key: 'manual-operation-3', request_text: 'GET /example HTTP/1.1\r\n\r\n ',
    model_id: 'ann', expected_model_version: 'ann-1', expected_source: 'trained',
  }
  retainManualAttempt(storage, attempt)
  const retained = readManualAttempt(storage)
  assert.deepEqual(retained, attempt)
  const prediction = {
    model_id: 'ann', model_version: 'ann-1', source: 'trained',
    class_id: 'fixture_class', class_label: 'Fixture class', classification: 'malicious', confidence: 0.8,
    inference_time_ms: 2,
    save_receipt: { operation_key: attempt.operation_key, save_status: 'saved', request_id: 'req-3', alert_id: 'alert-3' },
  }
  const fetch = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/operations/manual-operation-3')
    assert.equal(init.method, undefined)
    return Response.json({
      operation_key: retained.operation_key, kind: 'prediction', state: 'committed', retry_eligible: false,
      result: prediction,
    })
  })
  assert.deepEqual(await recoverManualPrediction(retained), { kind: 'committed', prediction })
  assert.equal(fetch.mock.callCount(), 1)
})

test('a known inference failure keeps the original operation eligible for a status check', async (t) => {
  const { submitManualPrediction } = await import('../lib/prism/manual-prediction.ts')
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    error: { code: 'PREDICTION_FAILED', message: 'Unexpected raw content from the server.' },
  }, { status: 500 }))
  assert.deepEqual(await submitManualPrediction({
    operation_key: 'manual-operation-4', request_text: 'GET / HTTP/1.1',
    model_id: 'ann', expected_model_version: 'ann-1', expected_source: 'trained',
  }), { kind: 'check', message: 'Prediction failed while evaluating the request.' })
})
