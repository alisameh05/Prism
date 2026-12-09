'use client'

import { useCallback, useContext, useEffect, useState } from 'react'
import Link from 'next/link'
import { Pause, Play, RefreshCw, Square } from 'lucide-react'
import { motion } from 'motion/react'
import { AnimatedList } from '@/components/magicui/animated-list'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { TextMorph } from '@/components/motion-primitives/text-morph'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { useSimulationSession } from '@/components/prism/simulation-session'
import { type PrismStatus, StatusIndicator } from '@/components/prism/status-indicator'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { NumberField, NumberFieldDecrement, NumberFieldGroup, NumberFieldIncrement, NumberFieldInput } from '@/components/ui/number-field'
import { Progress, ProgressIndicator, ProgressLabel, ProgressTrack, ProgressValue } from '@/components/ui/progress'
import { useLiveStream } from '@/lib/prism/live-stream'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'
import { prismDuration, prismEase } from '@/lib/prism/motion'
import {
  defaultSimulationRate, isActiveSimulation, isSimulationRate, readSamplePack, simulationStates,
  type SimulationRun, type SimulationState,
} from '@/lib/prism/simulation'

const pendingLabels = {
  start: 'Starting simulation…', pause: 'Pausing…', resume: 'Resuming…', stop: 'Stopping…', set_speed: 'Applying rate…',
}

const stateTone: Record<SimulationState, PrismStatus> = {
  starting: 'processing', running: 'processing', pausing: 'processing', stopping: 'processing',
  paused: 'information', stopped: 'unknown', completed: 'success', interrupted: 'warning', failed: 'error',
}

const layoutTransition = { duration: prismDuration.base, ease: prismEase.out }

function useSamplePack() {
  const [reason, setReason] = useState<string | null>('Checking sample availability…')
  const [checking, setChecking] = useState(true)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false
    void readSamplePack().then(
      (result) => { if (!ignore) setReason(result) },
      () => { if (!ignore) setReason('Sample availability could not be checked. Check the local Prism API and try again.') },
    ).finally(() => { if (!ignore) setChecking(false) })
    return () => { ignore = true }
  }, [attempt])

  return {
    reason, checking,
    recheck() {
      setReason('Checking sample availability…')
      setChecking(true)
      setAttempt((previous) => previous + 1)
    },
  }
}

/** The run's latest saved predictions, read from the same confirmed stream as Live Traffic. */
function LatestPredictions({ run }: { run: SimulationRun }) {
  const keepFocus = useCallback(() => {}, [])
  const live = useLiveStream(run.run_id, true, keepFocus)
  const rows = live.stream?.rows.slice(0, 6) ?? []
  return <PrismCard className="tl-latest-card">
    <PrismCardHeader>
      <div className="tl-card-head">
        <PrismCardTitle>Latest saved predictions</PrismCardTitle>
        <Button variant="link" render={<Link href={`/traffic?view=stream&run_id=${encodeURIComponent(run.run_id)}`} />}>View live traffic</Button>
      </div>
    </PrismCardHeader>
    <PrismCardContent>
      {rows.length > 0 ? <AnimatedList className="tl-latest-list" aria-label="Latest saved predictions for this run">
        {rows.map((row) => <div key={row.request_id} className="tl-latest-row">
          <StatusIndicator status={row.verdict === 'malicious' ? 'malicious' : 'legitimate'} label={row.verdict === 'malicious' ? 'Malicious' : 'Legitimate'} />
          <span className="tl-latest-class">{row.class_label ?? row.class_id}</span>
          <span className="tl-latest-endpoint" title={`${row.method} ${row.endpoint ?? ''}`}>{row.method} {row.endpoint ?? 'Unknown'}</span>
          <span className="tl-mono tl-latest-confidence">{(row.confidence * 100).toFixed(1)}%</span>
          <Link className="tl-row-link" href={`/traffic/requests/${encodeURIComponent(row.request_id)}?${new URLSearchParams({ fromRun: run.run_id })}`} aria-label={`Open saved request, ${row.class_label ?? row.class_id}`}>Open</Link>
        </div>)}
      </AnimatedList> : <p className="tl-note">{live.failed
        ? 'Latest predictions could not be read. The saved run requests remain available in Live Traffic.'
        : 'Saved predictions appear here as the run stores them.'}</p>}
    </PrismCardContent>
  </PrismCard>
}

