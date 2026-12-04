import { forwardLocalApi } from '@/lib/prism/local-api'

export const config = { api: { bodyParser: false, responseLimit: false } }

export default forwardLocalApi
