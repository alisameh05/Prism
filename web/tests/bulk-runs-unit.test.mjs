import assert from 'node:assert/strict'
import { test } from 'node:test'

function createSnapshot(overrides = {}) {
  return {
    run_id: 'run_bulk_1',
    mode: 'bulk',
    model_id: 'ann',
    model_version: 'mock-ann-v1',
    source: 'mock',
    bundle_id: 'mock-v1',
    input_source: { staging_id: 'stage-1', file_name: 'batch.csv' },
    state: 'starting',
    created_at: '2026-12-07T10:00:00.000Z',
    updated_at: '2026-12-07T10:00:00.000Z',
    finished_at: null,
    validation: {
      file_name: 'batch.csv',
      data_records: 2,
      usable_records: 2,
      rejected_records: 0,
      rejections: [],
      label_coverage: { eligible_count: 0, unrecognized_count: 0, absent_count: 2 },
    },
    counts: {
      data_records: 2,
      rejected_at_validation: 0,
      submitted_for_inference: 0,
      predicted: 0,
      failed_at_inference: 0,
      saved: 0,
      failed_at_save: 0,
    },
    observed: {
      verdict_counts: { normal: 0, malicious: 0 },
      category_counts: {},
      verdict_denominator: 0,
      complete: false,
    },
    evaluation: {
      eligible_for_evaluation: 0,
      coverage_denominator: 0,
      accuracy: null,
      macro_f1: null,
      included_class_ids: [],
      reference_support: [],
      complete: false,
      unavailable_reason: 'no_eligible_predictions',
    },
    progress_incomplete: false,
    failure_reason: null,
    items: {
      rows: [],
      matching_count: 2,
      page: 1,
      page_size: 50,
      total_pages: 1,
    },
    ...overrides,
  }
}

test('retains start binding in storage, submits exact payload, and recovers lost start via operation key', async (t) => {
  const {
    clearBulkBinding, readBulkBinding, recoverBulkStart, retainBulkBinding, startBulkRun,
  } = await import('../lib/prism/bulk-runs.ts')

  const stored = new Map()
  const storage = {
    getItem: (key) => stored.get(key) ?? null,
    setItem: (key, value) => stored.set(key, value),
    removeItem: (key) => stored.delete(key),
  }

  const start = {
    operation_key: 'bulk-start-key-1',
    staging_id: 'stage-1',
    model_id: 'ann',
    expected_model_version: 'mock-ann-v1',
    expected_source: 'mock',
  }
  retainBulkBinding(storage, { start })
  assert.deepEqual(readBulkBinding(storage), { start })

  const snapshot = createSnapshot()
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    if (init?.method === 'POST') {
      assert.equal(url, '/api/v1/runs/bulk')
      assert.equal(init.headers['Content-Type'], 'application/json')
      assert.deepEqual(JSON.parse(init.body), start)
      throw new TypeError('Connection dropped after commit')
    }
    assert.equal(url, '/api/v1/operations/bulk-start-key-1')
    return Response.json({
      operation_key: start.operation_key,
      kind: 'bulk_start',
      state: 'committed',
      retry_eligible: false,
      result: snapshot,
    })
  })

  assert.deepEqual((await startBulkRun(start)).kind, 'check')
  assert.deepEqual(await recoverBulkStart(start.operation_key), { kind: 'committed', snapshot })

  retainBulkBinding(storage, { runId: snapshot.run_id })
  assert.deepEqual(readBulkBinding(storage), { runId: snapshot.run_id })
  clearBulkBinding(storage)
  assert.equal(readBulkBinding(storage), null)
})

