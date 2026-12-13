import { groupTokens } from '../components/graph/groups'
import type { GraphEngine } from './engine'
import type { Palette } from './network'

export function readPalette(ambient = false): Palette {
  const css = getComputedStyle(document.documentElement)
  const get = (key: string) => css.getPropertyValue(key).trim()
  return {
    background: get(ambient ? '--bg' : '--bg-sunken'),
    line: get('--text-muted'),
    accent: get('--accent'),
    colors: {
      sanctioned: get(groupTokens.sanctioned),
      blocked: get(groupTokens.blocked),
      review: get(groupTokens.review),
      other: get(groupTokens.other),
    },
    dark: document.documentElement.dataset.theme !== 'light',
  }
}

export function observeTheme(engine: GraphEngine, ambient = false) {
  const observer = new MutationObserver(() => engine.setTheme(readPalette(ambient)))
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  return () => observer.disconnect()
}
