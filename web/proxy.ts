import { guardDashboardRequest } from '@/lib/prism/local-api'

export function proxy(request: Request) {
  return guardDashboardRequest(request)
}