export function SimulationMode() {
  const { selectedModel, unavailableReason, checkAvailability } = useContext(ModelSelectionContext)
  const { run, status, pending, message, refresh, submitStart, submitControl } = useSimulationSession()
  const samples = useSamplePack()
  const [rateDraft, setRateDraft] = useState<number | null>(null)
  const active = isActiveSimulation(run)
  const confirmedRate = run?.effective_requests_per_second ?? null
  const rate = rateDraft ?? (active ? confirmedRate ?? defaultSimulationRate : defaultSimulationRate)
  const validRate = isSimulationRate(rate)
  const busy = pending !== null || status !== 'ready'
  const running = run?.state === 'running'
  const paused = run?.state === 'paused'
  const canControl = !busy && (running || paused)
  const canStart = !busy && !active && selectedModel?.status === 'ready' && samples.reason === null && validRate
  const processed = run ? run.saved_count + run.failed_count : 0
  const runModel = modelFamilies.find(({ id }) => id === run?.model_id)?.label ?? run?.model_id

  const stateLabel = pending ? pendingLabels[pending] : status === 'uncertain' && run ? 'Status unconfirmed' : run ? simulationStates[run.state]
    : status === 'checking' ? 'Checking run status…' : canStart ? 'Ready' : 'Not ready'
  const tone: PrismStatus = pending || status === 'checking' ? 'processing' : status === 'uncertain' || status === 'retry-start' ? 'warning'
    : run ? stateTone[run.state] : canStart ? 'information' : 'unknown'

  async function submit(input?: Parameters<typeof submitStart>[0]) {
    const outcome = await submitStart(input)
    if (outcome === true) setRateDraft(null)
    if (outcome === 'SAMPLE_PACK_UNAVAILABLE') samples.recheck()
    if (outcome === 'MODEL_REVISION_MISMATCH' || outcome === 'MODEL_UNAVAILABLE') await checkAvailability()
  }

  async function applyRate() {
    const snapshot = await submitControl({ action: 'set_speed', requests_per_second: rate })
    if (snapshot?.effective_requests_per_second === rate) setRateDraft(null)
  }

  function start() {
    if (!canStart || selectedModel?.status !== 'ready') return
    void submit({
      operation_key: crypto.randomUUID(), model_id: selectedModel.id,
      expected_model_version: selectedModel.revision, expected_source: selectedModel.source,
      requests_per_second: rate,
    })
  }

  const primary = !active
    ? { label: run ? 'Start new run' : 'Start simulation', icon: Play, variant: 'default' as const, disabled: !canStart, onClick: start }
    : paused
      ? { label: 'Resume simulation', icon: Play, variant: 'default' as const, disabled: !canControl, onClick: () => void submitControl({ action: 'resume' }) }
      : { label: 'Pause simulation', icon: Pause, variant: 'secondary' as const, disabled: !canControl, onClick: () => void submitControl({ action: 'pause' }) }
  const PrimaryIcon = primary.icon

  return <div className="tl-sim">
    <PrismCard className="tl-sim-card">
      <PrismCardHeader>
        <div className="tl-card-head">
          <div className="tl-card-heading">
            <PrismCardTitle>Automatic simulation</PrismCardTitle>
            <p className="tl-card-description">Replays the bundled held-out sample pack (legitimate and malicious requests) through the selected model at a set pace.</p>
          </div>
        </div>
      </PrismCardHeader>
      <PrismCardContent aria-busy={pending !== null || status === 'checking'}>
        <motion.div className="tl-transport" layout transition={layoutTransition} data-state={run?.state ?? 'idle'}>
          <motion.div layout="position" transition={layoutTransition} className="tl-transport-state" role="status">
            <StatusIndicator status={tone} label={stateLabel} />
          </motion.div>
          <motion.div layout="position" transition={layoutTransition} className="tl-transport-rate">
            <label className="tl-transport-label" htmlFor="simulation-rate">Requests per second</label>
            <NumberField
              id="simulation-rate"
              value={rate}
              min={0.5}
              max={10}
              step={0.5}
              format={{ maximumFractionDigits: 2 }}
              disabled={active && !canControl}
              onValueChange={(value) => setRateDraft(value ?? Number.NaN)}
            >
              <NumberFieldGroup>
                <NumberFieldDecrement aria-label="Decrease requests per second" />
                <NumberFieldInput aria-invalid={!validRate} aria-describedby="simulation-rate-help" />
                <NumberFieldIncrement aria-label="Increase requests per second" />
              </NumberFieldGroup>
            </NumberField>
            {active && rate !== confirmedRate && (
              <Button variant="outline" disabled={!canControl || !validRate} onClick={() => void applyRate()}>Apply rate</Button>
            )}
          </motion.div>
          <motion.div layout transition={layoutTransition} className="tl-transport-actions">
            <motion.div layout transition={layoutTransition}>
              <Button size="lg" variant={primary.variant} disabled={primary.disabled} onClick={primary.onClick} className="tl-transport-primary">
                <PrimaryIcon aria-hidden="true" />
                <TextMorph>{primary.label}</TextMorph>
              </Button>
            </motion.div>
            {active && (
              <motion.div layout initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={layoutTransition}>
                <Button size="lg" variant="destructive-outline" disabled={!canControl} onClick={() => void submitControl({ action: 'stop' })}>
                  <Square aria-hidden="true" />Stop simulation
                </Button>
              </motion.div>
            )}
          </motion.div>
        </motion.div>
        <p id="simulation-rate-help" className="tl-note">
          {validRate ? 'Scheduling pace from 0.5 to 10 requests/s. A change applies to the next scheduled request.' : 'Enter a rate from 0.5 to 10 requests/s.'}
          {run && <> Effective rate <span className="tl-mono">{confirmedRate === null ? 'unavailable' : `${confirmedRate} requests/s`}</span>.</>}
        </p>
        <div className="tl-sample-line">
          <span className="tl-sample-name">Held-out sample pack</span>
          <span className="tl-sample-state" role="status">
            {samples.checking ? <StatusIndicator status="processing" label="Checking samples" />
              : samples.reason === null ? <StatusIndicator status="success" label="Verified" />
                : <StatusIndicator status="warning" label="Unavailable" />}
          </span>
          {!samples.checking && samples.reason && <span className="tl-sample-reason">{samples.reason}</span>}
          <Button variant="ghost" size="sm" disabled={samples.checking} onClick={samples.recheck}><RefreshCw aria-hidden="true" />{samples.reason && !samples.checking ? 'Retry sample check' : 'Recheck samples'}</Button>
        </div>
        {!active && unavailableReason && <p className="tl-note tl-note-warning">{unavailableReason}</p>}
        {message && <p className="tl-note" role="status">{message}</p>}
        {status === 'uncertain' && <p className="tl-note tl-note-warning" role="status">Current run status could not be verified. Any progress shown is from the last confirmed update.</p>}
        {status === 'retry-start' && <p className="tl-note tl-note-warning" role="status">No run was found for the original Start. Retrying uses the same model, rate, and operation key.</p>}
        {(status === 'uncertain' || status === 'retry-start') && <div className="tl-actions">
          <Button variant="secondary" disabled={pending !== null} onClick={() => void refresh()}>Check run status</Button>
          {status === 'retry-start' && <Button disabled={pending !== null || samples.reason !== null} onClick={() => void submit()}>Retry original start</Button>}
        </div>}

        {run ? <div className="tl-sim-readout">
          <dl className="tl-counts">
            <div className="tl-count"><dt>Saved predictions</dt><dd><NumberTicker value={run.saved_count} /></dd></div>
            <div className="tl-count"><dt>Failed samples</dt><dd><NumberTicker value={run.failed_count} /></dd></div>
            <div className="tl-count"><dt>Processed</dt><dd><NumberTicker value={processed} /><span className="tl-count-of"> / {run.sample_count}</span></dd></div>
          </dl>
          {run.sample_count > 0 && <Progress value={processed} max={run.sample_count} className="tl-progress">
            <div className="tl-progress-meta">
              <ProgressLabel>Simulation progress</ProgressLabel>
              <ProgressValue>{() => `${processed} / ${run.sample_count}`}</ProgressValue>
            </div>
            <ProgressTrack><ProgressIndicator /></ProgressTrack>
          </Progress>}
        </div> : <p className="tl-note">{status === 'checking' ? 'Looking for an existing run…' : 'No confirmed simulation results yet. Start a run to replay the sample pack.'}</p>}
      </PrismCardContent>
    </PrismCard>

    {run && <div className="tl-sim-lower">
      <LatestPredictions run={run} />
      <PrismCard className="tl-run-card">
        <PrismCardHeader><PrismCardTitle>Run record</PrismCardTitle></PrismCardHeader>
        <PrismCardContent>
          <p className="tl-result-provenance">
            <span className="tl-band-swatch" style={{ background: modelIdentity[run.model_id].band }} aria-hidden="true" />
            <span className="tl-provenance-name">{runModel}</span>
            {run.source === 'trained' ? <span>Trained model</span> : <Badge variant="mock" size="sm">Development mock</Badge>}
            <span className="tl-mono" title={run.model_version}>
              <span aria-hidden="true">rev {shortRevision(run.model_version)}</span>
              <span className="sr-only">Revision {run.model_version}</span>
            </span>
          </p>
          {run.failed_count > 0 && <p className="tl-note">Inference failures <span className="tl-mono">{run.inference_failed_count}</span> · Storage failures <span className="tl-mono">{run.storage_failed_count}</span></p>}
          {run.failure_reason && <p className="tl-note tl-note-warning">{run.failure_reason.message}</p>}
          {run.state === 'interrupted' && !run.failure_reason && <p className="tl-note tl-note-warning">The run ended before all samples were processed. Saved predictions are still available.</p>}
          {run.progress_incomplete && <p className="tl-note">A claimed sample has no confirmed outcome.</p>}
          <div className="tl-actions">
            <Button variant="secondary" render={<Link href={`/traffic?view=stream&run_id=${encodeURIComponent(run.run_id)}`} />}>View live traffic</Button>
            <Button variant="secondary" render={<Link href={`/traffic?view=history&run_id=${encodeURIComponent(run.run_id)}`} />}>View saved run requests</Button>
          </div>
        </PrismCardContent>
      </PrismCard>
    </div>}
  </div>
}
