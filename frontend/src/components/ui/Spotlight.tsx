import type { ButtonHTMLAttributes, PointerEvent } from 'react'

export function spotlightMove(event: PointerEvent<HTMLElement>) {
  const rect = event.currentTarget.getBoundingClientRect()
  event.currentTarget.style.setProperty('--mx', `${event.clientX - rect.left}px`)
  event.currentTarget.style.setProperty('--my', `${event.clientY - rect.top}px`)
}

export function Spotlight({
  className = '',
  as: _as,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { as?: 'button' }) {
  return <button {...props} onPointerMove={spotlightMove} className={`spotlight ${className}`} />
}
