import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate, useParams } from 'react-router'
import { LogOut, MoreHorizontal, Moon, Network, PanelLeftClose, Plus, Search, Sun } from 'lucide-react'
import { api, type ChatSummary } from '../lib/api'
import { useAccount, useSignOut } from '../lib/account'
import { motion } from 'motion/react'
import { spotlightMove } from './ui/Spotlight'
import { Button } from './ui/Button'

export function Mark({ className = '' }: { className?: string }) {
  return (
    <svg className={className} width="25" height="25" viewBox="0 0 25 25" fill="none" aria-hidden="true">
      <path d="M5 18 12 6l8 10" stroke="currentColor" strokeWidth="1.3" />
      <circle cx="5" cy="18" r="2.5" fill="currentColor" />
      <circle cx="12" cy="6" r="2.5" fill="currentColor" />
      <circle cx="20" cy="16" r="2.5" fill="currentColor" />
    </svg>
  )
}
export default function Sidebar({
  onCollapse,
  onNavigate,
  theme,
  setTheme,
}: {
  onCollapse: () => void
  onNavigate: () => void
  theme: 'light' | 'dark'
  setTheme: (theme: 'light' | 'dark') => void
}) {
  const navigate = useNavigate(),
    location = useLocation(),
    { chatId } = useParams(),
    qc = useQueryClient()
  const [search, setSearch] = useState(''),
    [submitted, setSubmitted] = useState(''),
    [menu, setMenu] = useState<string | null>(null),
    [editing, setEditing] = useState<string | null>(null),
    [draft, setDraft] = useState(''),
    [deleting, setDeleting] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const account = useAccount(),
    signOut = useSignOut()
  const chats = useQuery({ queryKey: ['chats'], queryFn: api.listChats })
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 60000, retry: false })
  const hits = useQuery({
    queryKey: ['search', submitted],
    queryFn: () => api.searchChats(submitted),
    enabled: submitted.length >= 2,
  })
  const rename = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) => api.renameChat(id, title),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['chats'] })
      qc.invalidateQueries({ queryKey: ['chat'] })
      setEditing(null)
    },
  })
  const remove = useMutation({
    mutationFn: api.deleteChat,
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: ['chats'] })
      if (chatId === id) navigate('/')
      setDeleting(null)
    },
  })
  function go(path: string) {
    navigate(path)
    onNavigate()
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'o') {
        e.preventDefault()
        go('/')
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  const filtered = (chats.data ?? []).filter((c) => c.title.toLowerCase().includes(search.toLowerCase()))
  const groups: [string, ChatSummary[]][] = [
    ['Today', []],
    ['Previous 7 days', []],
    ['Older', []],
  ]
  const [today] = useState(() => {
    const date = new Date()
    date.setHours(0, 0, 0, 0)
    return date
  })
  filtered.forEach((c) => {
    const d = new Date(c.updated_at)
    const days = (today.getTime() - d.getTime()) / 86400000
    groups[d >= today ? 0 : days < 7 ? 1 : 2][1].push(c)
  })
  return (
    <div className="flex h-full flex-col px-4 pb-5 pt-5">
      <div className="mb-8 flex items-center justify-between">
        <div className="flex items-center gap-2 text-accent">
          <Mark />
          <span className="wordmark text-text">TradeGuard</span>
        </div>
        <Button variant="icon" aria-label="Collapse sidebar" onClick={onCollapse}>
          <PanelLeftClose size={17} />
        </Button>
      </div>
      <Button variant="primary" className="shine-button w-full !justify-start" onClick={() => go('/')}>
        <Plus size={17} />
        New chat
      </Button>
      <form
        className="relative mt-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (search.trim().length >= 2) setSubmitted(search.trim())
        }}
      >
        <Search size={16} className="pointer-events-none absolute left-3 top-3 text-faint" />
        <input
          ref={input}
          aria-label="Search conversations"
          placeholder="Search conversations"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            if (!e.target.value) setSubmitted('')
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setSearch('')
              setSubmitted('')
            }
          }}
          className="h-10 w-full rounded-md border border-line bg-surface pl-9 pr-3 text-sm outline-none placeholder:text-faint"
        />
        <kbd className="search-hint">⌘K</kbd>
      </form>
      <nav aria-label="Conversations" className="sidebar-scroll mt-6 min-h-0 flex-1 overflow-y-auto">
        {submitted && (
          <div className="mb-6">
            <div className="group-label">Matches in conversations</div>
            {hits.isLoading && <p className="px-2 text-xs text-faint">Searching…</p>}
            {hits.data?.map((hit, i) => (
              <button
                key={`${hit.chat_id}-${i}`}
                className="mb-1 block w-full rounded-md p-2 text-left hover:bg-surface-2"
                onClick={() => go(`/c/${hit.chat_id}`)}
              >
                <span className="block truncate text-sm">{hit.chat_title}</span>
                <span className="line-clamp-2 text-xs text-muted">{hit.snippet}</span>
              </button>
            ))}
            {hits.data?.length === 0 && <p className="px-2 text-xs text-faint">No matches found.</p>}
          </div>
        )}
        {!chats.isLoading && !chats.data?.length && (
          <p className="px-2 text-sm text-faint">Your conversations will appear here.</p>
        )}
        {groups.map(
          ([label, items]) =>
            items.length > 0 && (
              <div key={label} className="mb-6">
                <div className="group-label">{label}</div>
                {items.map((c) => (
                  <div
                    key={c.id}
                    onPointerMove={spotlightMove}
                    className={`chat-row spotlight group relative ${chatId === c.id ? 'active' : ''}`}
                  >
                    {chatId === c.id && <motion.span layoutId="active-chat" className="active-indicator" />}
                    {editing === c.id ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault()
                          if (draft.trim()) rename.mutate({ id: c.id, title: draft.trim() })
                        }}
                      >
                        <input
                          autoFocus
                          aria-label="Chat title"
                          className="w-full rounded border border-line-strong bg-surface px-2 py-1 text-sm"
                          value={draft}
                          onChange={(e) => setDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') setEditing(null)
                          }}
                        />
                      </form>
                    ) : deleting === c.id ? (
                      <div className="px-2 py-1 text-xs">
                        <p>Delete chat?</p>
                        <div className="mt-1 flex gap-3">
                          <button className="text-blocked" onClick={() => remove.mutate(c.id)}>
                            Delete
                          </button>
                          <button className="text-muted" onClick={() => setDeleting(null)}>
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <>
                        <button
                          className="min-w-0 flex-1 truncate px-2 py-2 text-left text-sm"
                          onClick={() => go(`/c/${c.id}`)}
                          title={c.owner && c.owner !== account.email ? `Started by ${c.owner}` : undefined}
                        >
                          {c.title}
                          {c.owner && c.owner !== account.email && (
                            <span className="chat-owner">{c.owner.split('@')[0]}</span>
                          )}
                        </button>
                        <button
                          aria-label={`Options for ${c.title}`}
                          aria-expanded={menu === c.id}
                          className="row-menu rounded p-1 text-muted hover:bg-surface"
                          onClick={() => setMenu(menu === c.id ? null : c.id)}
                        >
                          <MoreHorizontal size={17} />
                        </button>
                        {menu === c.id && (
                          <div className="absolute right-2 top-9 z-10 w-32 rounded-md border border-line-strong bg-surface p-1 text-sm shadow-[var(--shadow)]">
                            <button
                              className="block w-full rounded px-2 py-1 text-left hover:bg-surface-2"
                              onClick={() => {
                                setDraft(c.title)
                                setEditing(c.id)
                                setMenu(null)
                              }}
                            >
                              Rename
                            </button>
                            <button
                              className="block w-full rounded px-2 py-1 text-left text-blocked hover:bg-surface-2"
                              onClick={() => {
                                setDeleting(c.id)
                                setMenu(null)
                              }}
                            >
                              Delete
                            </button>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                ))}
              </div>
            ),
        )}
      </nav>
      <div className="border-t border-line pt-4">
        <button
          onClick={() => go('/graph')}
          className={`network-tile flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-left text-sm ${location.pathname === '/graph' ? 'bg-surface-2 text-text' : 'text-muted hover:bg-surface-2 hover:text-text'}`}
        >
          <span className="network-icon">
            <Network size={18} />
          </span>
          <span>
            Knowledge graph <span className="network-caption">Explore the network</span>
          </span>
        </button>
        <div className="mt-4 flex items-center justify-between">
          <span className="text-xs text-muted">Appearance</span>
          <div className="flex rounded-md border border-line bg-surface p-1" aria-label="Appearance">
            <button
              aria-label="Light theme"
              aria-pressed={theme === 'light'}
              onClick={() => setTheme('light')}
              className={`theme-option ${theme === 'light' ? 'text-text' : 'text-faint'}`}
            >
              {theme === 'light' && <motion.span layoutId="theme-pill" className="theme-pill" />}
              <Sun size={15} />
            </button>
            <button
              aria-label="Dark theme"
              aria-pressed={theme === 'dark'}
              onClick={() => setTheme('dark')}
              className={`theme-option ${theme === 'dark' ? 'text-text' : 'text-faint'}`}
            >
              {theme === 'dark' && <motion.span layoutId="theme-pill" className="theme-pill" />}
              <Moon size={15} />
            </button>
          </div>
        </div>
        <div className="mt-5 flex items-center gap-2 font-mono text-[11px] text-faint">
          <span className={`h-1.5 w-1.5 rounded-full ${health.data?.assistant ? 'bg-clear' : 'bg-faint'}`} />
          {health.data?.assistant ? 'All systems normal' : 'Assistant offline'}
        </div>
        <div className="account-row">
          <span className="account-avatar" aria-hidden="true">
            {account.email[0]}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm" title={account.email}>
              {account.email}
            </span>
            <span className="eyebrow">{account.role === 'admin' ? 'Admin' : 'User'}</span>
          </span>
          <Button variant="icon" aria-label="Sign out" title="Sign out" onClick={() => void signOut()}>
            <LogOut size={17} />
          </Button>
        </div>
      </div>
    </div>
  )
}
