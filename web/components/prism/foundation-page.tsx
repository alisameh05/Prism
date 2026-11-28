import { EmptyState } from '@/components/prism/status-indicator'

export function FoundationPage({ title, section }: { title: string; section?: string }) {
  return <div className="page-stack">
    <header className="page-heading">
      <div>
        <p className="eyebrow">{section ?? 'PRISM WORKSPACE'}</p>
        <h1 tabIndex={-1}>{title}</h1>
      </div>
    </header>
    <section className="foundation-placeholder" aria-label={`${title} content area`}>
      <EmptyState
        title="Shared foundation ready"
        detail="Page-specific content is intentionally outside this foundation phase."
      />
    </section>
  </div>
}
