// Typed API client. All types come from the generated OpenAPI schema (`npm run gen:api`); never hand-write them.
import type { components } from './schema'

export type Schemas = components['schemas']
export type RunView = Schemas['RunView']
/** A resolved component of any type (table, bar_chart, line_chart, metric_cards, breakdown). */
export type ResolvedTable = Schemas['ResolvedTable']
export type ComponentType = ResolvedTable['type']
export type ChartSeries = Schemas['ChartSeries']
export type MetricCard = Schemas['MetricCard']
export type SourceRef = Schemas['SourceRef']
export type LimitationView = Schemas['LimitationView']
export type TraceEvent = Schemas['TraceEvent']
export type Hub = Schemas['Hub']
export type ResolvedColumn = Schemas['ResolvedColumn']
export type ResolvedRow = Schemas['ResolvedRow']
export type Cell = Schemas['Cell']
export type Conversation = Schemas['Conversation']
export type ConversationSummary = Schemas['ConversationSummary']
export type ConversationDetail = Schemas['ConversationDetail']
export type HealthResponse = Schemas['HealthResponse']
export type HazardCode = Schemas['HazardCode']
// Live progress (M12, D74 U21)
export type ProgressView = Schemas['ProgressView']
export type ProgressStep = Schemas['ProgressStep']
// Alerts (D70, bonus A1)
export type AlertsView = Schemas['AlertsView']
export type AlertCheckResult = Schemas['AlertCheckResult']
export type AlertRuleStatus = Schemas['AlertRuleStatus']
export type AlertEvent = Schemas['AlertEvent']
export type AlertHubState = Schemas['AlertHubState']
export type AlertMetricView = Schemas['AlertMetricView']
export type AlertChange = Schemas['AlertChange']
export type AlertRankCause = Schemas['AlertRankCause']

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
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** The backend could not be reached: a failed fetch, or a gateway status from the dev proxy or a reverse
 * proxy in front of the API (as opposed to an error response from the API itself). */
export function isNetworkError(err: unknown): boolean {
  return (
    err instanceof TypeError || (err instanceof ApiError && [502, 503, 504].includes(err.status))
  )
}

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  hubs: () => request<Hub[]>('/api/hubs'),
  createConversation: (title?: string) =>
    request<Conversation>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify(title ? { title } : {}),
    }),
  listConversations: () => request<ConversationSummary[]>('/api/conversations?limit=200'),
  getConversation: (conversationId: string) =>
    request<ConversationDetail>(`/api/conversations/${encodeURIComponent(conversationId)}`),
  renameConversation: (conversationId: string, title: string) =>
    request<Conversation>(`/api/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
  deleteConversation: (conversationId: string) =>
    request<void>(`/api/conversations/${encodeURIComponent(conversationId)}`, { method: 'DELETE' }),
  sendMessage: (conversationId: string, text: string) =>
    request<RunView>(`/api/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),
  /** The running run's steps so far (D74 U21): polled while sendMessage is pending; never answer content. */
  progress: (conversationId: string) =>
    request<ProgressView>(`/api/conversations/${encodeURIComponent(conversationId)}/progress`),
  // Alerts (D70): deterministic rule checks, no model request
  alerts: (limit = 50) => request<AlertsView>(`/api/alerts?limit=${limit}`),
  checkAlerts: () => request<AlertCheckResult>('/api/alerts/check', { method: 'POST' }),
}
