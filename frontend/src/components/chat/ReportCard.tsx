import { Clock, Download } from 'lucide-react'
import { useEffect, useState } from 'react'
import { animate, motion, useReducedMotion } from 'motion/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { api, type Verdict } from '../../lib/api'
import { useAccount } from '../../lib/account'
import { Button } from '../ui/Button'
import { Pill } from '../ui/Pill'

function RiskScore({ score, color }: { score: number; color: string }) {
  const [display, setDisplay] = useState(0)
  const reduced = useReducedMotion()
  useEffect(() => {
    const controls = animate(0, score, {
      duration: reduced ? 0 : 1,
      onUpdate: (value) => setDisplay(Math.round(value)),
    })
    return () => controls.stop()
  }, [score, reduced])
  return (
    <div className="relative shrink-0">
      <svg width="72" height="72" viewBox="0 0 64 64" aria-hidden="true">
        <circle cx="32" cy="32" r="27" fill="none" stroke="var(--line)" strokeWidth="3" />
        <motion.circle
          cx="32"
          cy="32"
          r="27"
          fill="none"
          stroke={color}
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray="169.65"
          transform="rotate(-90 32 32)"
          initial={{ strokeDashoffset: reduced ? 169.65 * (1 - score / 100) : 169.65 }}
          animate={{ strokeDashoffset: 169.65 * (1 - score / 100) }}
          transition={{ duration: reduced ? 0 : 1 }}
        />
      </svg>
      <span className="absolute inset-0 grid place-items-center font-mono text-sm">{display}</span>
    </div>
  )
}
export default function ReportCard({ id }: { id: string }) {
  const reduced = useReducedMotion()
  const account = useAccount()
  const qc = useQueryClient(),
    navigate = useNavigate()
  const report = useQuery({ queryKey: ['report', id], queryFn: () => api.report(id) })
  const [expanded, setExpanded] = useState(false),
    [changing, setChanging] = useState(false),
    [verdict, setVerdict] = useState<Verdict>('REVIEW'),
    [reason, setReason] = useState('')
  const decision = useMutation({
    mutationFn: (body: { action: 'approve' | 'override'; final_verdict?: Verdict; reason?: string }) =>
      api.decide(id, body),
    onSuccess: (data) => {
      qc.setQueryData(['report', id], data)
      setChanging(false)
    },
  })
  if (report.isLoading)
    return (
      <div
        className="mt-5 h-48 animate-pulse rounded-[10px] border border-line bg-surface"
        aria-label="Loading report"
      />
    )
  if (!report.data) return <p className="mt-4 text-sm text-muted">Report unavailable.</p>
  const r = report.data,
    current = r.final_verdict ?? r.verdict
  const color = { BLOCKED: 'var(--blocked)', REVIEW: 'var(--review)', CLEAR: 'var(--clear)' }[current]
  const score = Math.max(0, Math.min(100, r.risk_score))
  return (
    <section
      className="dossier mt-5 rounded-[10px] border border-line bg-surface p-5"
      style={{ borderTopColor: color }}
    >
      <div className="flex items-start gap-5">
        <RiskScore score={score} color={color} />
        <div className="min-w-0 flex-1">
          <div className="eyebrow">Screening report</div>
          <h3 className="dossier-title mb-2 mt-1">{r.supplier}</h3>
          <motion.span
            className="verdict-stamp"
            initial={reduced ? false : { opacity: 0, scale: 1.2, rotate: -2 }}
            animate={{ opacity: 1, scale: 1, rotate: -2 }}
            transition={{ duration: reduced ? 0 : 0.2 }}
          >
            <Pill verdict={current} />
          </motion.span>
        </div>
      </div>
      {r.reasons.length > 0 && (
        <ol className="dossier-reasons mt-5 text-sm text-muted">
          {r.reasons.slice(0, 3).map((reason, i) => (
            <li key={i}>
              <span className="num">0{i + 1}</span>
              {reason}
            </li>
          ))}
        </ol>
      )}
      <p className={`mt-4 text-sm leading-6 text-muted ${expanded ? '' : 'line-clamp-3'}`}>{r.summary}</p>
      {r.summary.length > 180 && (
        <button className="mt-1 text-xs text-accent" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
      {r.status === 'awaiting_officer' && account.role !== 'admin' ? (
        <p className="mt-5 flex items-center gap-2 border-t border-line pt-4 text-sm text-muted">
          <Clock size={15} className="text-review" />
          Waiting for an admin to approve this report.
        </p>
      ) : r.status === 'awaiting_officer' ? (
        <div className="mt-5 border-t border-line pt-4">
          {!changing ? (
            <div className="flex flex-wrap gap-2">
              <Button
                variant="primary"
                size="sm"
                disabled={decision.isPending}
                onClick={() => decision.mutate({ action: 'approve' })}
              >
                Approve &amp; create PDF
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setVerdict(current)
                  setChanging(true)
                }}
              >
                Change verdict
              </Button>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (reason.trim())
                  decision.mutate({ action: 'override', final_verdict: verdict, reason: reason.trim() })
              }}
            >
              <div className="flex flex-wrap gap-2" aria-label="Verdict">
                {(['BLOCKED', 'REVIEW', 'CLEAR'] as Verdict[]).map((v) => (
                  <Button
                    key={v}
                    type="button"
                    size="sm"
                    variant={verdict === v ? 'primary' : 'secondary'}
                    aria-pressed={verdict === v}
                    onClick={() => setVerdict(v)}
                  >
                    {v[0] + v.slice(1).toLowerCase()}
                  </Button>
                ))}
              </div>
              <textarea
                required
                aria-label="Reason for decision"
                placeholder="Reason for your decision"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                className="mt-3 min-h-20 w-full rounded-md border border-line-strong bg-bg p-3 text-sm"
              />
              <div className="mt-2 flex gap-2">
                <Button variant="primary" size="sm" disabled={decision.isPending}>
                  Confirm
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setChanging(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
          <p className="mt-3 text-xs text-faint">Your decision is recorded with the report.</p>
          {decision.isError && (
            <p className="mt-2 text-xs text-blocked">Could not save your decision. Please try again.</p>
          )}
        </div>
      ) : (
        <div className="mt-5 border-t border-line pt-4">
          <p className="mb-3 flex items-center gap-2 text-sm text-muted">
            <span className="font-mono text-[10.5px] tracking-[0.08em] text-faint uppercase">
              Final decision
            </span>
            <Pill verdict={current} />
          </p>
          <div className="flex flex-wrap gap-2">
            <a
              href={api.pdfUrl(id)}
              download
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-xs font-medium text-accent-ink transition-colors hover:bg-accent-strong"
            >
              <Download size={14} aria-hidden="true" />
              Download PDF
            </a>
            {r.node_id && (
              <Button size="sm" onClick={() => navigate(`/graph?focus=${encodeURIComponent(r.node_id!)}`)}>
                Explore in graph
              </Button>
            )}
          </div>
        </div>
      )}
    </section>
  )
}
