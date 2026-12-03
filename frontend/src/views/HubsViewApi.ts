// Hub management API (M7, D26). Types come only from the generated OpenAPI schema.
// Kept beside HubsView so the hub track does not edit the shared client; it can move into api/client.ts.
import { ApiError, type Schemas } from '../api/client'

export type Hub = Schemas['Hub']
export type HubCandidate = Schemas['HubCandidate']
export type ResolveHubResponse = Schemas['ResolveHubResponse']
export type HubValidation = Schemas['HubValidation']
export type ValidationCheck = Schemas['ValidationCheck']
export type SourceRef = Schemas['SourceRef']

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // non-JSON error body: keep the status text
    }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
})

export const hubsApi = {
  list: (includeArchived: boolean) =>
    request<Hub[]>(`/api/hubs${includeArchived ? '?include_archived=true' : ''}`),
  resolve: (query: string, signal?: AbortSignal) =>
    request<ResolveHubResponse>('/api/hubs/resolve', { ...json('POST', { query }), signal }),
  validate: (candidate: HubCandidate, hubId?: string) =>
    request<HubValidation>(
      '/api/hubs/validate',
      json('POST', hubId ? { candidate, hub_id: hubId } : { candidate }),
    ),
  create: (candidate: HubCandidate, name?: string) =>
    request<Hub>('/api/hubs', json('POST', name ? { candidate, name } : { candidate })),
  rename: (hubId: string, name: string) =>
    request<Hub>(`/api/hubs/${encodeURIComponent(hubId)}`, json('PATCH', { name })),
  /** Relocate; with `name`, the hub is renamed in the same revision (D81 U6: the PATCH takes both). */
  relocate: (hubId: string, candidate: HubCandidate, name?: string) =>
    request<Hub>(
      `/api/hubs/${encodeURIComponent(hubId)}`,
      json('PATCH', name ? { candidate, name } : { candidate }),
    ),
  archive: (hubId: string) =>
    request<Hub>(`/api/hubs/${encodeURIComponent(hubId)}`, { method: 'DELETE' }),
  restore: (hubId: string) =>
    request<Hub>(`/api/hubs/${encodeURIComponent(hubId)}/restore`, { method: 'POST' }),
}

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message
  if (err instanceof TypeError)
    return 'The server could not be reached. Check that the backend is running.'
  return err instanceof Error ? err.message : String(err)
}
