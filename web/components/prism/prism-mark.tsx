/** Prism's mark: one neutral ray enters a prism and leaves as the three model bands. */
export function PrismMark({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 28 28" aria-hidden="true" focusable="false">
      <path d="M1.5 15.5H9.2" stroke="var(--prism-color-body)" strokeWidth="1.6" strokeLinecap="round" fill="none" />
      <path d="M8 22.5 13.5 5.5 19 22.5Z" stroke="var(--prism-color-ink)" strokeWidth="1.6" strokeLinejoin="round" fill="var(--prism-color-surface)" />
      <path d="M16.6 13.4 26.5 9" stroke="var(--prism-color-model-lr)" strokeWidth="1.8" strokeLinecap="round" fill="none" />
      <path d="M17 15.3 26.5 15.3" stroke="var(--prism-color-model-dt)" strokeWidth="1.8" strokeLinecap="round" fill="none" />
      <path d="M17.4 17.2 26.5 21.6" stroke="var(--prism-color-model-ann)" strokeWidth="1.8" strokeLinecap="round" fill="none" />
    </svg>
  )
}
