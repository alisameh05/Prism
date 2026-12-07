import Link from 'next/link'
import { AlertCircle, ChevronLeft, ChevronRight } from 'lucide-react'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle, PrismTable } from '@/components/prism/shared-ui'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { describeBulkState, describeEvaluationZeroCoverage, type BulkItem, type BulkRunSnapshot } from '@/lib/prism/bulk-runs'
import { modelFamilies } from '@/lib/prism/model-discovery'

const validationReasons = {
  blank_request: 'Blank request',
  request_too_large: 'Request exceeds 65,536 UTF-8 bytes',
} as const

function formatShare(count: number, denominator: number) {
  return denominator > 0 ? `${((count / denominator) * 100).toFixed(1)}%` : 'N/A'
}

function formatOutcome(item: BulkItem) {
  if (item.validation_state === 'rejected') {
    const reason = item.validation_reason ? validationReasons[item.validation_reason] : 'Rejected'
    return { label: 'Rejected at validation', detail: reason }
  }
  if (item.inference_state === 'pending') {
    return { label: 'Pending', detail: 'Awaiting inference' }
  }
  if (item.inference_state === 'failed') {
    return { label: 'Inference failed', detail: item.inference_reason === 'prediction_failed' ? 'Prediction failed' : 'Failed' }
  }
  return { label: 'Predicted', detail: null }
}

function formatEvaluationStatus(item: BulkItem) {
  if (item.validation_state === 'rejected') return 'Excluded (rejected)'
  if (item.evaluation_eligible) {
    return item.reference_class_id ? `Eligible (${item.reference_class_id})` : 'Eligible'
  }
  if (item.evaluation_exclusion_reason === 'unrecognized_reference_label') return 'Unrecognized label'
  return 'Absent label'
}

