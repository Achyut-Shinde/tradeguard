import { useState } from 'react'
type Theme = 'light' | 'dark'
export function useTheme() {
  const [theme, update] = useState<Theme>(() =>
    document.documentElement.dataset.theme === 'light' ? 'light' : 'dark',
  )
  function setTheme(value: Theme) {
    update(value)
    document.documentElement.dataset.theme = value
    localStorage.setItem('tg-theme', value)
    window.dispatchEvent(new CustomEvent('tg-theme', { detail: value }))
  }
  return { theme, setTheme, toggle: () => setTheme(theme === 'dark' ? 'light' : 'dark') }
}
