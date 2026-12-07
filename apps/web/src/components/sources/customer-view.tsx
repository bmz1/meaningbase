import { Link } from '@tanstack/react-router'
import { Check, ChevronDown, Eye, Loader2, Users, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Button } from '~/components/ui/button'
import { cn } from '~/lib/utils'
import { type CustomerList, listCustomersFn, startCustomerPreviewFn } from '~/server/api'

/** Renew the preview token this long before it expires. */
const RENEW_MARGIN_SECONDS = 60

export interface CustomerPreviewState {
  token: string | null
  error: string
}

/**
 * A server-minted customer token for `customerId`, renewed before it expires. Null customer
 * means the operator's own full view.
 */
export function useCustomerPreviewToken(
  sourceId: string,
  customerId: string | undefined,
): CustomerPreviewState {
  const [state, setState] = useState<CustomerPreviewState>({ token: null, error: '' })

  useEffect(() => {
    setState({ token: null, error: '' })
    if (!customerId) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function mint() {
      try {
        const result = await startCustomerPreviewFn({
          data: { sourceId, customerId: customerId ?? '' },
        })
        if (cancelled) return
        if (!result.ok) {
          setState({ token: null, error: result.error })
          return
        }
        setState({ token: result.token, error: '' })
        const renewIn = Math.max(30, result.expiresInSeconds - RENEW_MARGIN_SECONDS)
        timer = setTimeout(() => void mint(), renewIn * 1000)
      } catch {
        if (!cancelled) setState({ token: null, error: 'Customer view is unavailable. Try again.' })
      }
    }

    void mint()
    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [sourceId, customerId])

  return state
}

/** Loads the source's customers whenever the menu opens so setup changes appear immediately. */
function useCustomers(sourceId: string, enabled: boolean) {
  const [list, setList] = useState<CustomerList | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    setLoading(true)
    setError('')
    listCustomersFn({ data: { sourceId } })
      .then((result) => {
        if (cancelled) return
        if (result.ok) {
          setList(result.data)
          setError('')
        } else {
          setList(null)
          setError(result.error)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setList(null)
          setError('Customers are unavailable.')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [enabled, sourceId])

  return { list, error, loading }
}

/** Header control: switch between your team's full view and any customer's view. */
export function ViewAsMenu({
  sourceId,
  current,
  onSelect,
}: {
  sourceId: string
  current: string | undefined
  onSelect: (customerId: string | undefined) => void
}) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const { list, error, loading } = useCustomers(sourceId, open)

  useEffect(() => {
    if (!open) return
    function close(event: MouseEvent | KeyboardEvent) {
      if (
        event instanceof KeyboardEvent
          ? event.key === 'Escape'
          : !root.current?.contains(event.target as Node)
      )
        setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])

  function choose(customerId: string | undefined) {
    setOpen(false)
    onSelect(customerId)
  }

  return (
    <div ref={root} className="relative">
      <Button
        variant="outline"
        size="sm"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className={cn(current && 'border-highlight bg-highlight/15')}
      >
        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
        {current ? `Viewing as ${current}` : 'View as customer'}
        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
      </Button>
      {open && (
        <div
          role="listbox"
          aria-label="View as"
          className="absolute right-0 z-30 mt-1.5 w-72 overflow-hidden rounded-xl border border-border bg-card shadow-lg"
        >
          <ViewAsOption
            selected={!current}
            onClick={() => choose(undefined)}
            title="Your team"
            detail="Full access to every table and definition"
            icon={<Users className="h-4 w-4" aria-hidden="true" />}
          />
          <div className="border-t border-border px-3 pt-2.5 pb-1 text-[11px] font-medium text-muted-foreground">
            {list ? `Customers · by ${list.column}` : 'Customers'}
          </div>
          <div className="max-h-64 overflow-y-auto pb-1">
            {loading && (
              <p className="flex items-center gap-2 px-3 py-2 text-xs text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                Finding customers…
              </p>
            )}
            {error && (
              <div className="space-y-1.5 px-3 py-2 text-xs">
                <p className="text-muted-foreground">{error}</p>
                <Link
                  to="/sources/$sourceId"
                  params={{ sourceId }}
                  search={{ view: 'customer' }}
                  onClick={() => setOpen(false)}
                  className="font-medium text-brand hover:underline"
                >
                  Set up customer access
                </Link>
              </div>
            )}
            {list?.customers.length === 0 && (
              <p className="px-3 py-2 text-xs text-muted-foreground">
                No customers found in {list.column}.
              </p>
            )}
            {list?.customers.map((customer) => (
              <ViewAsOption
                key={customer.id}
                selected={current === customer.id}
                onClick={() => choose(customer.id)}
                title={customer.id}
                detail={`${customer.rows.toLocaleString()} rows`}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function ViewAsOption({
  selected,
  onClick,
  title,
  detail,
  icon,
}: {
  selected: boolean
  onClick: () => void
  title: string
  detail: string
  icon?: React.ReactNode
}) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={selected}
      onClick={onClick}
      className="flex w-full items-center gap-2.5 px-3 py-2 text-left hover:bg-muted"
    >
      {icon && <span className="text-muted-foreground">{icon}</span>}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{title}</span>
        <span className="block truncate text-[11px] text-muted-foreground">{detail}</span>
      </span>
      {selected && <Check className="h-4 w-4 text-brand" aria-hidden="true" />}
    </button>
  )
}

/** Persistent reminder that everything below is what one customer would see. */
export function CustomerViewBanner({
  customerId,
  error,
  onExit,
  action,
}: {
  customerId: string
  error: string
  onExit: () => void
  action?: React.ReactNode
}) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-highlight/60 bg-highlight/15 px-4 py-2.5 text-sm"
    >
      <Eye className="h-4 w-4 shrink-0 text-highlight-foreground" aria-hidden="true" />
      <p className="min-w-0 flex-1 text-highlight-foreground">
        {error ? (
          <>
            Could not open the customer view for <strong>{customerId}</strong>: {error}
          </>
        ) : (
          <>
            Viewing as <strong>{customerId}</strong>. Answers only use {customerId}&apos;s rows, and
            tables hidden from customers are left out.
          </>
        )}
      </p>
      {action}
      <Button size="sm" variant="outline" onClick={onExit} className="bg-card">
        <X className="h-3.5 w-3.5" aria-hidden="true" />
        Exit customer view
      </Button>
    </div>
  )
}
