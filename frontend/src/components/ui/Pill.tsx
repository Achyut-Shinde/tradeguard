import type { Verdict } from '../../lib/api'
export function Pill({ verdict }: { verdict: Verdict }) {
  const styles = {
    BLOCKED: 'bg-blocked-soft text-blocked',
    REVIEW: 'bg-review-soft text-review',
    CLEAR: 'bg-clear-soft text-clear',
  }
  return (
    <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${styles[verdict]}`}>
      {verdict[0] + verdict.slice(1).toLowerCase()}
    </span>
  )
}
