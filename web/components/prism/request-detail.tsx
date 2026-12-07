'use client'

import { useEffect, useState, type ReactNode } from 'react'
import Link from 'next/link'
import { ArrowLeft, ExternalLink, WrapText } from 'lucide-react'
import { ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import {
  formatTrafficFullTimestamp, formatTrafficTimestamp, modeLabels, TrafficVerdictBadge,
} from '@/components/prism/traffic-shared'
import {
  isOpaqueId, readRequestDetail, RequestHistoryError, type SavedRequestDetail,
} from '@/lib/prism/request-history'
import { sanitizeThreatReturnQuery } from '@/lib/prism/threat-service'

const allowedTrafficReturnKeys = new Set([
  'run_id', 'view', 'range', 'from_ts', 'to_ts', 'provider', 'mode',
  'model_id', 'verdict', 'category', 'sort_by', 'sort_order', 'page', 'as_of_commit_seq',
])

function safeTrafficReturnQuery(raw: string | undefined) {
  if (!raw) return ''
  const parsed = new URLSearchParams(raw)
  const filtered = new URLSearchParams()
  for (const [key, value] of parsed.entries()) {
    if (allowedTrafficReturnKeys.has(key)) filtered.set(key, value)
  }
  return filtered.toString()
}

function DetailStateShell({
  returnHref,
  returnLabel,
  title,
  children,
}: {
  returnHref: string
  returnLabel: string
  title: string
  children: ReactNode
}) {
  return <div className="page-stack traffic-page">
    <header className="traffic-detail-header">
      <Link className="traffic-back-link" href={returnHref}><ArrowLeft aria-hidden="true" />{returnLabel}</Link>
      <p className="eyebrow">REQUEST DETAIL</p>
      <h1 tabIndex={-1}>{title}</h1>
    </header>
    <div className="traffic-panel traffic-state">{children}</div>
  </div>
}

export function TrafficRequestDetail({
  requestId,
  fromAlertId,
  returnScope,
  fromRunId,
}: {
  requestId: string
  fromAlertId?: string
  returnScope?: string
  fromRunId?: string
}) {
  const [detail, setDetail] = useState<SavedRequestDetail | null>(null)
  const [status, setStatus] = useState<'loading' | 'ready' | 'missing' | 'error'>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [wrapLines, setWrapLines] = useState(true)

  const validAlertReturn = isOpaqueId(fromAlertId)
  const validRunReturn = isOpaqueId(fromRunId)
  const safeAlertScope = sanitizeThreatReturnQuery(returnScope)
  const safeTrafficScope = safeTrafficReturnQuery(returnScope)
  const returnHref = validAlertReturn
    ? `/threats/alerts/${encodeURIComponent(fromAlertId)}${safeAlertScope ? `?${safeAlertScope}` : ''}`
    : validRunReturn
      ? `/traffic?${new URLSearchParams({ view: 'history', run_id: fromRunId })}`
      : safeTrafficScope
        ? `/traffic?${safeTrafficScope}`
        : '/traffic'
  const returnLabel = validAlertReturn
    ? 'Back to alert'
    : validRunReturn
      ? 'Back to run history'
      : 'Back to Request History'

  useEffect(() => {
    const controller = new AbortController()
    setStatus('loading')
    setErrorMessage('')
    void readRequestDetail(requestId, controller.signal).then(
      (result) => {
        if (controller.signal.aborted) return
        setDetail(result)
        setStatus('ready')
      },
      (failure) => {
        if (controller.signal.aborted) return
        setDetail(null)
        if (failure instanceof RequestHistoryError && (failure.status === 404 || failure.status === 422)) {
          setStatus('missing')
        } else {
          setStatus('error')
          setErrorMessage(failure instanceof Error ? failure.message : 'Saved request detail could not be loaded.')
        }
      },
    )
    return () => controller.abort()
  }, [requestId, attempt])

  if (status === 'loading') {
    return <DetailStateShell returnHref={returnHref} returnLabel={returnLabel} title="Request detail">
      <LoadingState label="Loading request detail" detail="Reading saved prediction metadata and request evidence…" />
    </DetailStateShell>
  }

  if (status === 'missing') {
    return <DetailStateShell returnHref={returnHref} returnLabel={returnLabel} title="Request not found">
      <UnavailableState
        title="Request not found"
        detail="No saved request matches this ID in local storage."
        action={<div className="lab-control-row">
          {validAlertReturn && <Link className="traffic-text-button" href={returnHref}><ArrowLeft aria-hidden="true" />{returnLabel}</Link>}
          <Link className="traffic-text-button" href="/traffic">Go to Request History</Link>
        </div>}
      />
    </DetailStateShell>
  }

  if (status === 'error' || !detail) {
    return <DetailStateShell returnHref={returnHref} returnLabel={returnLabel} title="Request detail">
      <ErrorState
        title="Request detail could not be loaded"
        detail={errorMessage}
        action={<button className="traffic-text-button" type="button" onClick={() => setAttempt((count) => count + 1)}>Retry</button>}
      />
    </DetailStateShell>
  }

  const { summary } = detail
  const isMock = summary.source === 'mock'
  const methodDisplay = summary.method === 'UNKNOWN' ? 'Unknown' : summary.method
  const endpointDisplay = summary.endpoint || 'Unknown endpoint'
  const predictedClass = summary.class_label ?? summary.class_id
  const attackCategory = summary.verdict === 'malicious' ? predictedClass : 'None'
  const fullTimestamp = formatTrafficFullTimestamp(summary.analyzed_at)

  return <div className="page-stack traffic-page">
    <header className="traffic-detail-header">
      <Link className="traffic-back-link" href={returnHref}><ArrowLeft aria-hidden="true" />{returnLabel}</Link>
      <StatusIndicator status={isMock ? 'warning' : 'success'} label={isMock ? 'Development mock' : 'Trained model'} />
      <p className="eyebrow">REQUEST DETAIL · {isMock ? 'DEVELOPMENT MOCK' : 'SAVED PREDICTION'}</p>
      <h1 tabIndex={-1}>{methodDisplay} <span>{endpointDisplay}</span></h1>
      <p className="traffic-detail-id">
        {summary.request_id} · analyzed <time dateTime={summary.analyzed_at} title={fullTimestamp} aria-label={fullTimestamp}>{formatTrafficTimestamp(summary.analyzed_at)}</time>
      </p>
    </header>

    <section className="traffic-detail-grid" aria-label="Request prediction details">
      <article className="traffic-detail-card">
        <p className="eyebrow">PREDICTION</p>
        <h2><TrafficVerdictBadge verdict={summary.verdict} /></h2>
        <dl>
          <div><dt>Predicted class</dt><dd>{predictedClass}</dd></div>
          <div><dt>Attack category</dt><dd>{attackCategory}</dd></div>
          <div><dt>Confidence estimate{isMock ? ' (mock)' : ''}</dt><dd>{(summary.confidence * 100).toFixed(1)}%</dd></div>
          <div><dt>Inference duration</dt><dd>{summary.inference_time_ms.toFixed(3)} ms</dd></div>
          <div><dt>Reference label</dt><dd>{detail.reference_label ?? 'Not supplied'}</dd></div>
        </dl>
      </article>

      <article className="traffic-detail-card">
        <p className="eyebrow">MODEL PROVENANCE</p>
        <h2>{summary.model_name}</h2>
        <dl>
          <div><dt>Model ID</dt><dd><code>{summary.model_id}</code></dd></div>
          <div><dt>Revision</dt><dd><code>{summary.model_version}</code>{isMock && <> <span className="traffic-provenance-tag">MOCK</span></>}</dd></div>
          <div><dt>Provider</dt><dd>{isMock ? 'Development mock' : 'Trained'}</dd></div>
          <div><dt>Input mode</dt><dd>{modeLabels[summary.mode]}</dd></div>
          {summary.run_id && <div>
            <dt>Run</dt>
            <dd>
              <code>{summary.run_id}</code>{' '}
              <Link className="traffic-inline-link" href={`/traffic?${new URLSearchParams({ view: 'history', run_id: summary.run_id })}`}>
                View run history
              </Link>
            </dd>
          </div>}
        </dl>
      </article>
    </section>

    <section className="traffic-detail-card traffic-request-body" aria-labelledby="saved-request-content-heading">
      <div className="traffic-evidence-header">
        <div>
          <p className="eyebrow">SAVED REQUEST CONTENT</p>
          <h2 id="saved-request-content-heading">Request text</h2>
          <p className="traffic-body-safety">Rendered as read-only plain text · no active links or send controls.</p>
        </div>
        {detail.request_text_availability === 'available' && detail.request_text !== null && (
          <button
            type="button"
            className="traffic-refresh-button traffic-wrap-toggle"
            aria-pressed={wrapLines}
            onClick={() => setWrapLines((current) => !current)}
          >
            <WrapText aria-hidden="true" />Wrap lines
          </button>
        )}
      </div>
      {detail.request_text_availability === 'available' && detail.request_text !== null ? (
        <pre className={wrapLines ? 'is-wrapped' : 'is-unwrapped'} tabIndex={0} aria-label="Saved HTTP request plain text">
          {detail.request_text}
        </pre>
      ) : (
        <div className="traffic-evidence-unavailable">
          <UnavailableState
            title="Request evidence unavailable"
            detail="Saved prediction metadata is available, but the original request text could not be retrieved."
          />
        </div>
      )}
    </section>

    {detail.alert_id && <section className="traffic-detail-card traffic-alert-link">
      <div>
        <p className="eyebrow">RELATED ALERT</p>
        <h2>Informational model detection</h2>
        <p>This malicious prediction is linked to alert <code>{detail.alert_id}</code>.</p>
        <Link className="traffic-text-button" href={`/threats/alerts/${encodeURIComponent(detail.alert_id)}`}>
          View alert<ExternalLink aria-hidden="true" />
        </Link>
      </div>
      <ExternalLink aria-hidden="true" />
    </section>}
  </div>
}
