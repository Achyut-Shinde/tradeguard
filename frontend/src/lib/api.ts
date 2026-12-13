/* Typed client for the TradeGuard web API. The browser only calls /api/* (proxied to the backend's /web/*). */

export type Verdict = 'BLOCKED' | 'REVIEW' | 'CLEAR'

export interface Account {
  email: string
  role: 'admin' | 'user'
}

/** Fired when the session ends (expired or signed out elsewhere); the app returns to the sign-in page. */
export const SIGNED_OUT = 'tg:signed-out'
function signedOut() {
  window.dispatchEvent(new Event(SIGNED_OUT))
}

export interface ChatSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  owner: string // account that started the chat ('' for chats from before sign-in)
}

export interface ReportRef {
  deal_id: string
  status: 'awaiting_officer' | 'done' | string
  verdict: Verdict | null
}

export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  created_at: string
  reports: ReportRef[]
}

export interface ChatDetail extends ChatSummary {
  messages: ChatMessage[]
}

export interface ChatSearchHit {
  chat_id: string
  chat_title: string
  snippet: string
  score: number
}

export interface ReportCard {
  deal_id: string
  status: 'awaiting_officer' | 'done'
  supplier: string
  verdict: Verdict
  risk_score: number
  final_verdict: Verdict | null
  summary: string
  reasons: string[]
  node_id: string | null // for "Explore in graph"
  pdf_url: string | null // set once the report is done
}

export interface GraphNode {
  id: string
  label: string
  kind: string // Company, Person, Vessel, Organization, …
  group: 'sanctioned' | 'blocked' | 'review' | 'other'
  weight: number // number of links (drives node size)
}

export interface GraphLink {
  source: string
  target: string
  share: string // e.g. "51%", "25–50%", "" when unknown
}

export interface GraphData {
  nodes: GraphNode[]
  links: GraphLink[]
}

export interface Health {
  status: 'ok' | 'degraded'
  records: number
  assistant: boolean
}

/** Server-sent events from POST /api/chats/{id}/stream */
export type StreamEvent =
  | { type: 'status'; label: string }
  | { type: 'token'; text: string }
  | { type: 'report'; report: ReportRef }
  | { type: 'done'; message_id: number; title: string; answer: string }
  | { type: 'error'; message: string }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (res.status === 401 && !path.startsWith('/auth/')) signedOut()
  if (!res.ok) {
    let message = 'Something went wrong. Please try again.'
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') message = body.detail
    } catch {
      /* keep default */
    }
    throw new ApiError(res.status, message)
  }
  return res.json() as Promise<T>
}

export const api = {
  /** The signed-in account, or null when nobody is signed in. */
  me: () =>
    request<Account>('/auth/me').catch((e) => {
      if (e instanceof ApiError && e.status === 401) return null
      throw e
    }),
  login: (email: string, password: string) =>
    request<Account>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) }),
  logout: () => request<{ signed_out: boolean }>('/auth/logout', { method: 'POST', body: '{}' }),

  health: () => request<Health>('/health'),

  listChats: () => request<ChatSummary[]>('/chats'),
  createChat: () => request<ChatSummary>('/chats', { method: 'POST', body: '{}' }),
  getChat: (id: string) => request<ChatDetail>(`/chats/${encodeURIComponent(id)}`),
  renameChat: (id: string, title: string) =>
    request<ChatSummary>(`/chats/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
  deleteChat: (id: string) =>
    request<{ deleted: boolean }>(`/chats/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  searchChats: (q: string) => request<ChatSearchHit[]>(`/chats/search?q=${encodeURIComponent(q)}`),

  report: (dealId: string) => request<ReportCard>(`/reports/${encodeURIComponent(dealId)}`),
  decide: (
    dealId: string,
    body: { action: 'approve' | 'override'; final_verdict?: Verdict; reason?: string },
  ) =>
    request<ReportCard>(`/reports/${encodeURIComponent(dealId)}/decision`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  pdfUrl: (dealId: string) => `/api/reports/${encodeURIComponent(dealId)}/pdf`,

  graphOverview: () => request<GraphData>('/graph/overview'),
  graphFocus: (nodeId: string) => request<GraphData>(`/graph/focus?node=${encodeURIComponent(nodeId)}`),
  graphSearch: (q: string) => request<GraphNode[]>(`/graph/search?q=${encodeURIComponent(q)}`),
}

/**
 * Send one message and read the answer as it streams.
 * Calls onEvent for every server event; resolves when the stream ends.
 */
export async function streamMessage(
  chatId: string,
  content: string,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`/api/chats/${encodeURIComponent(chatId)}/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ content }),
    signal,
  })
  if (res.status === 401) signedOut()
  if (!res.ok || !res.body) {
    let message = 'The assistant is unavailable right now.'
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') message = body.detail
    } catch {
      /* keep default */
    }
    onEvent({ type: 'error', message })
    return
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) !== -1) {
      const raw = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      const data = raw
        .split('\n')
        .filter((l) => l.startsWith('data:'))
        .map((l) => l.slice(5).trimStart())
        .join('\n')
      if (data) {
        try {
          onEvent(JSON.parse(data) as StreamEvent)
        } catch {
          /* ignore malformed event */
        }
      }
    }
  }
}
