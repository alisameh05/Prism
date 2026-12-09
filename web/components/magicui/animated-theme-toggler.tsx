'use client'

// Adapted from Magic UI Animated Theme Toggler (MIT) — https://magicui.design/docs/components/animated-theme-toggler
// Prism changes: follows the OS until the operator picks a theme, stores the override under
// PRISM_THEME_KEY, keeps only the circle reveal, and switches instantly under reduced motion.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Moon, Sun } from 'lucide-react'
import { flushSync } from 'react-dom'
import { applyTheme, readStoredTheme, storeTheme, type PrismTheme } from '@/lib/prism/theme'
import { prismDuration } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

export function AnimatedThemeToggler({ className, ...props }: React.ComponentPropsWithoutRef<'button'>) {
  const [isDark, setIsDark] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const busy = useRef(false)

  useEffect(() => {
    const sync = () => setIsDark(document.documentElement.classList.contains('dark'))
    sync()
    const observer = new MutationObserver(sync)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })

    const media = matchMedia('(prefers-color-scheme: dark)')
    const followSystem = () => { if (!readStoredTheme()) applyTheme(media.matches ? 'dark' : 'light') }
    media.addEventListener('change', followSystem)
    return () => { observer.disconnect(); media.removeEventListener('change', followSystem) }
  }, [])

  const toggle = useCallback(() => {
    const button = buttonRef.current
    if (!button || busy.current) return
    const next: PrismTheme = isDark ? 'light' : 'dark'
    const commit = () => { applyTheme(next); storeTheme(next); setIsDark(next === 'dark') }

    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reduce || typeof document.startViewTransition !== 'function') { commit(); return }

    const { top, left, width, height } = button.getBoundingClientRect()
    const x = left + width / 2
    const y = top + height / 2
    const w = window.innerWidth
    const h = window.innerHeight
    const radius = Math.hypot(Math.max(x, w - x), Math.max(y, h - y))
    const at = `${(x / w) * 100}% ${(y / h) * 100}%`
    const to = `${(radius / (Math.hypot(w, h) / Math.SQRT2)) * 100}%`

    busy.current = true
    const root = document.documentElement
    root.dataset.themeTransition = 'active'
    const transition = document.startViewTransition(() => { flushSync(commit) })
    transition.ready.then(() => {
      root.animate(
        { clipPath: [`circle(0% at ${at})`, `circle(${to} at ${at})`] },
        { duration: prismDuration.theme * 1000, easing: 'cubic-bezier(0.65, 0, 0.35, 1)', pseudoElement: '::view-transition-new(root)' },
      )
    }).catch(() => {})
    transition.finished.finally(() => { busy.current = false; delete root.dataset.themeTransition }).catch(() => {})
  }, [isDark])

  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={toggle}
      className={cn('prism-theme-toggle', className)}
      aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
      {...props}
    >
      {isDark ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
    </button>
  )
}
