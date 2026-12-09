export const PRISM_THEME_KEY = 'prism-theme'

export type PrismTheme = 'light' | 'dark'

/**
 * Runs before first paint (inlined in the root layout). Applies the stored override, or the
 * operating-system preference when the operator has not chosen one, so no theme flash occurs.
 */
export const prismThemeScript = `(function(){try{var s=localStorage.getItem('${PRISM_THEME_KEY}');var d=s?s==='dark':matchMedia('(prefers-color-scheme: dark)').matches;var r=document.documentElement;r.classList.toggle('dark',d);r.style.colorScheme=d?'dark':'light'}catch(e){}})()`

export function readStoredTheme(): PrismTheme | null {
  try {
    const value = localStorage.getItem(PRISM_THEME_KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null
  }
}

export function storeTheme(theme: PrismTheme) {
  try { localStorage.setItem(PRISM_THEME_KEY, theme) } catch { /* private mode: the choice lasts this visit only */ }
}

export function applyTheme(theme: PrismTheme) {
  const root = document.documentElement
  root.classList.toggle('dark', theme === 'dark')
  root.style.colorScheme = theme
}
