'use client'

import { useEffect, useState, type ReactNode } from 'react'
import Link from 'next/link'
import { ArrowLeft, ArrowRight, WrapText } from 'lucide-react'
import { ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import {
  formatTrafficFullTimestamp, formatTrafficTimestamp, MockTag, ModelMark, modeLabels, modelLabel,
} from '@/components/prism/traffic-shared'
import { Button } from '@/components/ui/button'
import { Meter } from '@/components/ui/meter'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Toggle } from '@/components/ui/toggle'
import { Tooltip, TooltipPopup, TooltipTrigger } from '@/components/ui/tooltip'
import { shortRevision } from '@/lib/prism/model-identity'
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

function BackLink({ href, label }: { href: string; label: string }) {
  return <Button variant="ghost" size="sm" className="tr-back" render={<Link href={href} />}>
    <ArrowLeft aria-hidden="true" />{label}
  </Button>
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
  return <div className="page-stack tr-page tr-detail">
    <header className="tr-detail-head">
      <BackLink href={returnHref} label={returnLabel} />
      <h1 tabIndex={-1}>{title}</h1>
    </header>
    <div className="tr-panel tr-state">{children}</div>
  </div>
}

function Revision({ value }: { value: string }) {
  return <Tooltip>
    <TooltipTrigger render={<span className="tr-mono tr-revision" />}>
      <span aria-hidden="true">{shortRevision(value)}</span>
      <span className="sr-only">Revision {value}</span>
    </TooltipTrigger>
    <TooltipPopup side="top" className="tr-model-tooltip"><span className="tr-mono">{value}</span></TooltipPopup>
  </Tooltip>
}

type SummaryFacts = {
  detail: SavedRequestDetail
  isMock: boolean
  predictedClass: string
  attackCategory: string
  confidence: string
}

function Provenance({ detail, isMock }: { detail: SavedRequestDetail; isMock: boolean }) {
  const { summary } = detail
  return <dl className="tr-provenance">
    <div className="tr-provenance-model">
      <dt className="sr-only">Model</dt>
      <dd>
        <ModelMark modelId={summary.model_id} name={summary.model_name} version={summary.model_version} source={summary.source} />
        <strong>{summary.model_name || modelLabel(summary.model_id)}</strong>
      </dd>
    </div>
    <div><dt>Revision</dt><dd><Revision value={summary.model_version} /></dd></div>
    <div><dt>Provider</dt><dd>{isMock ? <MockTag /> : 'Trained'}</dd></div>
    <div><dt>Input mode</dt><dd>{modeLabels[summary.mode]}</dd></div>
    {summary.run_id && <div>
      <dt>Run</dt>
      <dd>
        <Link className="tr-inline-link tr-mono" href={`/traffic?${new URLSearchParams({ view: 'history', run_id: summary.run_id })}`}>
          {summary.run_id}<span className="sr-only">, view run history</span>
        </Link>
      </dd>
    </div>}
  </dl>
}

function ReferenceLabel({ detail }: { detail: SavedRequestDetail }) {
  return <p className="tr-reference">
    <span>CSV reference label</span>
    <strong className="tr-mono">{detail.reference_label}</strong>
    <span className="tr-muted">Supplied with the input, separate from the model verdict.</span>
  </p>
}

