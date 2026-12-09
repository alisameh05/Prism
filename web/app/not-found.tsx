import Link from 'next/link'
import { Button } from '@/components/ui/button'

export default function NotFound() {
  return <div className="page-stack not-found">
    <figure className="not-found-figure">
      <svg viewBox="0 0 320 120" aria-hidden="true" focusable="false">
        <path className="not-found-ray" d="M8 60H128" />
        <path className="dispersion-prism" d="M118 96 146 24 174 96Z" />
        <path className="not-found-exit" d="M162 60H312" />
      </svg>
      <figcaption className="prism-figure-caption"><span className="prism-figure-number">Fig. 404</span>No page at this path. The request passed through and found nothing to measure.</figcaption>
    </figure>
    <div className="not-found-copy">
      <h1 tabIndex={-1}>Page not found</h1>
      <p>Check the address, or return to the Overview to pick up the walkthrough.</p>
      <Button render={<Link href="/" />}>Go to Overview</Button>
    </div>
  </div>
}
