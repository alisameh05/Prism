'use client'

import { createContext, useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  Activity,
  BarChart3,
  ChevronDown,
  FlaskConical,
  LayoutDashboard,
  Menu,
  Radio,
  ShieldAlert,
  X,
} from 'lucide-react'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { SimulationSession, SimulationStatusLink } from '@/components/prism/simulation-session'
import { discoverModels, modelFamilies, type ModelAvailability, type ModelDiscovery, type ModelId } from '@/lib/prism/model-discovery'
import { cn } from '@/lib/utils'

export const primaryNavigation = [
  { label: 'Overview', href: '/', icon: LayoutDashboard },
  { label: 'Live Traffic & Request History', href: '/traffic', icon: Radio },
  { label: 'Threat Analysis', href: '/threats', icon: ShieldAlert },
  { label: 'Testing Lab', href: '/testing', icon: FlaskConical },
  { label: 'Model Benchmark', href: '/benchmark', icon: BarChart3 },
] as const

const checking = { status: 'loading', message: 'Checking model availability…' } as const

export const ModelSelectionContext = createContext<{
  selectedModel: ModelAvailability | null
  availableModels: readonly ModelAvailability[]
  unavailableReason: string | null
  checkAvailability: () => Promise<void>
}>({
  selectedModel: null,
  availableModels: [],
  unavailableReason: checking.message,
  checkAvailability: async () => {},
})

function describeUnavailability(discovery: ModelDiscovery, selected?: ModelAvailability) {
  if (discovery.status !== 'ready') return discovery.message
  if (selected) return selected.status === 'unavailable' ? selected.reason : null

  const reason = discovery.models.find((model) => model.status === 'unavailable')?.reason
  return ['No model is ready.', reason, 'Check the installed bundle and restart the local Prism API.'].filter(Boolean).join(' ')
}

function activeHref(pathname: string | null) {
  if (!pathname) return '/'
  if (pathname.startsWith('/traffic/requests/')) return '/traffic'
  if (pathname.startsWith('/threats/alerts/')) return '/threats'
  return primaryNavigation.find(({ href }) => href !== '/' && pathname.startsWith(href))?.href ?? '/'
}

function NavigationLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname()
  const active = activeHref(pathname)

  return (
    <nav aria-label="Primary navigation" className="flex flex-col gap-1">
      {primaryNavigation.map(({ href, label, icon: Icon }) => {
        const selected = href === active
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            aria-current={selected ? 'page' : undefined}
            className={cn('prism-nav-link', selected && 'is-active')}
          >
            <Icon aria-hidden="true" />
            <span>{label}</span>
          </Link>
        )
      })}
    </nav>
  )
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const [menuOpen, setMenuOpen] = useState(false)
  const [selectedId, setSelectedId] = useState<ModelId | null>(null)
  const [discovery, setDiscovery] = useState<ModelDiscovery>(checking)
  const discoveryRequest = useRef<AbortController | null>(null)
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const hasMountedRef = useRef(false)

  const checkAvailability = useCallback(async () => {
    discoveryRequest.current?.abort()
    const request = new AbortController()
    discoveryRequest.current = request
    setDiscovery(checking)
    try {
      const result = await discoverModels(request.signal)
      if (request.signal.aborted) return
      setDiscovery(result)
      if (result.status === 'ready') {
        const trained = result.models.find((model) => model.status === 'ready' && model.source === 'trained')
        const firstReady = trained ?? result.models.find((model) => model.status === 'ready')
        setSelectedId((previous) => previous ?? firstReady?.id ?? null)
      }
    } catch {
      if (!request.signal.aborted) {
        setDiscovery({ status: 'failed', message: 'Model availability could not be checked. Check the local Prism API and try again.' })
      }
    }
  }, [])

  useEffect(() => {
    void checkAvailability()
    return () => discoveryRequest.current?.abort()
  }, [checkAvailability])

  useEffect(() => {
    if (!hasMountedRef.current) {
      hasMountedRef.current = true
      return
    }
    document.querySelector<HTMLElement>('main h1')?.focus()
  }, [pathname])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (menuOpen && !dialog.open) dialog.showModal()
    if (!menuOpen && dialog.open) dialog.close()
  }, [menuOpen])

  const availableModels = discovery.status === 'ready' ? discovery.models : []
  const selectedFamily = modelFamilies.find(({ id }) => id === selectedId)
  const confirmedModel = availableModels.find((model) => model.id === selectedId)
  const unavailableReason = describeUnavailability(discovery, confirmedModel)
  const selectedModel: ModelAvailability | null = confirmedModel ??
    (selectedFamily && unavailableReason ? { ...selectedFamily, status: 'unavailable', reason: unavailableReason } : null)
  const serviceStatus = discovery.status === 'ready' ? 'success' : discovery.status === 'loading' ? 'processing' : 'error'
  const serviceLabel = discovery.status === 'ready' ? 'Local API connected' : discovery.status === 'loading' ? 'Checking local API' : 'Local API check failed'

  return (
    <SimulationSession>
    <ModelSelectionContext.Provider value={{ selectedModel, availableModels, unavailableReason, checkAvailability }}>
    <div className="prism-app-shell">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <aside className="prism-sidebar" aria-label="Workspace sidebar">
        <Link className="prism-wordmark" href="/" aria-label="Prism home">
          <span className="prism-mark" aria-hidden="true">P</span>
          <span>Prism</span>
        </Link>
        <div className="sidebar-caption">WORKSPACE</div>
        <NavigationLinks />
        <div className="sidebar-footnote">
          <span className="sidebar-footnote-mark"><Activity aria-hidden="true" /></span>
          <div><strong>Local analysis</strong><span>Evidence stays on this device</span></div>
        </div>
      </aside>

      <div className="prism-workspace">
        <header className="prism-header">
          <button
            ref={menuButtonRef}
            type="button"
            className="icon-button mobile-menu-trigger"
            aria-label="Open navigation menu"
            aria-haspopup="dialog"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(true)}
          >
            <Menu aria-hidden="true" />
          </button>
          <Link className="mobile-wordmark" href="/" aria-label="Prism home">
            <span className="prism-mark" aria-hidden="true">P</span><span>Prism</span>
          </Link>
          <div className="header-context">
            <span className="header-context-label">WORKSPACE</span>
            <span className="header-context-title">Local analysis</span>
          </div>
          <div className="header-controls">
            <label className="model-select-wrap">
              <span className="sr-only">Selected model</span>
              <select
                className="model-select"
                value={selectedId ?? ''}
                aria-describedby="model-availability-status"
                onChange={(event) => {
                  const chosen = availableModels.find((model) => model.id === event.target.value)
                  if (chosen?.status === 'ready') setSelectedId(chosen.id)
                }}
              >
                <option value="" disabled>Select a model</option>
                {modelFamilies.map((family) => {
                  const model = availableModels.find(({ id }) => id === family.id)
                  const detail = model?.status === 'ready'
                    ? model.source === 'mock' ? ' · Development mock' : ' · Trained'
                    : discovery.status === 'loading' ? '' : ' · Unavailable'
                  return <option key={family.id} value={family.id} disabled={model?.status !== 'ready'}>{family.label}{detail}</option>
                })}
              </select>
              <ChevronDown aria-hidden="true" />
            </label>
            <div className="header-status" aria-label="Local service status">
              <StatusIndicator status={serviceStatus} label={serviceLabel} compact />
            </div>
          </div>
        </header>
        <div className="model-availability">
          <p id="model-availability-status" role="status">
            {selectedModel?.status === 'ready'
              ? <>{selectedModel.source === 'mock' ? 'Development mock' : 'Trained model'} · <span>{selectedModel.revision}</span></>
              : <>{discovery.status === 'ready' && selectedModel?.status === 'unavailable' && <strong>{selectedModel.label} unavailable. </strong>}{unavailableReason}{selectedModel?.status === 'unavailable' && availableModels.some((model) => model.status === 'ready') && ' Choose a ready model to continue.'}</>}
          </p>
          <SimulationStatusLink />
          <button
            className="model-recheck"
            type="button"
            aria-disabled={discovery.status === 'loading'}
            onClick={() => { if (discovery.status !== 'loading') void checkAvailability() }}
          >
            Check model availability
          </button>
        </div>

        <main id="main-content" className="prism-main" tabIndex={-1}>
          {children}
        </main>
      </div>

      <dialog
        ref={dialogRef}
        className="mobile-nav-dialog"
        aria-label="Prism navigation"
        onCancel={() => setMenuOpen(false)}
        onClose={() => {
          setMenuOpen(false)
          menuButtonRef.current?.focus()
        }}
      >
        <div className="mobile-nav-header">
          <Link className="prism-wordmark" href="/" onClick={() => setMenuOpen(false)}>
            <span className="prism-mark" aria-hidden="true">P</span><span>Prism</span>
          </Link>
          <button className="icon-button" type="button" aria-label="Close navigation menu" onClick={() => setMenuOpen(false)}>
            <X aria-hidden="true" />
          </button>
        </div>
        <div className="sidebar-caption">WORKSPACE</div>
        <NavigationLinks onNavigate={() => setMenuOpen(false)} />
        <div className="mobile-nav-status"><StatusIndicator status={serviceStatus} label={serviceLabel} /></div>
      </dialog>
    </div>
    </ModelSelectionContext.Provider>
    </SimulationSession>
  )
}
