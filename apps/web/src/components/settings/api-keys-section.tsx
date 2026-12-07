import { Check, Copy, KeyRound, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button } from '~/components/ui/button'
import {
  type CreatedWorkspaceApiKey,
  type WorkspaceApiKeyItem,
  createApiKeyFn,
  listApiKeysFn,
  revokeApiKeyFn,
} from '~/server/api'

export function ApiKeysSection() {
  const [keys, setKeys] = useState<Array<WorkspaceApiKeyItem>>([])
  const [loading, setLoading] = useState(true)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [justCreated, setJustCreated] = useState<CreatedWorkspaceApiKey | null>(null)
  const [copied, setCopied] = useState(false)

  async function load() {
    setLoading(true)
    try {
      const data = await listApiKeysFn()
      if (data) setKeys(data)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function createKey(event: React.FormEvent) {
    event.preventDefault()
    if (!name.trim()) return
    setBusy(true)
    setError('')
    setJustCreated(null)
    try {
      const res = await createApiKeyFn({ data: { name: name.trim() } })
      if (res.ok) {
        setJustCreated(res.key)
        setKeys((prev) => [res.key, ...prev])
        setName('')
      } else {
        setError(res.error)
      }
    } finally {
      setBusy(false)
    }
  }

  async function revoke(keyId: string) {
    setBusy(true)
    setError('')
    try {
      const res = await revokeApiKeyFn({ data: { keyId } })
      if (res.ok) {
        setKeys((prev) => prev.filter((k) => k.id !== keyId))
        if (justCreated?.id === keyId) setJustCreated(null)
      } else {
        setError(res.error)
      }
    } finally {
      setBusy(false)
    }
  }

  async function copySecret(secret: string) {
    try {
      await navigator.clipboard.writeText(secret)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  return (
    <section
      id="api-keys"
      className="max-w-2xl space-y-5 rounded-xl border border-border p-5 sm:p-6"
    >
      <div>
        <h2 className="flex items-center gap-2 font-semibold">
          <KeyRound className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
          Workspace API keys
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Use server-side <code>mb_live_…</code> keys from your backend to mint short-lived customer
          tokens via <code>POST /v1/embed/tokens</code>.
        </p>
      </div>

      <form onSubmit={(e) => void createKey(e)} className="flex flex-wrap gap-2">
        <input
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Key name (e.g., Production backend)"
          className="min-w-[220px] flex-1 rounded-md border border-input bg-background px-3 py-1.5 text-sm"
        />
        <Button type="submit" size="sm" disabled={busy || !name.trim()}>
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          Create key
        </Button>
      </form>

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {justCreated && (
        <div
          role="status"
          className="space-y-2 rounded-lg border border-emerald-300 bg-emerald-50/70 p-3.5 text-xs text-emerald-950"
        >
          <p className="font-semibold">Copy your new API key now — it will not be shown again.</p>
          <div className="flex items-center gap-2">
            <code className="flex-1 overflow-x-auto rounded bg-background px-2.5 py-1.5 font-mono text-xs text-foreground">
              {justCreated.api_key}
            </code>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void copySecret(justCreated.api_key)}
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
              ) : (
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {copied ? 'Copied' : 'Copy'}
            </Button>
          </div>
        </div>
      )}

      {loading ? (
        <p className="text-sm text-muted-foreground">Loading API keys…</p>
      ) : keys.length === 0 ? (
        <p className="text-sm text-muted-foreground">No workspace API keys created yet.</p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {keys.map((key) => (
            <li key={key.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{key.name}</p>
                <p className="font-mono text-xs text-muted-foreground">
                  {key.key_prefix}… · created {new Date(key.created_at).toLocaleDateString()}
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => void revoke(key.id)}
                className="text-muted-foreground hover:text-destructive"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Revoke
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