function StripSummary({ detail, isMock, predictedClass, attackCategory, confidence }: SummaryFacts) {
  const { summary } = detail
  return <section className="tr-summary is-strip" aria-label="Prediction summary">
    <dl className="tr-readouts">
      <div className="tr-readout is-verdict">
        <dt>Verdict</dt>
        <dd><StatusIndicator status={summary.verdict === 'malicious' ? 'malicious' : 'legitimate'} label={summary.verdict === 'malicious' ? 'Malicious' : 'Legitimate'} className="tr-verdict-lg" /></dd>
      </div>
      <div className="tr-readout">
        <dt>Predicted class</dt>
        <dd className="tr-readout-text">{predictedClass}</dd>
        <dd className="tr-readout-meta">Attack category: {attackCategory}</dd>
      </div>
      <div className="tr-readout">
        <dt>Confidence estimate{isMock ? ' (mock)' : ''}</dt>
        <dd className="tr-readout-value">{confidence}</dd>
        <dd><Meter value={summary.confidence} label="Model confidence estimate" className="tr-meter-ink" /></dd>
      </div>
      <div className="tr-readout">
        <dt>Inference duration</dt>
        <dd className="tr-readout-value">{summary.inference_time_ms.toFixed(3)}<span className="tr-unit"> ms</span></dd>
      </div>
    </dl>
    <Provenance detail={detail} isMock={isMock} />
  </section>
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
      <LoadingState label="Loading request detail" detail="Reading saved prediction metadata and request evidence…" skeletonRows={3} />
    </DetailStateShell>
  }

  if (status === 'missing') {
    return <DetailStateShell returnHref={returnHref} returnLabel={returnLabel} title="Request not found">
      <UnavailableState
        title="Request not found"
        detail="No saved request matches this ID in local storage."
        action={<>
          {validAlertReturn && <Button variant="outline" render={<Link href={returnHref} />}><ArrowLeft aria-hidden="true" />{returnLabel}</Button>}
          <Button variant="outline" render={<Link href="/traffic" />}>Go to Request History</Button>
        </>}
      />
    </DetailStateShell>
  }

  if (status === 'error' || !detail) {
    return <DetailStateShell returnHref={returnHref} returnLabel={returnLabel} title="Request detail">
      <ErrorState
        title="Request detail could not be loaded"
        detail={errorMessage}
        action={<Button variant="outline" onClick={() => setAttempt((count) => count + 1)}>Retry</Button>}
      />
    </DetailStateShell>
  }

  const { summary } = detail
  const isMock = summary.source === 'mock'
  const methodDisplay = summary.method === 'UNKNOWN' ? 'Unknown' : summary.method
  const endpointDisplay = summary.endpoint || 'Unknown endpoint'
  const predictedClass = summary.class_label ?? summary.class_id
  const facts: SummaryFacts = {
    detail,
    isMock,
    predictedClass,
    attackCategory: summary.verdict === 'malicious' ? predictedClass : 'None',
    confidence: `${(summary.confidence * 100).toFixed(1)}%`,
  }
  const fullTimestamp = formatTrafficFullTimestamp(summary.analyzed_at)
  const evidenceAvailable = detail.request_text_availability === 'available' && detail.request_text !== null

  return <div className="page-stack tr-page tr-detail">
    <header className="tr-detail-head">
      <BackLink href={returnHref} label={returnLabel} />
      <h1 tabIndex={-1}><span className="tr-detail-method">{methodDisplay}</span> <span className="tr-detail-endpoint">{endpointDisplay}</span></h1>
      <p className="tr-detail-meta">
        <span>Analyzed <time dateTime={summary.analyzed_at} title={fullTimestamp} aria-label={fullTimestamp}>{formatTrafficTimestamp(summary.analyzed_at)}</time></span>
        <span className="tr-mono">{summary.request_id}</span>
      </p>
    </header>

    <StripSummary {...facts} />

    {detail.alert_id && <section className="tr-alert-link" aria-labelledby="request-alert-heading">
      <StatusIndicator status="malicious" label="Alert" compact />
      <div>
        <h2 id="request-alert-heading">This prediction raised an alert</h2>
        <p>Alert <code className="tr-mono">{detail.alert_id}</code> is the informational detection saved with it.</p>
      </div>
      <Button variant="secondary" render={<Link href={`/threats/alerts/${encodeURIComponent(detail.alert_id)}`} />}>
        View alert<ArrowRight aria-hidden="true" />
      </Button>
    </section>}

    <section className="tr-panel tr-evidence" aria-labelledby="saved-request-content-heading">
      <div className="tr-panel-head">
        <div className="tr-panel-title">
          <h2 id="saved-request-content-heading">Request text</h2>
          <p>Read-only plain text, exactly as saved. No links or send controls.</p>
        </div>
        {evidenceAvailable && <Toggle pressed={wrapLines} onPressedChange={setWrapLines} className="tr-wrap-toggle">
          <WrapText aria-hidden="true" />Wrap lines
        </Toggle>}
      </div>
      {evidenceAvailable ? (
        <ScrollArea className="tr-code-block" viewportLabel="Saved HTTP request plain text">
          <pre className={wrapLines ? 'is-wrapped' : 'is-unwrapped'}>{detail.request_text}</pre>
        </ScrollArea>
      ) : (
        <div className="tr-evidence-unavailable">
          <UnavailableState
            title="Request evidence unavailable"
            detail="Saved prediction metadata is available, but the original request text could not be retrieved."
          />
        </div>
      )}
      {detail.reference_label && <ReferenceLabel detail={detail} />}
    </section>
  </div>
}
