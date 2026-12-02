// Typed API client. All types come from the generated OpenAPI schema (`npm run gen:api`); never hand-write them.
import type { components } from './schema'

export type Schemas = components['schemas']
export type RunView = Schemas['RunView']
export type ResolvedTable = Schemas['ResolvedTable']
export type ResolvedColumn = Schemas['ResolvedColumn']
export type ResolvedRow = Schemas['ResolvedRow']
export type Cell = Schemas['Cell']
export type Conversation = Schemas['Conversation']
export type HealthResponse = Schemas['HealthResponse']
export type HazardCode = Schemas['HazardCode']

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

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

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  createConversation: (title?: string) =>
    request<Conversation>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify(title ? { title } : {}),
    }),
  sendMessage: (conversationId: string, text: string) =>
    request<RunView>(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
}
