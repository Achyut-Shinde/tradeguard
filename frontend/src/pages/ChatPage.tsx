import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate, useParams } from 'react-router'
import { ArrowDown, ArrowUp, Check, Copy, Square } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api, streamMessage, type ChatMessage, type ReportRef } from '../lib/api'
import { Mark } from '../components/Sidebar'
import { Button } from '../components/ui/Button'
import { Spotlight } from '../components/ui/Spotlight'
import ReportCard from '../components/chat/ReportCard'

// The 3D hero loads separately so the chat itself opens instantly.
const AmbientNetwork = lazy(() => import('../graph/AmbientNetwork'))

type Pending = {
  chatId: string
  baseMessages: ChatMessage[]
  user: string
  text: string
  status: string
  reports: ReportRef[]
  streaming: boolean
  error: string
  controller: AbortController
}
let pending: Pending | null = null
const listeners = new Set<() => void>()
function update(value: Pending | null) {
  pending = value
  listeners.forEach((fn) => fn())
}
function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}
const prompts = [
  ['Ownership', 'Who owns Bank GPB JSC, and are any owners sanctioned?'],
  ['Sanctions', 'Is Myanmar Yatai on any sanction list?'],
  ['Network', 'How many vessels are owned by sanctioned companies?'],
  ['Report', 'Create a full report on Aberdeen Group, UK.'],
]
function AssistantMessage({
  message,
  reports,
  streaming = false,
}: {
  message: ChatMessage
  reports: ReportRef[]
  streaming?: boolean
}) {
  const [copied, setCopied] = useState(false),
    reduced = useReducedMotion()
  return (
    <motion.article
      initial={reduced ? false : { opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className="assistant-message group relative"
    >
      <div className="assistant-mark">
        <Mark className="text-accent" />
      </div>
      <div className="markdown">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            td: ({ children, ...props }) => (
              <td
                {...props}
                className={
                  typeof children === 'string' && /^\s*[\d.,%+−–-]+\s*$/.test(children) ? 'num' : undefined
                }
              >
                {children}
              </td>
            ),
          }}
        >
          {message.content}
        </ReactMarkdown>
        {streaming && message.content && <span className="stream-caret" aria-label="Response in progress" />}
      </div>
      {reports.map((r) => (
        <ReportCard key={r.deal_id} id={r.deal_id} />
      ))}
      {message.content && (
        <button
          aria-label={copied ? 'Copied' : 'Copy response'}
          className="copy-action mt-3 rounded p-1.5 text-faint hover:bg-surface-2 hover:text-text"
          onClick={() => {
            navigator.clipboard
              .writeText(message.content)
              .then(() => {
                setCopied(true)
                window.setTimeout(() => setCopied(false), 1500)
              })
              .catch(() => {})
          }}
        >
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
      )}
    </motion.article>
  )
}
export default function ChatPage() {
  const { chatId } = useParams(),
    navigate = useNavigate(),
    qc = useQueryClient()
  const location = useLocation()
  const state = useSyncExternalStore(subscribe, () => pending)
  const active = state?.chatId === chatId ? state : null
  const chat = useQuery({
    queryKey: ['chat', chatId],
    queryFn: () => api.getChat(chatId!),
    enabled: !!chatId,
  })
  const [text, setText] = useState(''),
    [creating, setCreating] = useState(false),
    [createError, setCreateError] = useState(''),
    [away, setAway] = useState(false)
  const scroll = useRef<HTMLDivElement>(null),
    textarea = useRef<HTMLTextAreaElement>(null),
    reduced = useReducedMotion()
  useEffect(() => {
    document.title = chat.data?.title ? `${chat.data.title} · TradeGuard` : 'TradeGuard'
    return () => {
      document.title = 'TradeGuard'
    }
  }, [chat.data?.title])
  useEffect(() => {
    const prefill = (location.state as { prefill?: unknown } | null)?.prefill
    if (!chatId && typeof prefill === 'string') {
      setText(prefill)
      navigate(location.pathname, { replace: true, state: null })
    }
  }, [chatId, location, navigate])
  useLayoutEffect(() => {
    if (textarea.current) {
      textarea.current.style.height = 'auto'
      textarea.current.style.height = `${Math.min(textarea.current.scrollHeight, 192)}px`
    }
  }, [text])
  useEffect(() => {
    if (!away && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [chat.data, active?.text, active?.status, away])
  async function send(content: string, retry = false) {
    const value = content.trim()
    if (!value || creating || pending?.streaming) return
    setCreateError('')
    setText('')
    let id = chatId
    if (!id) {
      setCreating(true)
      try {
        const created = await api.createChat()
        id = created.id
        navigate(`/c/${id}`, { replace: true })
        qc.invalidateQueries({ queryKey: ['chats'] })
      } catch {
        setCreateError('Could not start a conversation. Please try again.')
        setText(value)
        return
      } finally {
        setCreating(false)
      }
    }
    const controller = new AbortController()
    const currentId = id
    update({
      chatId: currentId,
      baseMessages: chat.data?.messages ?? [],
      user: value,
      text: '',
      status: 'Working…',
      reports: [],
      streaming: true,
      error: '',
      controller,
    })
    setAway(false)
    if (retry) qc.invalidateQueries({ queryKey: ['chat', currentId] })
    let done = false
    try {
      await streamMessage(
        currentId,
        value,
        (event) => {
          if (!pending || pending.controller !== controller) return
          const p = pending
          if (event.type === 'status') update({ ...p, status: event.label })
          if (event.type === 'token') update({ ...p, text: p.text + event.text })
          if (event.type === 'report')
            update({
              ...p,
              reports: [...p.reports.filter((r) => r.deal_id !== event.report.deal_id), event.report],
            })
          if (event.type === 'error') update({ ...p, error: event.message, streaming: false })
          if (event.type === 'done') {
            done = true
            update({ ...p, text: event.answer || p.text, streaming: false })
            qc.invalidateQueries({ queryKey: ['chats'] })
            qc.invalidateQueries({ queryKey: ['chat', currentId] }).then(() => {
              if (pending?.controller === controller && !pending.error) update(null)
            })
          }
        },
        controller.signal,
      )
      if (!done && pending?.controller === controller && pending.streaming)
        update({ ...pending, streaming: false, error: 'The response ended before it was complete.' })
    } catch {
      if (pending?.controller === controller)
        update({
          ...pending,
          streaming: false,
          error: controller.signal.aborted ? 'Response stopped.' : 'Could not reach the assistant.',
        })
    }
  }
  const messages = active?.baseMessages ?? chat.data?.messages ?? []
  const latest = new Map<string, number>()
  messages.forEach((m, i) => m.reports.forEach((r) => latest.set(r.deal_id, i)))
  active?.reports.forEach((r) => latest.set(r.deal_id, messages.length))
  return (
    <div className="flex h-full flex-col">
      <div
        ref={scroll}
        className="min-h-0 flex-1 overflow-y-auto"
        onScroll={(e) => {
          const el = e.currentTarget
          setAway(el.scrollHeight - el.scrollTop - el.clientHeight > 100)
        }}
      >
        {!chatId && !active ? (
          <div className="empty-wrap">
            <div className="ambient-wrap" aria-hidden="true">
              <Suspense fallback={null}>
                <AmbientNetwork className="ambient-network" />
              </Suspense>
            </div>
            <div className="hero-content">
              <div className="eyebrow hero-eyebrow">
                <span className="live-dot" /> Ownership &amp; sanctions intelligence
              </div>
              <h1 className="hero-title" aria-label="Who's really behind your supplier?">
                {[
                  ["Who's", 'really', 'behind'],
                  ['your', 'supplier?'],
                ].map((line, lineIndex) => (
                  <span className="hero-line" key={lineIndex}>
                    {line.map((word, wordIndex) => (
                      <motion.span
                        key={word}
                        className={word === 'supplier?' ? 'hero-accent' : ''}
                        initial={reduced ? false : { opacity: 0, y: 22, filter: 'blur(8px)' }}
                        animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                        transition={{ duration: 0.65, delay: (lineIndex * 3 + wordIndex) * 0.06 }}
                      >
                        {word}{' '}
                      </motion.span>
                    ))}
                  </span>
                ))}
              </h1>
              <p className="hero-subtitle">
                Ask about any company, who owns it, and which sanction lists it touches. Reports on request.
              </p>
              <div className="prompt-grid">
                {prompts.map(([label, prompt], index) => (
                  <motion.div
                    key={label}
                    initial={reduced ? false : { opacity: 0, y: 16 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.45, delay: 0.3 + index * 0.06 }}
                  >
                    <Spotlight
                      as="button"
                      onClick={() => send(prompt)}
                      disabled={creating}
                      className="prompt-card group text-left"
                    >
                      <span className="prompt-top">
                        <span className="eyebrow">{label}</span>
                        <span className="prompt-index">0{index + 1}</span>
                      </span>
                      <span className="prompt-text">{prompt}</span>
                      <span className="prompt-arrow" aria-hidden="true">
                        ↗
                      </span>
                    </Spotlight>
                  </motion.div>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="conversation-column">
            {chat.isLoading && !active && <p className="text-sm text-faint">Loading conversation…</p>}
            {chat.isError && !active && (
              <p className="text-sm text-muted">Could not load this conversation.</p>
            )}
            {messages.map((m, i) =>
              m.role === 'user' ? (
                <motion.div
                  key={m.id}
                  initial={reduced ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.18 }}
                  className="user-message"
                >
                  {m.content}
                </motion.div>
              ) : (
                <AssistantMessage
                  key={m.id}
                  message={m}
                  reports={m.reports.filter((r) => latest.get(r.deal_id) === i)}
                />
              ),
            )}
            {active && (
              <>
                <div className="user-message">{active.user}</div>
                <AssistantMessage
                  message={{
                    id: -1,
                    role: 'assistant',
                    content: active.text,
                    created_at: '',
                    reports: active.reports,
                  }}
                  reports={active.reports}
                  streaming={active.streaming}
                />
                {active.streaming && !active.text && (
                  <div className="status-line">
                    <span className="status-shimmer">Processing</span>
                    <span className="status-separator"> / </span> {active.status}
                    {active.status === 'Preparing your report' && (
                      <span className="text-faint"> · this takes about half a minute</span>
                    )}
                  </div>
                )}
                {active.error && (
                  <div className="text-sm text-muted" role="alert">
                    {active.error}{' '}
                    <button className="ml-2 text-accent" onClick={() => send(active.user, true)}>
                      Try again
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
      <div className={`composer-area ${!chatId && !active ? 'composer-empty' : ''}`}>
        {away && (
          <button
            className="jump-pill"
            onClick={() => {
              if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
              setAway(false)
            }}
          >
            <ArrowDown size={14} /> Jump to latest
          </button>
        )}
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault()
            send(text)
          }}
        >
          <textarea
            ref={textarea}
            rows={1}
            maxLength={2000}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                send(text)
              }
            }}
            placeholder="Ask about a supplier or owner…"
            aria-label="Message"
          />
          <div className="flex items-center gap-3">
            {text.length > 1600 && (
              <span className="font-mono text-[11px] text-faint">{text.length}/2000</span>
            )}
            {active?.streaming ? (
              <Button type="button" variant="secondary" size="sm" onClick={() => active.controller.abort()}>
                <Square size={13} />
                Stop
              </Button>
            ) : (
              <Button
                type="submit"
                variant="primary"
                aria-label="Send message"
                disabled={!text.trim() || creating || !!pending?.streaming}
                className="!h-9 !min-h-9 !w-9 !px-0"
              >
                <ArrowUp size={18} />
              </Button>
            )}
          </div>
        </form>
        {createError && (
          <p className="mt-2 text-xs text-blocked" role="alert">
            {createError}
          </p>
        )}
        <p className="mt-3 text-center text-xs text-faint">
          Answers come from sanction and ownership records. Always confirm before acting.
        </p>
      </div>
    </div>
  )
}
