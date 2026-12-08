import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import ts from 'typescript'

const webRoot = new URL('../', import.meta.url)

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('@/')) {
      const target = new URL(specifier.slice(2), webRoot)
      for (const ext of ['', '.tsx', '.ts', '.js', '.mjs']) {
        const candidate = ext ? new URL(`${target.href}${ext}`) : target
        try {
          readFileSync(candidate)
          return { shortCircuit: true, url: candidate.href }
        } catch {
          // continue checking candidate extensions
        }
      }
    }
    if (specifier === 'next/link') {
      return { shortCircuit: true, url: new URL('next-link-stub', webRoot).href }
    }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    if (url.endsWith('/next-link-stub')) {
      return {
        shortCircuit: true,
        format: 'module',
        source: `import React from 'react'; export default function Link({ href, children, ...props }) { return React.createElement('a', { href: typeof href === 'string' ? href : String(href), ...props }, children); }`,
      }
    }
    if (url.endsWith('.tsx')) {
      const source = readFileSync(fileURLToPath(url), 'utf8')
      const { outputText } = ts.transpileModule(source, {
        fileName: fileURLToPath(url),
        compilerOptions: {
          module: ts.ModuleKind.ESNext,
          target: ts.ScriptTarget.ES2022,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
      })
      return { shortCircuit: true, format: 'module', source: outputText }
    }
    return nextLoad(url, context)
  },
})

const { PredictionPanel } = await import(
  pathToFileURL(fileURLToPath(new URL('../components/prism/manual-analysis.tsx', import.meta.url))).href
)
const { BulkResults } = await import(
  pathToFileURL(fileURLToPath(new URL('../components/prism/bulk-results.tsx', import.meta.url))).href
)

test('Manual PredictionPanel links saved requests and alerts to dashboard detail routes', () => {
  const html = renderToStaticMarkup(
    React.createElement(PredictionPanel, {
      previous: false,
      prediction: {
        model_id: 'decision_tree',
        model_version: 'sha256:9728',
        source: 'trained',
        class_id: 'sql_injection',
        class_label: 'SQL Injection',
        classification: 'malicious',
        confidence: 0.92,
        inference_time_ms: 0.45,
        save_receipt: {
          operation_key: 'op-key-1234',
          save_status: 'saved',
          request_id: 'req-saved-1',
          alert_id: 'alert-saved-1',
        },
      },
    }),
  )
  assert.match(html, /href="\/traffic\/requests\/req-saved-1"/)
  assert.match(html, /href="\/threats\/alerts\/alert-saved-1"/)
  assert.doesNotMatch(html, /\/api\/v1\/requests\//)
  assert.doesNotMatch(html, /\/api\/v1\/alerts\//)
})

test('BulkResults links row records to dashboard detail routes and run-scoped history', () => {
  const html = renderToStaticMarkup(
    React.createElement(BulkResults, {
      paging: false,
      pageError: '',
      onPageChange: () => {},
      onRetryPage: () => {},
      run: {
        run_id: 'run-bulk-9',
        mode: 'bulk',
        model_id: 'logistic_regression',
        model_version: 'sha256:9a1c',
        source: 'trained',
        bundle_id: 'prism-wamm-v1',
        input_source: { staging_id: 'stage-9', file_name: 'demo_bulk.csv' },
        state: 'completed',
        created_at: '2026-12-08T00:00:00Z',
        updated_at: '2026-12-08T00:00:02Z',
        finished_at: '2026-12-08T00:00:02Z',
        validation: {
          file_name: 'demo_bulk.csv',
          data_records: 1,
          usable_records: 1,
          rejected_records: 0,
          rejections: [],
          label_coverage: { eligible_count: 1, unrecognized_count: 0, absent_count: 0 },
        },
        counts: {
          data_records: 1,
          rejected_at_validation: 0,
          submitted_for_inference: 1,
          predicted: 1,
          failed_at_inference: 0,
          saved: 1,
          failed_at_save: 0,
        },
        observed: {
          verdict_counts: { normal: 0, malicious: 1 },
          category_counts: { sql_injection: 1 },
          verdict_denominator: 1,
          complete: true,
        },
        evaluation: {
          eligible_for_evaluation: 1,
          coverage_denominator: 1,
          accuracy: 1,
          macro_f1: 1,
          included_class_ids: ['sql_injection'],
          reference_support: [{ class_id: 'sql_injection', support: 1 }],
          complete: true,
          unavailable_reason: null,
        },
        progress_incomplete: false,
        failure_reason: null,
        items: {
          matching_count: 1,
          page: 1,
          page_size: 50,
          total_pages: 1,
          rows: [
            {
              run_item_id: 'item-1',
              record_number: 2,
              validation_state: 'valid',
              validation_reason: null,
              inference_state: 'predicted',
              inference_reason: null,
              save_state: 'saved',
              save_reason: null,
              request_id: 'req-row-2',
              alert_id: 'alert-row-2',
              reference_label: 'sql_injection',
              reference_class_id: 'sql_injection',
              evaluation_eligible: true,
              evaluation_exclusion_reason: null,
              prediction: {
                class_id: 'sql_injection',
                class_label: 'SQL Injection',
                classification: 'malicious',
                confidence: 0.91,
                inference_time_ms: 1.1,
              },
            },
          ],
        },
      },
    }),
  )
  assert.match(html, /href="\/traffic\/requests\/req-row-2\?fromRun=run-bulk-9"/)
  assert.match(html, /href="\/threats\/alerts\/alert-row-2"/)
  assert.match(html, /href="\/traffic\?view=history&amp;run_id=run-bulk-9&amp;mode=bulk"/)
  assert.doesNotMatch(html, /\/api\/v1\/requests\//)
  assert.doesNotMatch(html, /\/api\/v1\/alerts\//)
})
