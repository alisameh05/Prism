import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { FoundationPage } from '@/components/prism/foundation-page'

export default function NotFound() {
  return <div className="page-stack">
    <FoundationPage title="Page not found" section="404 · NOT FOUND" />
    <div className="flex justify-center">
      <Button render={<Link href="/" />}>Go to Overview</Button>
    </div>
  </div>
}
