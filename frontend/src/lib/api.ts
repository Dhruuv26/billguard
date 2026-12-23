import type { AuditRequest, AuditResult, DisputeResponse, ExtractResponse, Health, SampleInfo } from './types'

const BASE = import.meta.env.VITE_API_BASE ?? ''

export class ApiError extends Error {
  constructor(public code: string, message: string, public status = 0) { super(message) }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let res: Response
  try {
    res = await fetch(BASE + path, init)
  } catch {
    throw new ApiError('network', "Couldn't reach the server. Check your connection and try again.")
  }
  if (!res.ok) {
    let code = 'error', message = `The server returned an error (${res.status}).`
    try {
      const j = await res.json()
      if (j?.error) { code = j.error.code; message = j.error.message }
    } catch { /* not JSON */ }
    throw new ApiError(code, message, res.status)
  }
  return res
}

const json = (body: unknown): RequestInit => ({
  method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
})

export const api = {
  health: async (): Promise<Health> => (await send('/api/health')).json(),
  samples: async (): Promise<SampleInfo[]> => (await send('/api/samples')).json(),
  sample: async (id: string): Promise<ExtractResponse> => (await send(`/api/samples/${encodeURIComponent(id)}`)).json(),
  extract: async (form: FormData): Promise<ExtractResponse> => (await send('/api/extract', { method: 'POST', body: form })).json(),
  audit: async (req: AuditRequest, meta: { backend: string; fellBack: boolean }): Promise<AuditResult> =>
    (await send(`/api/audit?backend=${encodeURIComponent(meta.backend)}&fell_back=${meta.fellBack}`, json(req))).json(),
  dispute: async (req: AuditRequest & { buyer?: string; sender?: string; polish?: boolean }): Promise<DisputeResponse> =>
    (await send('/api/dispute-email', json(req))).json(),
  exportFile: async (kind: 'csv' | 'pdf', req: AuditRequest): Promise<Blob> =>
    (await send(`/api/export/${kind}`, json(req))).blob(),
}
