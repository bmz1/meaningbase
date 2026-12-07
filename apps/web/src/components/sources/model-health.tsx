import { AlertTriangle, CircleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import { cn } from '~/lib/utils'
import { type OntologyHealthReport, getVersionHealthFn } from '~/server/api'

const VISIBLE_ISSUES = 4

/** Loads the readiness report for a model version; re-fetches when `refreshKey` changes. */
export function useModelHealth(versionId: string | undefined, refreshKey = 0) {
  const [report, setReport] = useState<OntologyHealthReport | null>(null)

  useEffect(() => {
    if (!versionId) {
      setReport(null)
      return
    }
    let current = true
    void getVersionHealthFn({ data: { versionId } })
      .then((result) => {
        if (current) setReport(result)
      })
      .catch(() => {
        if (current) setReport(null)
      })
    return () => {
      current = false
    }
  }, [versionId, refreshKey])

  return report
}

export function ModelHealthBanner({
  report,
  published = false,
  action,
}: {
  report: OntologyHealthReport | null
  published?: boolean
  action?: React.ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  if (!report || report.status === 'ready') return null

  const blocked = report.status === 'blocked'
  const issues = report.issues.filter((issue) => issue.severity === (blocked ? 'error' : 'warning'))
  const shown = expanded ? issues : issues.slice(0, VISIBLE_ISSUES)
  const count = blocked ? report.error_count : report.warning_count
  const plural = count === 1 ? '' : 's'
  const title = blocked
    ? published
      ? `This published model has ${count} problem${plural}; answers may be wrong`
      : `${count} problem${plural} must be fixed before publishing`
    : `${count} suggestion${plural} to improve answers`
  const Icon = blocked ? CircleAlert : AlertTriangle

  return (
    <section
      role={blocked ? 'alert' : 'status'}
      className={cn(
        'space-y-2 rounded-xl border p-4 text-sm',
        blocked
          ? 'border-red-200 bg-red-50 text-red-900'
          : 'border-amber-200 bg-amber-50 text-amber-900',
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="flex items-center gap-2 font-semibold">
          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
          {title}
        </h2>
        {action}
      </div>
      <ul className="list-disc space-y-1 pl-6">
        {shown.map((issue) => (
          <li key={`${issue.code}-${issue.item_id ?? issue.code}`}>{issue.message}</li>
        ))}
      </ul>
      {issues.length > VISIBLE_ISSUES && (
        <button
          type="button"
          className="text-xs font-medium underline underline-offset-2"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? 'Show fewer' : `Show all ${issues.length}`}
        </button>
      )}
    </section>
  )
}
