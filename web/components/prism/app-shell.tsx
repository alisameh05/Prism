'use client'

import { createContext, useEffect, useRef, useState } from 'react'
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
import { cn } from '@/lib/utils'

export const primaryNavigation = [
  { label: 'Overview', href: '/', icon: LayoutDashboard },
  { label: 'Live Traffic & Request History', href: '/traffic', icon: Radio },
  { label: 'Threat Analysis', href: '/threats', icon: ShieldAlert },
  { label: 'Testing Lab', href: '/testing', icon: FlaskConical },
  { label: 'Model Benchmark', href: '/benchmark', icon: BarChart3 },
] as const

const models = [
  { id: 'logistic_regression', label: 'Logistic Regression' },
  { id: 'decision_tree', label: 'Decision Tree' },
  { id: 'ann', label: 'Artificial Neural Network' },
] as const

export const ModelSelectionContext = createContext<{ selectedModel: string; setSelectedModel: (model: string) => void }>({
  selectedModel: models[0].id,
  setSelectedModel: () => undefined,
})

function activeHref(pathname: string) {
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
  const [selectedModel, setSelectedModel] = useState<string>(models[0].id)
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const hasMountedRef = useRef(false)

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

  return (
    <ModelSelectionContext.Provider value={{ selectedModel, setSelectedModel }}>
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
                value={selectedModel}
                onChange={(event) => setSelectedModel(event.target.value)}
              >
                {models.map((model) => <option key={model.id} value={model.id}>{model.label}</option>)}
              </select>
              <ChevronDown aria-hidden="true" />
            </label>
            <div className="header-status" aria-label="Local service status">
              <StatusIndicator status="unknown" label="Service status unavailable" compact />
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
            <span className="prism-mark" aria-hidden="true">P</span><span>Prism</span>
          </Link>
          <button className="icon-button" type="button" aria-label="Close navigation menu" onClick={() => setMenuOpen(false)}>
            <X aria-hidden="true" />
          </button>
        </div>
        <div className="sidebar-caption">WORKSPACE</div>
        <NavigationLinks onNavigate={() => setMenuOpen(false)} />
        <div className="mobile-nav-status"><StatusIndicator status="unknown" label="Service status unavailable" /></div>
      </dialog>
    </div>
    </ModelSelectionContext.Provider>
  )
}
