'use client'

import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { StatusIndicator } from '@/components/prism/status-indicator'
import {
  controlSimulation, findSimulationStart, isActiveSimulation, isMissingRecord, readCurrentSimulation,
  readSimulation, simulationControlsHref, simulationStates, SimulationApiError, startSimulation,
  type SimulationControl, type SimulationRun, type SimulationStart,
} from '@/lib/prism/simulation'

const storageKey = 'prism:simulation'
const rejectedStarts = new Set([
  'INVALID_INPUT', 'UNKNOWN_MODEL', 'OPERATION_KEY_CONFLICT', 'RUN_ALREADY_ACTIVE',
  'MODEL_UNAVAILABLE', 'MODEL_REVISION_MISMATCH', 'SAMPLE_PACK_UNAVAILABLE',
])

type Binding = { start: SimulationStart } | { runId: string } | null
type Status = 'checking' | 'ready' | 'uncertain' | 'retry-start'
type Pending = 'start' | SimulationControl['action']

function writeBinding(value: Binding) {
  if (value) sessionStorage.setItem(storageKey, JSON.stringify(value))
  else sessionStorage.removeItem(storageKey)
}

function useSession() {
  const binding = useRef<Binding>(null)
  const current = useRef<SimulationRun | null>(null)
  const mutating = useRef(false)
  const reading = useRef(false)
  const mutationVersion = useRef(0)
  const [run, setRun] = useState<SimulationRun | null>(null)
  const [status, setStatus] = useState<Status>('checking')
  const [pending, setPending] = useState<Pending | null>(null)
  const [message, setMessage] = useState('')

  const remember = useCallback((value: Binding) => {
    binding.current = value
    try { writeBinding(value) } catch { /* Confirmed snapshots remain readable without storage. */ }
  }, [])

  const confirm = useCallback((snapshot: SimulationRun | null) => {
    if (snapshot?.run_id !== current.current?.run_id || (binding.current && 'start' in binding.current)) {
      remember(snapshot ? { runId: snapshot.run_id } : null)
    }
    current.current = snapshot
    setRun(snapshot)
    setStatus('ready')
  }, [remember])

  const refresh = useCallback(async () => {
    if (reading.current || mutating.current) return
    reading.current = true
    const version = mutationVersion.current
    try {
      const saved = binding.current
      if (saved && 'start' in saved) {
        const snapshot = await findSimulationStart(saved.start.operation_key)
        if (version !== mutationVersion.current) return
        if (snapshot) confirm(snapshot)
        else setStatus('retry-start')
      } else if (saved && (!current.current || isActiveSimulation(current.current))) {
        const snapshot = await readSimulation(saved.runId).catch(async (error: unknown) => {
          if (!isMissingRecord(error)) throw error
          return readCurrentSimulation()
        })
        if (version !== mutationVersion.current) return
        if (!snapshot) remember(null)
        confirm(snapshot)
      } else {
        const snapshot = await readCurrentSimulation()
        if (version !== mutationVersion.current) return
        confirm(!snapshot || isActiveSimulation(snapshot) || !current.current ? snapshot : current.current)
      }
    } catch {
      if (version === mutationVersion.current) setStatus('uncertain')
    } finally {
      reading.current = false
    }
  }, [confirm, remember])

  useEffect(() => {
    try {
      const stored = sessionStorage.getItem(storageKey)
      if (stored) binding.current = JSON.parse(stored) as Binding
    } catch {
      // Reads still work. Mutations require a writable session before dispatch.
    }
    void refresh()
    const timer = window.setInterval(() => { void refresh() }, 1500)
    return () => window.clearInterval(timer)
  }, [refresh])

  async function submitStart(start?: SimulationStart) {
    if (mutating.current || (start ? status !== 'ready' || isActiveSimulation(run) : status !== 'retry-start')) return
    const saved = binding.current
    const input = start ?? (saved && 'start' in saved ? saved.start : null)
    if (!input) return
    try {
      writeBinding({ start: input })
      binding.current = { start: input }
    } catch {
      setMessage('Allow browser session storage before starting a simulation.')
      return
    }
    mutationVersion.current += 1
    mutating.current = true
    setPending('start')
    setMessage('')
    try {
      confirm(await startSimulation(input))
      return true
    } catch (error) {
      setStatus('uncertain')
      if (error instanceof SimulationApiError && rejectedStarts.has(error.code)) {
        remember(current.current ? { runId: current.current.run_id } : null)
        setMessage(error.message)
        return error.code
      }
    } finally {
      setPending(null)
      mutating.current = false
    }
  }

  async function submitControl(control: SimulationControl) {
    if (mutating.current || status !== 'ready' || !run || !isActiveSimulation(run)) return
    mutationVersion.current += 1
    mutating.current = true
    setPending(control.action)
    setMessage('')
    try {
      try {
        const snapshot = await controlSimulation(run.run_id, control)
        confirm(snapshot)
        return snapshot
      } catch (error) {
        // A control has no replay key. Inspect the same run before enabling any action.
        setStatus('uncertain')
        setMessage(error instanceof SimulationApiError && error.code === 'INVALID_RUN_TRANSITION' ? error.message : '')
        const snapshot = await readSimulation(run.run_id)
        confirm(snapshot)
        return snapshot
      }
    } catch {
      setStatus('uncertain')
    } finally {
      setPending(null)
      mutating.current = false
    }
  }

  return { run, status, pending, message, refresh, submitStart, submitControl }
}

const SimulationContext = createContext<ReturnType<typeof useSession> | null>(null)

export function SimulationSession({ children }: { children: React.ReactNode }) {
  const session = useSession()
  return <SimulationContext.Provider value={session}>{children}</SimulationContext.Provider>
}

export function useSimulationSession() {
  const session = useContext(SimulationContext)
  if (!session) throw new Error('SimulationSession is missing.')
  return session
}

export function SimulationStatusLink() {
  const { run, status, pending } = useSimulationSession()
  const pathname = usePathname()
  const active = run && isActiveSimulation(run)
  const label = pending === 'start' ? 'Starting' : status === 'uncertain' && run ? 'Status unconfirmed'
    : status === 'retry-start' ? 'Start needs attention' : run ? simulationStates[run.state] : ''
  const tone = status === 'retry-start' || (status === 'uncertain' && run) ? 'warning'
    : run?.state === 'paused' ? 'information' : 'processing'
  return (
    <div className="header-run" role={pathname === '/testing' ? undefined : 'status'}>
      {(active || pending === 'start' || status === 'retry-start') && (
        <Link className="header-run-link" href={simulationControlsHref} aria-label={`Simulation ${label}. Open simulation controls`}>
          <StatusIndicator status={tone} label={`Simulation · ${label}`} />
        </Link>
      )}
    </div>
  )
}