test('reads paginated bulk outcomes and maps expired stage and model mismatches explicitly', async (t) => {
  const { readBulkRun, recoverBulkStart, startBulkRun } = await import('../lib/prism/bulk-runs.ts')
  const start = {
    operation_key: 'bulk-start-key-2',
    staging_id: 'expired-stage',
    model_id: 'logistic_regression',
    expected_model_version: 'lr-1',
    expected_source: 'trained',
  }

  let mode = 'expired'
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url === '/api/v1/runs/bulk') {
      if (mode === 'expired') {
        return Response.json({ error: { code: 'RECORD_NOT_FOUND', message: 'Missing stage' } }, { status: 404 })
      }
      if (mode === 'mismatch') {
        return Response.json({ error: { code: 'MODEL_REVISION_MISMATCH', message: 'Mismatch' } }, { status: 409 })
      }
      return Response.json({ error: { code: 'STAGING_ALREADY_USED', message: 'Used' } }, { status: 409 })
    }
    if (url === '/api/v1/operations/bulk-start-key-2') {
      if (mode === 'uncertain') {
        return Response.json({
          operation_key: 'bulk-start-key-2',
          kind: 'bulk_start',
          state: 'uncertain',
          retry_eligible: false,
          result: null,
        })
      }
      if (mode === 'interrupted-blocked') {
        return Response.json({
          operation_key: 'bulk-start-key-2',
          kind: 'bulk_start',
          state: 'interrupted',
          retry_eligible: false,
          result: null,
        })
      }
      if (mode === 'failed-retryable') {
        return Response.json({
          operation_key: 'bulk-start-key-2',
          kind: 'bulk_start',
          state: 'failed_uncommitted',
          retry_eligible: true,
          result: null,
        })
      }
      return Response.json({ error: { code: 'RECORD_NOT_FOUND', message: 'Absent' } }, { status: 404 })
    }
    assert.equal(url, '/api/v1/runs/bulk/run_bulk_1?page=2&page_size=50')
    return Response.json(createSnapshot({
      state: 'completed',
      items: { rows: [], matching_count: 55, page: 2, page_size: 50, total_pages: 2 },
    }))
  })

  assert.equal((await startBulkRun(start)).kind, 'stage_expired')
  mode = 'mismatch'
  assert.deepEqual(await startBulkRun(start), {
    kind: 'rejected',
    refreshModel: true,
    message: 'The selected model revision, provider, or label map changed. Check model availability or revalidate the CSV.',
  })
  mode = 'used'
  assert.equal((await startBulkRun(start)).kind, 'stage_used')
  mode = 'uncertain'
  assert.equal((await recoverBulkStart(start.operation_key)).kind, 'blocked')
  mode = 'interrupted-blocked'
  assert.equal((await recoverBulkStart(start.operation_key)).kind, 'blocked')
  mode = 'failed-retryable'
  assert.equal((await recoverBulkStart(start.operation_key)).kind, 'not_found')
  mode = 'absent'
  assert.equal((await recoverBulkStart(start.operation_key)).kind, 'not_found')

  const paged = await readBulkRun('run_bulk_1', 2, 50)
  assert.equal(paged.kind, 'run')
  assert.equal(paged.snapshot.items.page, 2)
  assert.equal(paged.snapshot.items.total_pages, 2)
})

test('summarizes completed, partial, all-failed, interrupted, and zero-coverage evaluation explanations', async () => {
  const { describeBulkState, describeEvaluationZeroCoverage } = await import('../lib/prism/bulk-runs.ts')

  const allFailed = createSnapshot({
    state: 'failed',
    failure_reason: { code: 'PREDICTION_FAILED' },
    counts: {
      data_records: 2, rejected_at_validation: 0, submitted_for_inference: 2,
      predicted: 0, failed_at_inference: 2, saved: 0, failed_at_save: 0,
    },
    observed: { verdict_counts: { normal: 0, malicious: 0 }, category_counts: {}, verdict_denominator: 0, complete: true },
  })
  assert.equal(describeBulkState(allFailed).badgeStatus, 'error')
  assert.match(describeBulkState(allFailed).summary, /Every usable request failed inference/i)
  assert.match(describeEvaluationZeroCoverage(allFailed), /N\/A/)

  const unlabeled = createSnapshot({
    state: 'completed',
    counts: {
      data_records: 2, rejected_at_validation: 0, submitted_for_inference: 2,
      predicted: 2, failed_at_inference: 0, saved: 2, failed_at_save: 0,
    },
    observed: { verdict_counts: { normal: 1, malicious: 1 }, category_counts: { normal: 1, malicious: 1 }, verdict_denominator: 2, complete: true },
    evaluation: {
      eligible_for_evaluation: 0, coverage_denominator: 2, accuracy: null, macro_f1: null,
      included_class_ids: [], reference_support: [], complete: true, unavailable_reason: 'no_eligible_predictions',
    },
  })
  assert.equal(describeBulkState(unlabeled).badgeStatus, 'success')
  assert.match(describeEvaluationZeroCoverage(unlabeled), /No reference labels were supplied.*0 \/ 2.*N\/A/)

  const partial = createSnapshot({
    state: 'completed',
    validation: {
      file_name: 'batch.csv',
      data_records: 5,
      usable_records: 4,
      rejected_records: 1,
      rejections: [{ record_number: 3, reason: 'blank_request' }],
      label_coverage: { eligible_count: 3, unrecognized_count: 1, absent_count: 0 },
    },
    counts: {
      data_records: 5, rejected_at_validation: 1, submitted_for_inference: 4,
      predicted: 3, failed_at_inference: 1, saved: 2, failed_at_save: 1,
    },
  })
  assert.equal(describeBulkState(partial).badgeStatus, 'warning')
  assert.match(describeBulkState(partial).summary, /2 saved of 3 predicted/i)
})

