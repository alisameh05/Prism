'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { simulationControlsHref, simulationStates, type SimulationState } from '@/lib/prism/simulation'

type SavedRequest = {
  request_id: string
  analyzed_at: string
  method: string
  endpoint: string | null
  verdict: 'normal' | 'malicious'
  class_label: string | null
  class_id: string
  confidence: number
  inference_time_ms: number
  model_name: string
  model_version: string
  source: 'trained' | 'mock'
}
type Stream = { state: SimulationState; model_id: string; model_version: string; source: 'trained' | 'mock'; rows: SavedRequest[] }
type History = { rows: SavedRequest[]; page: number; matching_count: number; total_pages: number; as_of_commit_seq: number }

export function SimulationTraffic({ view, runId }: { view: 'stream' | 'history'; runId: string }) {
  const [read, setRead] = useState<{ page: number; cutoff?: number }>({ page: 1 })
  const [records, setRecords] = useState<Stream | History | null>(null)
  const [readAt, setReadAt] = useState('')
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(true)
  const isStream = view === 'stream'

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    async function load() {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)])
      try {
        const response = isStream
          ? await fetch(`/api/v1/traffic/live?${new URLSearchParams({ run_id: runId })}`, { cache: 'no-store', signal })
          : await fetch('/api/v1/requests/query', {
            method: 'POST', cache: 'no-store', signal, headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ run_id: runId, mode: 'simulation', page: read.page, as_of_commit_seq: read.cutoff }),
          })
        if (response.status === 404) throw new Error('This simulation run could not be found.')
        if (!response.ok) throw new Error('Saved run requests could not be loaded.')
        const result: Stream | History = await response.json()
        if (!Array.isArray(result.rows)) throw new Error('Saved run requests could not be read. Try again.')
        if (!controller.signal.aborted) {
          setRecords(result)
          setReadAt(new Date().toLocaleTimeString())
          setError('')
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error && failure.message === 'This simulation run could not be found.'
          ? failure.message : 'Saved run requests could not be loaded. Try again.')
      } finally {
        if (!controller.signal.aborted) {
          setRefreshing(false)
          if (isStream) timer = window.setTimeout(load, 2000)
        }
      }
    }
    void load()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [isStream, read, runId])

  const history = records && 'as_of_commit_seq' in records ? records : null
  const stream = records && 'state' in records ? records : null
  const streamModel = modelFamilies.find(({ id }) => id === stream?.model_id)?.label ?? stream?.model_id
  const scope = new URLSearchParams({ run_id: runId })
  function requestPage(page: number, cutoff?: number) {
    setRefreshing(true)
    setRead({ page, cutoff })
  }

  return <div className="page-stack traffic-page">
    <header className="page-heading traffic-heading">
      <div><h1 tabIndex={-1}>Live Traffic &amp; Request History</h1><p className="traffic-lede">Simulation run <code>{runId}</code></p></div>
      <Link className="lab-button" href={simulationControlsHref}>Simulation controls</Link>
    </header>
    <nav className="lab-control-row" aria-label="Run traffic views">
      <Link className="lab-button" aria-current={isStream ? 'page' : undefined} href={`/traffic?view=stream&${scope}`}>Live Stream</Link>
      <Link className="lab-button" aria-current={isStream ? undefined : 'page'} href={`/traffic?view=history&${scope}`}>Request History</Link>
    </nav>
    <section className="traffic-panel" aria-busy={refreshing}>
      <div className="traffic-panel-heading">
        <div><h2>{isStream ? 'Live Stream' : 'Request History'}</h2>
          <p>{stream ? <>{streamModel} · {stream.source === 'trained' ? 'Trained' : 'Development mock'} · {stream.model_version}</>
            : 'Saved predictions for this run.'}</p></div>
        {stream && <span role="status" className="traffic-run-state">{simulationStates[stream.state]}</span>}
        <button className="traffic-refresh-button" type="button" disabled={refreshing}
          onClick={() => error ? requestPage(read.page, read.cutoff) : requestPage(1)}>{error ? 'Retry' : 'Refresh'}</button>
      </div>
      {refreshing && <p className="traffic-state" role="status">Loading saved requests…</p>}
      {error && <p className="traffic-state" role="status">{error} {records && `Showing the last confirmed results from ${readAt}.`}</p>}
      {!refreshing && !error && records && !records.rows.length && <p className="traffic-state">
        {stream?.state === 'running' ? 'Waiting for the first saved prediction…' : 'No saved requests for this run.'}
      </p>}
      {!!records?.rows.length && <div className="traffic-table-scroll" tabIndex={0} aria-label="Scrollable request records">
        <table className="traffic-table">
          <caption className="sr-only">Saved simulation predictions</caption>
          <thead><tr><th scope="col">Time</th><th scope="col">Request</th><th scope="col">Verdict</th><th scope="col">Predicted class</th><th scope="col">Confidence</th><th scope="col">Latency</th><th scope="col">Model</th></tr></thead>
          <tbody>{records.rows.map((row) => <tr key={row.request_id}>
            <td className="traffic-time-cell"><time dateTime={row.analyzed_at}>{new Date(row.analyzed_at).toLocaleString()}</time><span>{row.request_id}</span></td>
            <td>{row.method} {row.endpoint ?? 'Endpoint unavailable'}</td>
            <td>{row.verdict === 'normal' ? 'Legitimate' : 'Malicious'}</td>
            <td>{row.class_label ?? row.class_id}</td>
            <td>{(row.confidence * 100).toFixed(1)}%</td>
            <td>{row.inference_time_ms.toFixed(1)} ms</td>
            <td><span className="traffic-model-cell">{row.model_name}<small>{row.source === 'trained' ? 'Trained' : 'Development mock'} · {row.model_version}</small></span></td>
          </tr>)}</tbody>
        </table>
      </div>}
      {history && <div className="traffic-pagination">
        <span>{history.matching_count} saved requests{history.total_pages > 0 ? ` · Page ${history.page} of ${history.total_pages}` : ''}</span>
        <div>
          <button type="button" className="traffic-page-button" disabled={refreshing || history.page <= 1} onClick={() => requestPage(history.page - 1, history.as_of_commit_seq)}>Previous</button>
          <button type="button" className="traffic-page-button" disabled={refreshing || history.page >= history.total_pages} onClick={() => requestPage(history.page + 1, history.as_of_commit_seq)}>Next</button>
        </div>
      </div>}
    </section>
  </div>
}