export function BulkResults({
  run,
  paging,
  pageError,
  onPageChange,
  onRetryPage,
}: {
  run: BulkRunSnapshot
  paging: boolean
  pageError: string
  onPageChange: (page: number) => void
  onRetryPage: () => void
}) {
  const stateInfo = describeBulkState(run)
  const modelLabel = modelFamilies.find((family) => family.id === run.model_id)?.label ?? run.model_id
  const settledUsable = run.counts.predicted + run.counts.failed_at_inference
  const progressPercent = run.validation.usable_records > 0
    ? Math.min(100, (100 * settledUsable) / run.validation.usable_records)
    : 0
  const categories = Object.entries(run.observed.category_counts).sort(
    ([leftId, leftCount], [rightId, rightCount]) => rightCount - leftCount || leftId.localeCompare(rightId),
  )
  const { evaluation, observed } = run
  const isPartialSubset = evaluation.eligible_for_evaluation > 0 && evaluation.eligible_for_evaluation < evaluation.coverage_denominator
  const hasZeroSupportClass = evaluation.reference_support.some((entry) => entry.support === 0)

  return (
    <div className="lab-bulk-results">
      <PrismCard>
        <PrismCardHeader>
          <div className="lab-card-title-row">
            <PrismCardTitle>Batch execution</PrismCardTitle>
            <StatusIndicator status={stateInfo.badgeStatus} label={stateInfo.label} />
          </div>
        </PrismCardHeader>
        <PrismCardContent>
          <p className="lab-description">
            Run <code>{run.run_id}</code> · {modelLabel} · {run.source === 'trained' ? 'Trained model' : 'Development mock'} · Revision <code>{run.model_version}</code> · Bundle <code>{run.bundle_id}</code> · File <strong>{run.input_source.file_name}</strong>
          </p>
          <p className="lab-status-message" role="status">{stateInfo.summary}</p>
          {run.progress_incomplete && (
            <p className="lab-inline-error" role="status">
              <AlertCircle aria-hidden="true" />
              <span>Incomplete progress: claimed or pending rows did not confirm an outcome. Counts and evaluation reflect confirmed results only.</span>
            </p>
          )}
          <div className="lab-progress-meta">
            <span>Usable request progress</span>
            <strong>{settledUsable} / {run.validation.usable_records}</strong>
          </div>
          <div
            className="lab-progress-track"
            role="progressbar"
            aria-label="Bulk analysis progress"
            aria-valuemin={0}
            aria-valuemax={run.validation.usable_records}
            aria-valuenow={settledUsable}
          >
            <span style={{ width: `${progressPercent}%` }} />
          </div>
          <dl className="lab-bulk-metrics lab-bulk-counts">
            <div><dt>Data records</dt><dd>{run.counts.data_records}</dd></div>
            <div><dt>Rejected at validation</dt><dd>{run.counts.rejected_at_validation}</dd></div>
            <div><dt>Submitted for inference</dt><dd>{run.counts.submitted_for_inference}</dd></div>
            <div><dt>Predicted</dt><dd>{run.counts.predicted}</dd></div>
            <div><dt>Failed at inference</dt><dd>{run.counts.failed_at_inference}</dd></div>
            <div><dt>Saved</dt><dd>{run.counts.saved}</dd></div>
            <div><dt>Failed at save</dt><dd>{run.counts.failed_at_save}</dd></div>
          </dl>
          <p className="lab-format-hint">
            Data records = usable ({run.validation.usable_records}) + rejected at validation ({run.counts.rejected_at_validation}). Confirmed predictions ({run.counts.predicted}) = saved ({run.counts.saved}) + failed at save ({run.counts.failed_at_save}).
          </p>
          <div className="lab-control-row">
            <Link className="lab-button" href={`/traffic?view=history&run_id=${encodeURIComponent(run.run_id)}&mode=bulk`}>
              View saved batch requests
            </Link>
          </div>
        </PrismCardContent>
      </PrismCard>

      <div className="prism-grid">
        <PrismCard>
          <PrismCardHeader>
            <div className="lab-card-title-row">
              <PrismCardTitle>Observed batch predictions</PrismCardTitle>
              {!observed.complete && <StatusIndicator status="processing" label="In progress" />}
            </div>
          </PrismCardHeader>
          <PrismCardContent>
            <p className="lab-description">
              Denominator: <strong>{observed.verdict_denominator}</strong> confirmed {observed.verdict_denominator === 1 ? 'prediction' : 'predictions'}.
              {!observed.complete && ' Totals reflect confirmed predictions so far.'}
              {run.counts.failed_at_save > 0 && ` Includes ${run.counts.failed_at_save} confirmed ${run.counts.failed_at_save === 1 ? 'prediction' : 'predictions'} whose save failed.`}
            </p>
            <dl className="lab-bulk-metrics">
              <div>
                <dt>Legitimate</dt>
                <dd>{observed.verdict_counts.normal} ({formatShare(observed.verdict_counts.normal, observed.verdict_denominator)})</dd>
              </div>
              <div>
                <dt>Malicious</dt>
                <dd>{observed.verdict_counts.malicious} ({formatShare(observed.verdict_counts.malicious, observed.verdict_denominator)})</dd>
              </div>
              <div>
                <dt>Predicted denominator</dt>
                <dd>{observed.verdict_denominator}</dd>
              </div>
            </dl>
            {categories.length > 0 ? (
              <div className="prism-table-wrap lab-table-wrap">
                <PrismTable className="lab-bulk-table">
                  <caption>Observed predicted categories out of {observed.verdict_denominator} confirmed predictions</caption>
                  <thead>
                    <tr><th scope="col">Predicted class</th><th scope="col" className="numeric">Count</th><th scope="col" className="numeric">Share</th></tr>
                  </thead>
                  <tbody>
                    {categories.map(([classId, count]) => (
                      <tr key={classId}>
                        <td><code>{classId}</code></td>
                        <td className="numeric">{count}</td>
                        <td className="numeric">{formatShare(count, observed.verdict_denominator)}</td>
                      </tr>
                    ))}
                  </tbody>
                </PrismTable>
              </div>
            ) : (
              <p className="lab-status-message">No confirmed predictions to aggregate yet.</p>
            )}
          </PrismCardContent>
        </PrismCard>

        <PrismCard>
          <PrismCardHeader>
            <div className="lab-card-title-row">
              <PrismCardTitle>Evaluation on reference-labeled rows</PrismCardTitle>
              {isPartialSubset && <StatusIndicator status="information" label="Labeled subset" />}
            </div>
          </PrismCardHeader>
          <PrismCardContent>
            <p className="lab-description">
              Labeled coverage: <strong>{evaluation.eligible_for_evaluation} / {evaluation.coverage_denominator}</strong> confirmed predictions.
              {!evaluation.complete && ' Covers confirmed predictions so far.'}
            </p>
            {evaluation.eligible_for_evaluation === 0 ? (
              <>
                <p className="lab-status-message"><strong>No valid reference labels for evaluation.</strong></p>
                <dl className="lab-bulk-metrics">
                  <div><dt>Accuracy</dt><dd>N/A</dd></div>
                  <div><dt>Macro F1</dt><dd>N/A</dd></div>
                  <div><dt>Labeled coverage</dt><dd>0 / {evaluation.coverage_denominator}</dd></div>
                </dl>
                <p className="lab-format-hint">{describeEvaluationZeroCoverage(run)}</p>
              </>
            ) : (
              <>
                <dl className="lab-bulk-metrics">
                  <div>
                    <dt>{isPartialSubset ? 'Labeled subset accuracy' : 'Accuracy'}</dt>
                    <dd>{evaluation.accuracy !== null ? `${(evaluation.accuracy * 100).toFixed(1)}%` : 'N/A'}</dd>
                  </div>
                  <div>
                    <dt>{isPartialSubset ? 'Labeled subset macro F1' : 'Macro F1'}</dt>
                    <dd>{evaluation.macro_f1 !== null ? evaluation.macro_f1.toFixed(3) : 'N/A'}</dd>
                  </div>
                  <div>
                    <dt>Labeled coverage</dt>
                    <dd>{evaluation.eligible_for_evaluation} / {evaluation.coverage_denominator}</dd>
                  </div>
                </dl>
                {evaluation.unavailable_reason === 'class_order_unavailable' ? (
                  <p className="lab-format-hint">
                    Included classes and per-class reference support are unavailable (N/A) because the label-map order was not retained for this legacy multiclass batch.
                  </p>
                ) : (
                  <>
                    <p className="lab-stage-identity">
                      Included classes ({evaluation.included_class_ids.length}):{' '}
                      {evaluation.included_class_ids.map((classId, index) => (
                        <span key={classId}>{index > 0 ? ', ' : ''}<code>{classId}</code></span>
                      ))}
                    </p>
                    <div className="prism-table-wrap lab-table-wrap">
                      <PrismTable className="lab-bulk-table">
                        <caption>Per-class reference support for evaluated rows</caption>
                        <thead>
                          <tr><th scope="col">Reference class</th><th scope="col" className="numeric">Support</th></tr>
                        </thead>
                        <tbody>
                          {evaluation.reference_support.map((entry) => (
                            <tr key={entry.class_id}>
                              <td><code>{entry.class_id}</code></td>
                              <td className="numeric">{entry.support}</td>
                            </tr>
                          ))}
                        </tbody>
                      </PrismTable>
                    </div>
                    {hasZeroSupportClass && (
                      <p className="lab-format-hint">Classes with 0 reference support appeared only in predictions on eligible rows and remain in the macro average.</p>
                    )}
                  </>
                )}
              </>
            )}
            <p className="lab-format-hint">Reference labels are used after inference and do not affect model predictions.</p>
          </PrismCardContent>
        </PrismCard>
      </div>

      <PrismCard>
        <PrismCardHeader>
          <div className="lab-card-title-row">
            <PrismCardTitle>Row outcomes</PrismCardTitle>
            <span className="lab-run-status">
              Page {run.items.page} of {run.items.total_pages} · {run.items.matching_count} {run.items.matching_count === 1 ? 'record' : 'records'}
            </span>
          </div>
        </PrismCardHeader>
        <PrismCardContent aria-busy={paging}>
          {pageError && (
            <div className="lab-inline-error" role="alert">
              <AlertCircle aria-hidden="true" />
              <span>{pageError}</span>
              <button type="button" className="lab-button" onClick={onRetryPage}>Retry</button>
            </div>
          )}
          <div className="prism-table-wrap lab-table-wrap" tabIndex={0} aria-label="Scrollable bulk batch row outcomes">
            <PrismTable className="lab-bulk-table">
              <caption>CSV records ordered by original record number</caption>
              <thead>
                <tr>
                  <th scope="col" className="numeric">Record</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Prediction</th>
                  <th scope="col">Reference &amp; evaluation</th>
                  <th scope="col">Save &amp; links</th>
                </tr>
              </thead>
              <tbody>
                {run.items.rows.map((item) => {
                  const outcome = formatOutcome(item)
                  const prediction = item.prediction
                  const malicious = prediction?.classification === 'malicious'
                  return (
                    <tr key={item.run_item_id}>
                      <td className="numeric">{item.record_number}</td>
                      <td>
                        <strong>{outcome.label}</strong>
                        {outcome.detail && <div className="lab-row-subtext">{outcome.detail}</div>}
                      </td>
                      <td>
                        {prediction ? (
                          <div className="lab-row-prediction">
                            <span className={`lab-class-pill ${malicious ? 'is-malicious' : 'is-legitimate'}`}>
                              {malicious ? 'Malicious' : 'Normal'}
                            </span>
                            <span>{prediction.class_label}</span>
                            <small>{(prediction.confidence * 100).toFixed(1)}% · {prediction.inference_time_ms.toFixed(3)} ms</small>
                          </div>
                        ) : (
                          <span>—</span>
                        )}
                      </td>
                      <td>
                        <div>{item.reference_label ?? 'None'}</div>
                        <div className="lab-row-subtext">{formatEvaluationStatus(item)}</div>
                      </td>
                      <td>
                        {item.save_state === 'saved' && item.request_id ? (
                          <div className="lab-control-row">
                            <a
                              className="lab-button"
                              href={`/api/v1/requests/${encodeURIComponent(item.request_id)}`}
                              aria-label={`View saved request for record ${item.record_number}`}
                            >
                              View saved request
                            </a>
                            {item.alert_id && (
                              <a
                                className="lab-button"
                                href={`/api/v1/alerts/${encodeURIComponent(item.alert_id)}`}
                                aria-label={`View alert for record ${item.record_number}`}
                              >
                                View alert
                              </a>
                            )}
                          </div>
                        ) : item.save_state === 'failed' ? (
                          <span>Save failed ({item.save_reason ?? 'storage_failed'})</span>
                        ) : item.save_state === 'pending' ? (
                          <span>Pending</span>
                        ) : (
                          <span>Not applicable</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </PrismTable>
          </div>
          {run.items.total_pages > 1 && (
            <div className="lab-bulk-pagination">
              <span>Page {run.items.page} of {run.items.total_pages}</span>
              <div className="lab-control-row">
                <button
                  type="button"
                  className="lab-button"
                  disabled={paging || run.items.page <= 1}
                  onClick={() => onPageChange(run.items.page - 1)}
                >
                  <ChevronLeft aria-hidden="true" />
                  Previous
                </button>
                <button
                  type="button"
                  className="lab-button"
                  disabled={paging || run.items.page >= run.items.total_pages}
                  onClick={() => onPageChange(run.items.page + 1)}
                >
                  Next
                  <ChevronRight aria-hidden="true" />
                </button>
              </div>
            </div>
          )}
        </PrismCardContent>
      </PrismCard>
    </div>
  )
}
