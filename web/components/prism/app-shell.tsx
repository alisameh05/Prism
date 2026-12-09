'use client'

import { createContext, useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { LayoutGroup, MotionConfig, motion, useReducedMotion } from 'motion/react'
import {
  BarChart3,
  ChevronRight,
  FlaskConical,
  HardDrive,
  LayoutDashboard,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Radio,
  ShieldAlert,
  X,
} from 'lucide-react'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { SimulationSession, SimulationStatusLink } from '@/components/prism/simulation-session'
import { PrismMark } from '@/components/prism/prism-mark'
import { AnimatedThemeToggler } from '@/components/magicui/animated-theme-toggler'
import { Tooltip, TooltipPopup, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { discoverModels, modelFamilies, type ModelAvailability, type ModelDiscovery, type ModelId } from '@/lib/prism/model-discovery'
import { prismDuration, prismEase, prismSpring } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

export const primaryNavigation = [
  { label: 'Overview', href: '/', icon: LayoutDashboard },
  { label: 'Live Traffic & Request History', href: '/traffic', icon: Radio },
  { label: 'Threat Analysis', href: '/threats', icon: ShieldAlert },
  { label: 'Testing Lab', href: '/testing', icon: FlaskConical },
  { label: 'Model Benchmark', href: '/benchmark', icon: BarChart3 },
] as const

const checking = { status: 'loading', message: 'Checking model availability…' } as const
const SIDEBAR_KEY = 'prism-sidebar-collapsed'

export const ModelSelectionContext = createContext<{
  selectedModel: ModelAvailability | null
  availableModels: readonly ModelAvailability[]
  unavailableReason: string | null
  /** Whether model discovery is still running, finished, or failed. */
  discoveryStatus: ModelDiscovery['status']
  checkAvailability: () => Promise<void>
  /** Choose a ready model. The Testing Lab and the Overview snapshot are the only pickers. */
  selectModel: (id: ModelId) => void
}>({
  selectedModel: null,
  availableModels: [],
  unavailableReason: checking.message,
  discoveryStatus: 'loading',
  checkAvailability: async () => {},
  selectModel: () => {},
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

function detailLabel(pathname: string | null) {
  if (pathname?.startsWith('/traffic/requests/')) return 'Request detail'
  if (pathname?.startsWith('/threats/alerts/')) return 'Alert detail'
  return null
}

function NavigationLinks({ onNavigate, collapsed = false, scope }: { onNavigate?: () => void; collapsed?: boolean; scope: string }) {
  const pathname = usePathname()
  const active = activeHref(pathname)

  return (
    <LayoutGroup id={scope}>
      <nav aria-label="Primary navigation" className="prism-nav">
        {primaryNavigation.map(({ href, label, icon: Icon }) => {
          const selected = href === active
          const link = (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={selected ? 'page' : undefined}
              aria-label={collapsed ? label : undefined}
              className={cn('prism-nav-link', selected && 'is-active')}
            >
              {selected && <motion.span layoutId="nav-highlight" className="prism-nav-highlight" transition={prismSpring.glide} aria-hidden="true" />}
              <Icon aria-hidden="true" />
              <span className="prism-nav-label">{label}</span>
            </Link>
          )
          if (!collapsed) return link
          return (
            <Tooltip key={href}>
              <TooltipTrigger render={link} />
              <TooltipPopup>{label}</TooltipPopup>
            </Tooltip>
          )
        })}
      </nav>
    </LayoutGroup>
  )
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const [menuOpen, setMenuOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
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
    try { setCollapsed(localStorage.getItem(SIDEBAR_KEY) === 'true') } catch { /* keep expanded */ }
  }, [])

  // The saved collapsed state is applied without motion on load; only a user's toggle animates.
  const [sidebarAnimates, setSidebarAnimates] = useState(false)
  const reduceMotion = useReducedMotion()

  const toggleCollapsed = () => setCollapsed((value) => {
    setSidebarAnimates(true)
    try { localStorage.setItem(SIDEBAR_KEY, String(!value)) } catch { /* the choice lasts this visit only */ }
    return !value
  })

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
  const section = primaryNavigation.find(({ href }) => href === activeHref(pathname)) ?? primaryNavigation[0]
  const detail = detailLabel(pathname)
  const SectionIcon = section.icon
  const selectModel = useCallback((id: ModelId) => {
    if (availableModels.some((model) => model.id === id && model.status === 'ready')) setSelectedId(id)
  }, [availableModels])

  return (
    <MotionConfig reducedMotion="user">
    <TooltipProvider delay={300}>
    <SimulationSession>
    <ModelSelectionContext.Provider value={{ selectedModel, availableModels, unavailableReason, discoveryStatus: discovery.status, checkAvailability, selectModel }}>
    <div className="prism-app-shell" data-sidebar={collapsed ? 'collapsed' : 'expanded'} data-sidebar-animates={sidebarAnimates ? '' : undefined}>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <motion.aside
        id="prism-sidebar"
        className="prism-sidebar"
        aria-label="Workspace sidebar"
        initial={false}
        animate={{ width: collapsed ? 72 : 276 }}
        transition={sidebarAnimates && !reduceMotion ? { duration: prismDuration.base, ease: prismEase.inOut } : { duration: 0 }}
      >
        <div className="sidebar-top">
          <Link className="prism-wordmark" href="/" aria-label="Prism home">
            <PrismMark className="prism-mark" />
            <span className="prism-wordmark-text">Prism</span>
          </Link>
        </div>
        <NavigationLinks collapsed={collapsed} scope="sidebar" />
        <button
          type="button"
          className="sidebar-collapse"
          aria-controls="prism-sidebar"
          aria-expanded={!collapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          onClick={toggleCollapsed}
        >
          {collapsed ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
          <span className="sidebar-collapse-label">Collapse</span>
        </button>
        <div className="sidebar-footnote">
          <HardDrive aria-hidden="true" />
          <div className="sidebar-footnote-copy"><strong>Local analysis</strong><span>Evidence stays on this device</span></div>
        </div>
      </motion.aside>

      <div className="prism-workspace">
        <header className="prism-header">
          <div className="header-bar">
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
              <PrismMark className="prism-mark" />
            </Link>
            <p className="header-context">
              <SectionIcon aria-hidden="true" />
              <span className="header-section">{section.label}</span>
              {detail && <><ChevronRight aria-hidden="true" className="header-crumb-sep" /><span className="header-detail">{detail}</span></>}
            </p>
            <div className="header-controls">
              <SimulationStatusLink />
              <div className="header-status" aria-label="Local service status">
                <StatusIndicator status={serviceStatus} label={serviceLabel} compact />
              </div>
              <AnimatedThemeToggler />
            </div>
          </div>
        </header>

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
            <PrismMark className="prism-mark" /><span className="prism-wordmark-text">Prism</span>
          </Link>
          <button className="icon-button" type="button" aria-label="Close navigation menu" onClick={() => setMenuOpen(false)}>
            <X aria-hidden="true" />
          </button>
        </div>
        <NavigationLinks onNavigate={() => setMenuOpen(false)} scope="mobile" />
        <div className="mobile-nav-status">
          <StatusIndicator status={serviceStatus} label={serviceLabel} />
          <AnimatedThemeToggler />
        </div>
      </dialog>
    </div>
    </ModelSelectionContext.Provider>
    </SimulationSession>
    </TooltipProvider>
    </MotionConfig>
  )
}
