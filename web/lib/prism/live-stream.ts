import { useEffect, useRef, useState } from 'react'

type RunState = 'starting' | 'running' | 'pausing' | 'paused' | 'stopping' | 'stopped' | 'completed' | 'interrupted' | 'failed'

type StreamRow = {
  request_id: string
  analyzed_at: string
  method: string
  endpoint: string | null
  verdict: 'normal' | 'malicious'
  class_id: string
  class_label: string | null
  confidence: number
  inference_time_ms: number
  model_name: string
  model_version: string
  source: 'trained' | 'mock'
}

type LiveBatch = {
  run_id: string | null
  state: RunState | null
  model_id: string | null
  model_version: string | null
  source: 'trained' | 'mock' | null
  rows: StreamRow[]
  next_commit_seq: string
  waiting_count: number
  has_more: boolean
}

type Stream = Omit<LiveBatch, 'run_id' | 'waiting_count'> & { run_id: string; remainingCount: number; refreshedAt: number }
type StreamRead = { requestedRun: string | undefined; stream: Stream | null; failed: boolean }

const terminalStates = new Set<RunState | null>(['stopped', 'completed', 'interrupted', 'failed'])
const pollInterval = 1000
const pausedPollInterval = 3000

async function readLiveStream(runId: string | null, signal: AbortSignal, cursor?: string, countOnly = false): Promise<LiveBatch> {
  const query = new URLSearchParams()
  if (runId) query.set('run_id', runId)
  if (cursor !== undefined) query.set('after_commit_seq', cursor)
  if (countOnly) query.set('count_only', 'true')
  const response = await fetch(`/api/v1/traffic/live${query.size ? `?${query}` : ''}`, { cache: 'no-store', signal })
  if (!response.ok) throw new Error('Live Stream read failed.')
  return JSON.parse(await response.text(), (key, value, context?: { source: string }) => {
    if (key !== 'next_commit_seq') return value
    // Keep the original decimal cursor when SQLite's integer exceeds JavaScript's safe range.
    if (Number.isSafeInteger(value)) return String(value)
    if (context?.source && /^\d+$/.test(context.source)) return context.source
    throw new Error('Live Stream cursor could not be read exactly.')
  })
}

export function useLiveStream(requestedRun: string | undefined, visible: boolean, beforeRunChange: () => void) {
  const [read, setRead] = useState<StreamRead>()
  const [pausedRun, setPausedRun] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState(0)
  const runs = useRef(new Map<string, Stream>())
  const latestRun = useRef<string | null>(null)
  const activePoll = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!visible) return
    const controller = new AbortController()
    const { signal } = controller
    activePoll.current = controller
    let timer: ReturnType<typeof setTimeout>

    function publish(stream: Stream | null, failed = false) {
      setRead({ requestedRun, stream, failed })
    }

    async function refresh() {
      if (signal.aborted) return
      const selectedRun = requestedRun ?? latestRun.current
      let stream = selectedRun ? runs.current.get(selectedRun) : undefined
      const paused = selectedRun !== null && pausedRun === selectedRun

      try {
        // Discover the next run only after the selected run has delivered its final page.
        if (!stream || (!requestedRun && !paused && !stream.has_more && terminalStates.has(stream.state))) {
          const { waiting_count: remainingCount, ...bootstrap } = await readLiveStream(requestedRun ?? null, signal)
          if (signal.aborted) return
          const runId = bootstrap.run_id
          if (selectedRun && selectedRun !== runId) beforeRunChange()
          if (!requestedRun) latestRun.current = runId
          if (!runId) {
            publish(null)
          } else {
            // A previously selected run keeps its rows and cursor from before the switch.
            stream = runs.current.get(runId) ?? { ...bootstrap, run_id: runId, remainingCount, refreshedAt: Date.now() }
            runs.current.set(runId, stream)
            publish(stream)
          }
        } else {
          const runId = stream.run_id
          do {
            const { waiting_count: waitingCount, ...page } = await readLiveStream(runId, signal, stream.next_commit_seq, paused)
            if (signal.aborted) return
            if (page.run_id !== runId) throw new Error('Live Stream changed runs during a scoped read.')
            stream = {
              ...page,
              run_id: runId,
              // Preserve newest-first timestamps. Stable sorting keeps equal times in descending commit order.
              rows: paused || page.rows.length === 0 ? stream.rows : [...page.rows.toReversed(), ...stream.rows]
                .sort((left, right) => right.analyzed_at.localeCompare(left.analyzed_at)),
              next_commit_seq: paused ? stream.next_commit_seq : page.next_commit_seq,
              remainingCount: paused ? waitingCount : waitingCount - page.rows.length,
              refreshedAt: Date.now(),
            }
            runs.current.set(runId, stream)
            publish(stream)
          } while (!paused && stream.has_more)
        }
      } catch {
        if (!signal.aborted) publish(stream ?? null, true)
        return
      }
      timer = setTimeout(refresh, paused ? pausedPollInterval : pollInterval)
    }

    void refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [requestedRun, visible, pausedRun, retryCount, beforeRunChange])

  const currentRead = read?.requestedRun === requestedRun ? read : undefined
  const stream = currentRead?.stream
  const paused = stream != null && pausedRun === stream.run_id

  function togglePause() {
    if (!stream) return
    // Abort synchronously so a response already in flight cannot insert rows after the key press.
    activePoll.current?.abort()
    if (!paused) {
      // Freeze the snapshot the operator could see, including any row they were inspecting.
      runs.current.set(stream.run_id, stream)
      if (!requestedRun) latestRun.current = stream.run_id
      setRead(currentRead)
    }
    setPausedRun(paused ? null : stream.run_id)
  }

  return { stream, paused, failed: currentRead?.failed ?? false, togglePause, retry: () => setRetryCount((count) => count + 1) }
}
