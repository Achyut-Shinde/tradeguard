import { useEffect, useState } from 'react'
import { useTheme } from '../hooks/useTheme'
import CommandPalette from './CommandPalette'
import { Menu, PanelLeftOpen } from 'lucide-react'
import { Outlet } from 'react-router'
import Sidebar from './Sidebar'
import { Button } from './ui/Button'
export default function AppShell() {
  const [collapsed, setCollapsed] = useState(false)
  const [open, setOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const { theme, setTheme: applyTheme } = useTheme()
  function setTheme(value: 'light' | 'dark') {
    if (value === theme) return
    const change = () => applyTheme(value)
    if (document.startViewTransition && !window.matchMedia('(prefers-reduced-motion: reduce)').matches)
      document.startViewTransition(change)
    else change()
  }
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPaletteOpen(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <div className="app-shell flex h-full overflow-hidden">
      <div className="film-grain" aria-hidden="true" />
      {paletteOpen && (
        <CommandPalette onClose={() => setPaletteOpen(false)} theme={theme} setTheme={setTheme} />
      )}
      {open && (
        <button className="drawer-backdrop" aria-label="Close sidebar" onClick={() => setOpen(false)} />
      )}
      <aside className={`sidebar-shell ${collapsed ? 'desktop-collapsed' : ''} ${open ? 'drawer-open' : ''}`}>
        <Sidebar
          theme={theme}
          setTheme={setTheme}
          onCollapse={() => {
            setCollapsed(true)
            setOpen(false)
          }}
          onNavigate={() => setOpen(false)}
        />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="mobile-bar">
          <Button variant="icon" aria-label="Open sidebar" onClick={() => setOpen(true)}>
            <Menu size={19} />
          </Button>
          <span className="font-display text-xl">TradeGuard</span>
        </div>
        {collapsed && (
          <div className="desktop-open">
            <Button variant="icon" aria-label="Open sidebar" onClick={() => setCollapsed(false)}>
              <PanelLeftOpen size={18} />
            </Button>
          </div>
        )}
        <main className="relative min-h-0 flex-1">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
