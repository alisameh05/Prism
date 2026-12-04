'use client'

import { useContext, useEffect, useState } from 'react'
import Link from 'next/link'
import { Pause, Play, Square } from 'lucide-react'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { useSimulationSession } from '@/components/prism/simulation-session'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { defaultSimulationRate, isActiveSimulation, isSimulationRate, readSamplePack, simulationStates } from '@/lib/prism/simulation'

const pendingLabels = {
  start: 'Starting simulation…', pause: 'Pausing…', resume: 'Resuming…', stop: 'Stopping…', set_speed: 'Applying rate…',
}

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

export function SimulationMode() {
  const { selectedModel, unavailableReason, checkAvailability } = useContext(ModelSelectionContext)
  const { run, status, pending, message, refresh, submitStart, submitControl } = useSimulationSession()
  const samples = useSamplePack()
  const [rateDraft, setRateDraft] = useState<string | null>(null)
  const active = isActiveSimulation(run)
  const confirmedRate = run?.effective_requests_per_second ?? null
  const rate = rateDraft ?? String(active ? confirmedRate ?? defaultSimulationRate : defaultSimulationRate)
  const validRate = isSimulationRate(Number(rate))
  const busy = pending !== null || status !== 'ready'
  const running = run?.state === 'running'
  const paused = run?.state === 'paused'
  const canControl = !busy && (running || paused)
  const canStart = !busy && !active && selectedModel?.status === 'ready' && samples.reason === null && validRate
  const stateLabel = pending ? pendingLabels[pending] : run ? simulationStates[run.state]
    : status === 'checking' ? 'Checking run status…' : 'No run'
  const processed = run ? run.saved_count + run.failed_count : 0
  const runModel = modelFamilies.find(({ id }) => id === run?.model_id)?.label ?? run?.model_id

  async function submit(input?: Parameters<typeof submitStart>[0]) {
    const outcome = await submitStart(input)
    if (outcome === true) setRateDraft(null)
    if (outcome === 'SAMPLE_PACK_UNAVAILABLE') samples.recheck()
    if (outcome === 'MODEL_REVISION_MISMATCH' || outcome === 'MODEL_UNAVAILABLE') await checkAvailability()
  }

  async function applyRate() {
    const requested = Number(rate)
    const snapshot = await submitControl({ action: 'set_speed', requests_per_second: requested })
    if (snapshot?.effective_requests_per_second === requested) setRateDraft(null)
  }

  function start() {
    if (!canStart || selectedModel?.status !== 'ready') return
    void submit({
      operation_key: crypto.randomUUID(), model_id: selectedModel.id,
      expected_model_version: selectedModel.revision, expected_source: selectedModel.source,
      requests_per_second: Number(rate),
    })
  }

  return <div className="lab-mode-layout">
    <PrismCard>
      <PrismCardHeader>
        <div className="lab-card-title-row">
          <PrismCardTitle>Simulation controls</PrismCardTitle>
          <span role="status" className={`lab-run-status state-${run?.state ?? 'idle'}`}>{stateLabel}</span>
        </div>
      </PrismCardHeader>
      <PrismCardContent aria-busy={pending !== null || status === 'checking'}>
        <div className="lab-simulation-intro">
          <div className="lab-simulation-icon"><Play aria-hidden="true" /></div>
          <div><strong>Held-out sample pack</strong><span>Legitimate and malicious requests</span></div>
        </div>
        <p className="lab-description" role="status">{samples.reason ?? 'Verified sample pack ready.'}</p>
        {!active && unavailableReason && <p className="lab-description">{unavailableReason}</p>}
        <div className="lab-control-row">
          <button className="lab-button" type="button" disabled={samples.checking} onClick={samples.recheck}>Recheck sample pack</button>
          <label className="lab-speed-control" htmlFor="simulation-rate">Requests per second</label>
          <input id="simulation-rate" className="lab-rate-input lab-select" type="number" min="0.5" max="10" step="any"
            value={rate} onChange={(event) => setRateDraft(event.target.value)} disabled={active && !canControl}
            aria-invalid={!validRate} aria-describedby="simulation-rate-help" />
          {active && <button className="lab-button" type="button" disabled={!canControl || !validRate || Number(rate) === confirmedRate}
            onClick={() => void applyRate()}>Apply rate</button>}
        </div>
        <p id="simulation-rate-help" className="lab-description">{validRate ? 'Scheduling rate from 0.5 to 10 requests/s.' : 'Enter a rate from 0.5 to 10 requests/s.'}</p>
        {run && <p className="lab-status-message">Effective rate {confirmedRate === null ? 'unavailable' : `${confirmedRate} requests/s`}</p>}
        <div className="lab-control-row lab-run-actions">
          {!active && <button className="lab-button lab-button-primary" type="button" onClick={start} disabled={!canStart}><Play aria-hidden="true" />{run ? 'Start new run' : 'Start simulation'}</button>}
          {active && <>
            {paused
              ? <button className="lab-button lab-button-primary" type="button" disabled={!canControl} onClick={() => void submitControl({ action: 'resume' })}><Play aria-hidden="true" />Resume simulation</button>
              : <button className="lab-button" type="button" disabled={!canControl} onClick={() => void submitControl({ action: 'pause' })}><Pause aria-hidden="true" />Pause simulation</button>}
            <button className="lab-button lab-button-danger" type="button" disabled={!canControl} onClick={() => void submitControl({ action: 'stop' })}><Square aria-hidden="true" />Stop simulation</button>
          </>}
          {(status === 'uncertain' || status === 'retry-start') && <button className="lab-button" type="button" disabled={pending !== null} onClick={() => void refresh()}>Check run status</button>}
          {status === 'retry-start' && <button className="lab-button lab-button-primary" type="button" disabled={pending !== null || samples.reason !== null} onClick={() => void submit()}>Retry original start</button>}
        </div>
        {message && <p className="lab-status-message" role="status">{message}</p>}
        {status === 'uncertain' && <p className="lab-description" role="status">Current run status could not be verified. Any progress shown is from the last confirmed update.</p>}
        {status === 'retry-start' && <p className="lab-description" role="status">No run was found for the original Start. Retrying uses the same model, rate, and operation key.</p>}
      </PrismCardContent>
    </PrismCard>
    <PrismCard>
      <PrismCardHeader><PrismCardTitle>Simulation results</PrismCardTitle></PrismCardHeader>
      <PrismCardContent>
        {run ? <>
          <p className="lab-description">{runModel} · {run.source === 'trained' ? 'Trained model' : 'Development mock'} · <span className="break-all">{run.model_version}</span></p>
          {run.sample_count > 0 && <>
            <div className="lab-progress-meta"><span>Simulation progress</span><strong>{processed} / {run.sample_count}</strong></div>
            <div className="lab-progress-track" role="progressbar" aria-label="Simulation progress" aria-valuemin={0} aria-valuemax={run.sample_count} aria-valuenow={processed}>
              <span style={{ width: `${100 * processed / run.sample_count}%` }} />
            </div>
          </>}
          <dl className="lab-bulk-metrics">
            <div><dt>Saved predictions</dt><dd><strong>{run.saved_count}</strong></dd></div>
            <div><dt>Failed samples</dt><dd><strong>{run.failed_count}</strong></dd></div>
          </dl>
          {run.failed_count > 0 && <p className="lab-description">Inference failures {run.inference_failed_count} · Storage failures {run.storage_failed_count}</p>}
          {run.failure_reason && <p className="lab-description">{run.failure_reason.message}</p>}
          {run.state === 'interrupted' && !run.failure_reason && <p className="lab-description">The run ended before all samples were processed. Saved predictions are still available.</p>}
          {run.progress_incomplete && <p className="lab-description">A claimed sample has no confirmed outcome.</p>}
          <div className="lab-control-row">
            <Link className="lab-button" href={`/traffic?view=stream&run_id=${encodeURIComponent(run.run_id)}`}>View live traffic</Link>
            <Link className="lab-button" href={`/traffic?view=history&run_id=${encodeURIComponent(run.run_id)}`}>View saved run requests</Link>
          </div>
        </> : <p className="lab-description">{status === 'checking' ? 'Looking for an existing run…' : 'No confirmed simulation results.'}</p>}
      </PrismCardContent>
    </PrismCard>
  </div>
}
