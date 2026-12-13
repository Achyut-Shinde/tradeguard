import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { MessageSquare, Moon, Network, Plus, Search } from 'lucide-react'
import { api } from '../lib/api'

type Props = { onClose: () => void; theme: 'light' | 'dark'; setTheme: (value: 'light' | 'dark') => void }
export default function CommandPalette({ onClose, theme, setTheme }: Props) {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(0)
  const [submitted, setSubmitted] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const chats = useQuery({ queryKey: ['chats'], queryFn: api.listChats })
  const hits = useQuery({
    queryKey: ['search', submitted],
    queryFn: () => api.searchChats(submitted),
    enabled: submitted.length >= 2,
  })
  useEffect(() => {
    input.current?.focus()
  }, [])
  function go(path: string) {
    navigate(path)
    onClose()
  }
  const actions = [
    { label: 'New chat', icon: Plus, run: () => go('/') },
    { label: 'Open knowledge graph', icon: Network, run: () => go('/graph') },
    {
      label: 'Switch theme',
      icon: Moon,
      run: () => {
        setTheme(theme === 'dark' ? 'light' : 'dark')
        onClose()
      },
    },
  ].filter((item) => item.label.toLowerCase().includes(query.toLowerCase()))
  const conversations = (chats.data ?? []).filter((chat) =>
    chat.title.toLowerCase().includes(query.toLowerCase()),
  )
  const searchAction =
    query.trim().length >= 2
      ? [
          {
            label: 'Search inside conversations…',
            icon: Search,
            run: () => {
              setSubmitted(query.trim())
              setSelected(0)
            },
          },
        ]
      : []
  const options = [
    ...actions,
    ...conversations.map((chat) => ({
      label: chat.title,
      icon: MessageSquare,
      run: () => go(`/c/${chat.id}`),
    })),
    ...searchAction,
    ...(hits.data ?? []).map((hit) => ({
      label: hit.chat_title + ' — ' + hit.snippet,
      icon: MessageSquare,
      run: () => go(`/c/${hit.chat_id}`),
    })),
  ]
  function row(item: (typeof options)[number], index: number) {
    const Icon = item.icon
    return (
      <button
        key={`${item.label}-${index}`}
        className={'palette-row ' + (selected === index ? 'selected' : '')}
        onMouseEnter={() => setSelected(index)}
        onClick={item.run}
      >
        <Icon size={16} />
        <span>{item.label}</span>
        {selected === index && <kbd>↵</kbd>}
      </button>
    )
  }
  return (
    <div className="palette-backdrop" onMouseDown={onClose}>
      <div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onMouseDown={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === 'Escape') onClose()
          if (event.key === 'ArrowDown') {
            event.preventDefault()
            setSelected((selected + 1) % Math.max(options.length, 1))
          }
          if (event.key === 'ArrowUp') {
            event.preventDefault()
            setSelected((selected - 1 + options.length) % Math.max(options.length, 1))
          }
          if (event.key === 'Enter') {
            event.preventDefault()
            options[selected]?.run()
          }
        }}
      >
        <div className="palette-input">
          <Search size={19} />
          <input
            ref={input}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setSelected(0)
              setSubmitted('')
            }}
            placeholder="Search or jump to…"
            aria-label="Search commands and conversations"
          />
          <kbd>esc</kbd>
        </div>
        <div className="palette-results">
          {actions.length > 0 && (
            <>
              <div className="group-label">Actions</div>
              {actions.map((item, i) => row(item, i))}
            </>
          )}
          {(conversations.length > 0 || searchAction.length > 0) && (
            <>
              <div className="group-label palette-section">Conversations</div>
              {options
                .slice(actions.length, actions.length + conversations.length + searchAction.length)
                .map((item, i) => row(item, actions.length + i))}
            </>
          )}
          {hits.isLoading && <p className="palette-note">Searching…</p>}
          {submitted && hits.data?.length === 0 && <p className="palette-note">No matches found.</p>}
          {hits.data && hits.data.length > 0 && (
            <>
              <div className="group-label palette-section">Matches in conversations</div>
              {options
                .slice(actions.length + conversations.length + searchAction.length)
                .map((item, i) => row(item, actions.length + conversations.length + searchAction.length + i))}
            </>
          )}
          {options.length === 0 && <p className="palette-note">No matches found.</p>}
        </div>
      </div>
    </div>
  )
}
