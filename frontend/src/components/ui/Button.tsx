import type { ButtonHTMLAttributes } from 'react'
type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'icon'
  size?: 'sm' | 'md'
}
export function Button({ variant = 'secondary', size = 'md', className = '', ...props }: Props) {
  const variants = {
    primary: 'bg-accent text-accent-ink hover:opacity-85',
    secondary: 'border border-line-strong bg-surface hover:bg-surface-2',
    ghost: 'hover:bg-surface-2 text-muted hover:text-text',
    icon: 'hover:bg-surface-2 text-muted hover:text-text',
  }
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-md font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${size === 'sm' ? 'min-h-8 px-3 text-xs' : 'min-h-10 px-4 text-sm'} ${variant === 'icon' ? '!px-2' : ''} ${variants[variant]} ${className}`}
      {...props}
    />
  )
}
