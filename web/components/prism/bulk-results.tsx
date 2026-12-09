import Link from 'next/link'
import { AlertCircle, ChevronLeft, ChevronRight } from 'lucide-react'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle, PrismTable } from '@/components/prism/shared-ui'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress, ProgressIndicator, ProgressLabel, ProgressTrack, ProgressValue } from '@/components/ui/progress'
import { describeBulkState, describeEvaluationZeroCoverage, type BulkItem, type BulkRunSnapshot } from '@/lib/prism/bulk-runs'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'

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
  const categories = Object.entries(run.observed.category_counts).sort(
    ([leftId, leftCount], [rightId, rightCount]) => rightCount - leftCount || leftId.localeCompare(rightId),
  )
  const { evaluation, observed } = run
  const isPartialSubset = evaluation.eligible_for_evaluation > 0 && evaluation.eligible_for_evaluation < evaluation.coverage_denominator
  const hasZeroSupportClass = evaluation.reference_support.some((entry) => entry.support === 0)

  const counts = [
    ['Data records', run.counts.data_records],
    ['Rejected at validation', run.counts.rejected_at_validation],
    ['Submitted for inference', run.counts.submitted_for_inference],
    ['Predicted', run.counts.predicted],
    ['Failed at inference', run.counts.failed_at_inference],
    ['Saved', run.counts.saved],
    ['Failed at save', run.counts.failed_at_save],
  ] as const

  return (
    <div className="tl-bulk-results">
      <PrismCard>
        <PrismCardHeader>
          <div className="tl-card-head">
            <div className="tl-card-heading">
              <PrismCardTitle>Batch run</PrismCardTitle>
              <p className="tl-result-provenance">
                <span className="tl-band-swatch" style={{ background: modelIdentity[run.model_id].band }} aria-hidden="true" />
                <span className="tl-provenance-name">{modelLabel}</span>
                {run.source === 'trained' ? <span>Trained model</span> : <Badge variant="mock" size="sm">Development mock</Badge>}
                <span className="tl-mono" title={run.model_version}>
                  <span aria-hidden="true">rev {shortRevision(run.model_version)}</span>
                  <span className="sr-only">Revision {run.model_version}</span>
                </span>
              </p>
            </div>
            <StatusIndicator status={stateInfo.badgeStatus} label={stateInfo.label} />
          </div>
        </PrismCardHeader>
        <PrismCardContent>
          <p className="tl-note tl-run-identity">
            File <strong>{run.input_source.file_name}</strong> · Run <code>{run.run_id}</code> · Bundle <code>{run.bundle_id}</code>
          </p>
          <p className="tl-note" role="status">{stateInfo.summary}</p>
          {run.progress_incomplete && (
            <div className="tl-incomplete" role="status">
              <StatusIndicator status="warning" label="Incomplete progress" />
              <span>Claimed or pending rows did not confirm an outcome. Counts and evaluation reflect confirmed results only.</span>
            </div>
          )}
          <Progress value={settledUsable} max={Math.max(run.validation.usable_records, 1)} className="tl-progress" aria-label="Bulk analysis progress">
            <div className="tl-progress-meta">
              <ProgressLabel>Usable request progress</ProgressLabel>
              <ProgressValue>{() => `${settledUsable} / ${run.validation.usable_records}`}</ProgressValue>
            </div>
            <ProgressTrack><ProgressIndicator /></ProgressTrack>
          </Progress>
          <dl className="tl-counts tl-counts-wide">
            {counts.map(([label, value]) => (
              <div className="tl-count" key={label}><dt>{label}</dt><dd><NumberTicker value={value} /></dd></div>
            ))}
          </dl>
          <p className="tl-note">
            Data records = usable ({run.validation.usable_records}) + rejected at validation ({run.counts.rejected_at_validation}). Confirmed predictions ({run.counts.predicted}) = saved ({run.counts.saved}) + failed at save ({run.counts.failed_at_save}).
          </p>
          <div className="tl-actions">
            <Button variant="secondary" render={<Link href={`/traffic?view=history&run_id=${encodeURIComponent(run.run_id)}&mode=bulk`} />}>
              View saved batch requests
            </Button>
          </div>
        </PrismCardContent>
      </PrismCard>

      <div className="tl-bulk-pair">
        <PrismCard>
          <PrismCardHeader>
            <div className="tl-card-head">
              <div className="tl-card-heading">
                <PrismCardTitle>Observed batch predictions</PrismCardTitle>
                <p className="tl-card-description">What the model predicted. Counts, not accuracy.</p>
              </div>
              {!observed.complete && <StatusIndicator status="processing" label="In progress" />}
            </div>
          </PrismCardHeader>
          <PrismCardContent>
            <p className="tl-note">
              Denominator: <strong className="tl-mono">{observed.verdict_denominator}</strong> confirmed {observed.verdict_denominator === 1 ? 'prediction' : 'predictions'}.
              {!observed.complete && ' Totals reflect confirmed predictions so far.'}
              {run.counts.failed_at_save > 0 && ` Includes ${run.counts.failed_at_save} confirmed ${run.counts.failed_at_save === 1 ? 'prediction' : 'predictions'} whose save failed.`}
            </p>
            <dl className="tl-counts">
              <div className="tl-count">
                <dt><StatusIndicator status="legitimate" label="Legitimate" /></dt>
                <dd><NumberTicker value={observed.verdict_counts.normal} /><span className="tl-count-of"> {formatShare(observed.verdict_counts.normal, observed.verdict_denominator)}</span></dd>
              </div>
              <div className="tl-count">
                <dt><StatusIndicator status="malicious" label="Malicious" /></dt>
                <dd><NumberTicker value={observed.verdict_counts.malicious} /><span className="tl-count-of"> {formatShare(observed.verdict_counts.malicious, observed.verdict_denominator)}</span></dd>
              </div>
              <div className="tl-count">
                <dt>Predicted denominator</dt>
                <dd><NumberTicker value={observed.verdict_denominator} /></dd>
              </div>
            </dl>
            {categories.length > 0 ? (
              <div className="prism-table-wrap tl-table-wrap">
                <PrismTable className="tl-table">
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
              <p className="tl-note">No confirmed predictions to aggregate yet.</p>
            )}
          </PrismCardContent>
        </PrismCard>

        <PrismCard>
          <PrismCardHeader>
            <div className="tl-card-head">
              <div className="tl-card-heading">
                <PrismCardTitle>Evaluation on reference-labeled rows</PrismCardTitle>
                <p className="tl-card-description">Predictions scored against the CSV&rsquo;s reference labels, after inference.</p>
              </div>
              {isPartialSubset && <StatusIndicator status="information" label="Labeled subset" />}
            </div>
          </PrismCardHeader>
          <PrismCardContent>
            <p className="tl-note">
              Labeled coverage: <strong className="tl-mono">{evaluation.eligible_for_evaluation} / {evaluation.coverage_denominator}</strong> confirmed predictions.
              {!evaluation.complete && ' Covers confirmed predictions so far.'}
            </p>
            {evaluation.eligible_for_evaluation === 0 ? (
              <>
                <p className="tl-note tl-note-strong">No valid reference labels for evaluation.</p>
                <dl className="tl-counts">
                  <div className="tl-count"><dt>Accuracy</dt><dd>N/A</dd></div>
                  <div className="tl-count"><dt>Macro F1</dt><dd>N/A</dd></div>
                  <div className="tl-count"><dt>Labeled coverage</dt><dd>0<span className="tl-count-of"> / {evaluation.coverage_denominator}</span></dd></div>
                </dl>
                <p className="tl-note">{describeEvaluationZeroCoverage(run)}</p>
              </>
            ) : (
              <>
                <dl className="tl-counts">
                  <div className="tl-count">
                    <dt>{isPartialSubset ? 'Labeled subset accuracy' : 'Accuracy'}</dt>
                    <dd>{evaluation.accuracy !== null ? <NumberTicker value={evaluation.accuracy * 100} decimalPlaces={1} suffix="%" /> : 'N/A'}</dd>
                  </div>
                  <div className="tl-count">
                    <dt>{isPartialSubset ? 'Labeled subset macro F1' : 'Macro F1'}</dt>
                    <dd>{evaluation.macro_f1 !== null ? <NumberTicker value={evaluation.macro_f1} decimalPlaces={3} /> : 'N/A'}</dd>
                  </div>
                  <div className="tl-count">
                    <dt>Labeled coverage</dt>
                    <dd>{evaluation.eligible_for_evaluation}<span className="tl-count-of"> / {evaluation.coverage_denominator}</span></dd>
                  </div>
                </dl>
                {evaluation.unavailable_reason === 'class_order_unavailable' ? (
                  <p className="tl-note">
                    Included classes and per-class reference support are unavailable (N/A) because the label-map order was not retained for this legacy multiclass batch.
                  </p>
                ) : (
                  <>
                    <p className="tl-note">
                      Included classes ({evaluation.included_class_ids.length}):{' '}
                      {evaluation.included_class_ids.map((classId, index) => (
                        <span key={classId}>{index > 0 ? ', ' : ''}<code>{classId}</code></span>
                      ))}
                    </p>
                    <div className="prism-table-wrap tl-table-wrap">
                      <PrismTable className="tl-table">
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
                      <p className="tl-note">Classes with 0 reference support appeared only in predictions on eligible rows and remain in the macro average.</p>
                    )}
                  </>
                )}
              </>
            )}
            <p className="tl-note">Reference labels are used after inference and do not affect model predictions.</p>
          </PrismCardContent>
        </PrismCard>
      </div>

      <PrismCard>
        <PrismCardHeader>
          <div className="tl-card-head">
            <PrismCardTitle>Row outcomes</PrismCardTitle>
            <span className="tl-note tl-mono">
              Page {run.items.page} of {run.items.total_pages} · {run.items.matching_count} {run.items.matching_count === 1 ? 'record' : 'records'}
            </span>
          </div>
        </PrismCardHeader>
        <PrismCardContent aria-busy={paging}>
          {pageError && (
            <div className="tl-inline-error" role="alert">
              <AlertCircle aria-hidden="true" />
              <span>{pageError}</span>
              <Button variant="secondary" size="sm" onClick={onRetryPage}>Retry</Button>
            </div>
          )}
          <div className="prism-table-wrap tl-table-wrap" tabIndex={0} aria-label="Scrollable bulk batch row outcomes">
            <PrismTable className="tl-table">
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
                        {outcome.detail && <div className="tl-row-subtext">{outcome.detail}</div>}
                      </td>
                      <td>
                        {prediction ? (
                          <div className="tl-row-prediction">
                            <StatusIndicator status={malicious ? 'malicious' : 'legitimate'} />
                            <span>{prediction.class_label}</span>
                            <span className="tl-row-subtext tl-mono">{(prediction.confidence * 100).toFixed(1)}% · {prediction.inference_time_ms.toFixed(3)} ms</span>
                          </div>
                        ) : (
                          <span>—</span>
                        )}
                      </td>
                      <td>
                        <div>{item.reference_label ?? 'None'}</div>
                        <div className="tl-row-subtext">{formatEvaluationStatus(item)}</div>
                      </td>
                      <td>
                        {item.save_state === 'saved' && item.request_id ? (
                          <div className="tl-row-links">
                            <Link
                              className="tl-row-link"
                              href={`/traffic/requests/${encodeURIComponent(item.request_id)}?${new URLSearchParams({ fromRun: run.run_id })}`}
                              aria-label={`View saved request for record ${item.record_number}`}
                            >
                              View saved request
                            </Link>
                            {item.alert_id && (
                              <Link
                                className="tl-row-link"
                                href={`/threats/alerts/${encodeURIComponent(item.alert_id)}`}
                                aria-label={`View alert for record ${item.record_number}`}
                              >
                                View alert
                              </Link>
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
            <div className="tl-pagination">
              <span className="tl-mono">Page {run.items.page} of {run.items.total_pages}</span>
              <div className="tl-actions">
                <Button variant="secondary" disabled={paging || run.items.page <= 1} onClick={() => onPageChange(run.items.page - 1)}>
                  <ChevronLeft aria-hidden="true" />Previous
                </Button>
                <Button variant="secondary" disabled={paging || run.items.page >= run.items.total_pages} onClick={() => onPageChange(run.items.page + 1)}>
                  Next<ChevronRight aria-hidden="true" />
                </Button>
              </div>
            </div>
          )}
        </PrismCardContent>
      </PrismCard>
    </div>
  )
}
