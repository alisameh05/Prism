'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { simulationControlsHref } from '@/lib/prism/simulation'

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
type History = { rows: SavedRequest[]; page: number; matching_count: number; total_pages: number; as_of_commit_seq: number }

export function SimulationTrafficNav({ view, runId }: { view: 'stream' | 'history'; runId: string }) {
  const scope = new URLSearchParams({ run_id: runId })
  return <nav className="lab-control-row" aria-label="Run traffic views">
    <Link id="traffic-stream-link" className="lab-button" aria-current={view === 'stream' ? 'page' : undefined} href={`/traffic?view=stream&${scope}`}>Live Stream</Link>
    <Link className="lab-button" aria-current={view === 'history' ? 'page' : undefined} href={`/traffic?view=history&${scope}`}>Request History</Link>
  </nav>
}

export function SimulationRunHistory({ runId, mode = 'simulation' }: { runId: string; mode?: 'simulation' | 'bulk' }) {
  const [read, setRead] = useState<{ page: number; cutoff?: number }>({ page: 1 })
  const [records, setRecords] = useState<History | null>(null)
  const [readAt, setReadAt] = useState('')
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(true)
  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)])
      try {
        const response = await fetch('/api/v1/requests/query', {
          method: 'POST', cache: 'no-store', signal, headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ run_id: runId, mode, page: read.page, as_of_commit_seq: read.cutoff }),
        })
        if (response.status === 404) throw new Error(mode === 'bulk' ? 'This bulk batch could not be found.' : 'This simulation run could not be found.')
        if (!response.ok) throw new Error('Saved run requests could not be loaded.')
        const result: History = await response.json()
        if (!Array.isArray(result.rows)) throw new Error('Saved run requests could not be read. Try again.')
        if (!controller.signal.aborted) {
          setRecords(result)
          setReadAt(new Date().toLocaleTimeString())
          setError('')
        }
      } catch (failure) {
        if (!controller.signal.aborted) {
          const notFoundMessage = mode === 'bulk' ? 'This bulk batch could not be found.' : 'This simulation run could not be found.'
          setError(failure instanceof Error && failure.message === notFoundMessage
            ? failure.message : 'Saved run requests could not be loaded. Try again.')
        }
      } finally {
        if (!controller.signal.aborted) setRefreshing(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [mode, read, runId])

  function requestPage(page: number, cutoff?: number) {
    setRefreshing(true)
    setRead({ page, cutoff })
  }

  return <div className="page-stack traffic-page">
    <header className="page-heading traffic-heading">
      <div><h1 tabIndex={-1}>Live Traffic &amp; Request History</h1><p className="traffic-lede">{mode === 'bulk' ? 'Bulk batch' : 'Simulation run'} <code>{runId}</code></p></div>
      <Link className="lab-button" href={mode === 'bulk' ? '/testing?mode=bulk' : simulationControlsHref}>{mode === 'bulk' ? 'Bulk analysis' : 'Simulation controls'}</Link>
    </header>
    {mode === 'simulation' && <SimulationTrafficNav view="history" runId={runId} />}
    <section className="traffic-panel" aria-busy={refreshing}>
      <div className="traffic-panel-heading">
        <div><h2>Request History</h2><p>Saved predictions for this {mode === 'bulk' ? 'batch' : 'run'}.</p></div>
        <button className="traffic-refresh-button" type="button" disabled={refreshing}
          onClick={() => error ? requestPage(read.page, read.cutoff) : requestPage(1)}>{error ? 'Retry' : 'Refresh'}</button>
      </div>
      {refreshing && <p className="traffic-state" role="status">Loading saved requests…</p>}
      {error && <p className="traffic-state" role="status">{error} {records && `Showing the last confirmed results from ${readAt}.`}</p>}
      {!refreshing && !error && records && !records.rows.length && <p className="traffic-state">No saved requests for this {mode === 'bulk' ? 'batch' : 'run'}.</p>}
      {!!records?.rows.length && <div className="traffic-table-scroll" tabIndex={0} aria-label="Scrollable request records">
        <table className="traffic-table">
          <caption className="sr-only">{mode === 'bulk' ? 'Saved bulk predictions' : 'Saved simulation predictions'}</caption>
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
      {records && <div className="traffic-pagination">
        <span>{records.matching_count} saved requests{records.total_pages > 0 ? ` · Page ${records.page} of ${records.total_pages}` : ''}</span>
        <div>
          <button type="button" className="traffic-page-button" disabled={refreshing || records.page <= 1} onClick={() => requestPage(records.page - 1, records.as_of_commit_seq)}>Previous</button>
          <button type="button" className="traffic-page-button" disabled={refreshing || records.page >= records.total_pages} onClick={() => requestPage(records.page + 1, records.as_of_commit_seq)}>Next</button>
        </div>
      </div>}
    </section>
  </div>
}
