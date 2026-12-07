import { createServerFn } from '@tanstack/react-start'
import { Effect } from 'effect'
import { backendHeaders, backendUrl } from './backend'
import { type CreateSourceInput, OntoApiService } from './onto-api.service'
import { ServerRuntime } from './runtime'
import type {
  AskResponse,
  AutoDraftResponse,
  CreatedSource,
  DataSourceItem,
  DemoOntologyResponse,
  EmbedTokenResponse,
  GoldenQueryItem,
  GuardPreviewResponse,
  HealthResponse,
  LeakAuditReport,
  OntologyHealthReport,
  OntologyVersionDetail,
  ProfileSourceResponse,
  PublishVersionResponse,
  SourceBusinessRuleItem,
  SourceTableItem,
  UpdatedTableAnnotation,
} from './schemas'

export type {
  AskResponse,
  AutoDraftResponse,
  CreatedSource,
  DataSourceItem,
  DemoOntologyResponse,
  EmbedTokenResponse,
  GoldenQueryItem,
  GuardPreviewResponse,
  HealthResponse,
  LeakAuditReport,
  OntologyHealthReport,
  OntologyVersionDetail,
  ProfileSourceResponse,
  PublishVersionResponse,
  SourceBusinessRuleItem,
  SourceTableItem,
  UpdatedTableAnnotation,
}

export const getBackendHealthFn = createServerFn({ method: 'GET' }).handler(
  async (): Promise<HealthResponse | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.getHealth()
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
)

export const getDemoOntologyFn = createServerFn({ method: 'POST' })
  .validator((data: { embedToken?: string }) => data)
  .handler(async ({ data }): Promise<DemoOntologyResponse | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.getDemoOntology(data.embedToken)
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
  )

export const mintDemoEmbedTokenFn = createServerFn({ method: 'POST' })
  .validator((data: { endTenantId: string; regions?: string[] }) => data)
  .handler(async ({ data }): Promise<EmbedTokenResponse | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.mintDemoEmbedToken(data)
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
  )

export const previewSqlGuardFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      sql: string
      dialect: 'postgres' | 'clickhouse'
      executionMode: 'internal' | 'b2b2b'
      endTenantId?: string
      embedToken?: string
      versionId?: string
    }) => data,
  )
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: GuardPreviewResponse } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const result = yield* api.previewSqlGuard(data)
          return { ok: true as const, data: result }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({
                ok: false as const,
                error: `Backend unreachable at ${err.endpoint}: ${String(err.cause)}`,
              }),
          }),
        ),
      ),
  )

export const listSourcesFn = createServerFn({ method: 'GET' }).handler(
  async (): Promise<Array<DataSourceItem> | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        const items = yield* api.listSources()
        return [...items]
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
)

export const testSourceConnectionFn = createServerFn({ method: 'POST' })
  .validator((data: CreateSourceInput) => data)
  .handler(async ({ data }) =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        const schemas = yield* api.testSourceConnection(data)
        return { ok: true as const, schemas: [...schemas] }
      }).pipe(
        Effect.catchTags({
          SqlGuardRejectedError: (error) =>
            Effect.succeed({ ok: false as const, error: error.detail }),
          BackendUnavailableError: () =>
            Effect.succeed({
              ok: false as const,
              error: 'The connection test is unavailable. Try again.',
            }),
        }),
      ),
    ),
  )

export const createSourceFn = createServerFn({ method: 'POST' })
  .validator((data: CreateSourceInput) => data)
  .handler(
    async ({ data }): Promise<{ ok: true; data: CreatedSource } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const created = yield* api.createSource(data)
          return { ok: true as const, data: created }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const profileSourceFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: ProfileSourceResponse } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.profileSource(data.sourceId)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const autoDraftSourceFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string; forceHeuristic?: boolean }) => data)
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: AutoDraftResponse } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.autoDraftSource(data.sourceId, data.forceHeuristic)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: () =>
              Effect.succeed({
                ok: false as const,
                error:
                  'The Studio lost contact with the draft request. Check the source before retrying.',
              }),
          }),
        ),
      ),
  )

export const publishVersionFn = createServerFn({ method: 'POST' })
  .validator((data: { versionId: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: PublishVersionResponse } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.publishVersion(data.versionId)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const exportOssieYamlFn = createServerFn({ method: 'POST' })
  .validator((data: { versionId: string }) => data)
  .handler(async ({ data }): Promise<string | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.exportOssieYaml(data.versionId)
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
  )

export const askQuestionFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      question: string
      dialect?: 'postgres' | 'clickhouse'
      executeQuery?: boolean
      decisionModel?: string
      embedToken?: string
    }) => data,
  )
  .handler(
    async ({ data }): Promise<{ ok: true; data: AskResponse } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.askQuestion(data)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const runLeakAuditFn = createServerFn({ method: 'POST' })
  .validator((data: { attackerTenant?: string; victimTenant?: string }) => data)
  .handler(
    async ({ data }): Promise<{ ok: true; data: LeakAuditReport } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const report = yield* api.runLeakAudit(data.attackerTenant, data.victimTenant)
          return { ok: true as const, data: report }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const getOntologyVersionFn = createServerFn({ method: 'POST' })
  .validator((data: { versionId: string; embedToken?: string }) => data)
  .handler(async ({ data }): Promise<OntologyVersionDetail | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.getOntologyVersion(data.versionId, data.embedToken)
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
  )

export const getVersionHealthFn = createServerFn({ method: 'POST' })
  .validator((data: { versionId: string }) => data)
  .handler(async ({ data }): Promise<OntologyHealthReport | null> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        return yield* api.getVersionHealth(data.versionId)
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed(null))),
    ),
  )

export const listSourceTablesFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(async ({ data }): Promise<Array<SourceTableItem>> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        const items = yield* api.listSourceTables(data.sourceId)
        return [...items]
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed([]))),
    ),
  )

export const updateTableAnnotationFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      sourceId: string
      tableId: string
      audience: 'internal_only' | 'b2b2b_exposed'
      isolationMode: 'direct' | 'inherited' | 'shared_reference' | 'blocked'
      tenantColumn?: string | null
      parentTable?: string | null
      joinOn?: string | null
    }) => data,
  )
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: UpdatedTableAnnotation } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.updateTableAnnotation(data)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const listGoldenQueriesFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(async ({ data }): Promise<Array<GoldenQueryItem>> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        const items = yield* api.listGoldenQueries(data.sourceId)
        return [...items]
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed([]))),
    ),
  )

export const createGoldenQueryFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      sourceId: string
      versionId?: string
      question: string
      certifiedSql: string
      dialect: 'postgres' | 'clickhouse'
      executionMode: 'internal' | 'b2b2b'
    }) => data,
  )
  .handler(
    async ({ data }): Promise<{ ok: true; data: GoldenQueryItem } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.createGoldenQuery(data)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const deleteGoldenQueryFn = createServerFn({ method: 'POST' })
  .validator((data: { queryId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        yield* api.deleteGoldenQuery(data.queryId)
        return { ok: true as const }
      }).pipe(
        Effect.catchTags({
          SqlGuardRejectedError: (err) => Effect.succeed({ ok: false as const, error: err.detail }),
          BackendUnavailableError: (err) =>
            Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
        }),
      ),
    ),
  )

export const listSourceBusinessRulesFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(async ({ data }): Promise<Array<SourceBusinessRuleItem>> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        const items = yield* api.listSourceBusinessRules(data.sourceId)
        return [...items]
      }).pipe(Effect.catchTag('BackendUnavailableError', () => Effect.succeed([]))),
    ),
  )

export const createSourceBusinessRuleFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      sourceId: string
      name: string
      description: string
      sqlPredicate: string
      audience: 'internal_only' | 'b2b2b_exposed'
    }) => data,
  )
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; data: SourceBusinessRuleItem } | { ok: false; error: string }> =>
      ServerRuntime.runPromise(
        Effect.gen(function* () {
          const api = yield* OntoApiService
          const res = yield* api.createSourceBusinessRule(data)
          return { ok: true as const, data: res }
        }).pipe(
          Effect.catchTags({
            SqlGuardRejectedError: (err) =>
              Effect.succeed({ ok: false as const, error: err.detail }),
            BackendUnavailableError: (err) =>
              Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
          }),
        ),
      ),
  )

export const deleteSourceBusinessRuleFn = createServerFn({ method: 'POST' })
  .validator((data: { ruleId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> =>
    ServerRuntime.runPromise(
      Effect.gen(function* () {
        const api = yield* OntoApiService
        yield* api.deleteSourceBusinessRule(data.ruleId)
        return { ok: true as const }
      }).pipe(
        Effect.catchTags({
          SqlGuardRejectedError: (err) => Effect.succeed({ ok: false as const, error: err.detail }),
          BackendUnavailableError: (err) =>
            Effect.succeed({ ok: false as const, error: `API error: ${String(err.cause)}` }),
        }),
      ),
    ),
  )

export const updateDraftConceptFn = createServerFn({ method: 'POST' })
  .validator((data: { conceptId: string; description: string }) => data)
  .handler(async ({ data }) => {
    const result = await fetch(
      `${backendUrl}/v1/ontology/concepts/${encodeURIComponent(data.conceptId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ description: data.description }),
        signal: AbortSignal.timeout(15000),
      },
    )
    return result.ok
  })

export const verifyCustomerTokenFn = createServerFn({ method: 'POST' })
  .validator((data: { token: string }) => data)
  .handler(async ({ data }) => {
    const result = await fetch(`${backendUrl}/v1/me`, {
      headers: { 'X-Embed-Token': data.token },
      signal: AbortSignal.timeout(8000),
    })
    if (!result.ok) return null
    const identity = (await result.json()) as { execution_mode?: string; end_tenant_id?: unknown }
    return identity.execution_mode === 'b2b2b' && typeof identity.end_tenant_id === 'string'
      ? identity.end_tenant_id
      : null
  })

type Provider = 'google' | 'openai' | 'anthropic' | 'openrouter' | 'openai_compatible'
export type OpenRouterModelKind = 'generation' | 'decision' | 'reranker'
export interface ProviderSettings {
  generation_model: string | null
  default_sql_model: string
  default_draft_model: string
  providers: { id: Provider; configured: boolean }[]
  decision_model: string | null
  rerank_model: string | null
  default_decision_model: string
  default_decision_provider: 'gemini' | 'openrouter' | 'typesafe'
  default_decision_configured: boolean
  openrouter_configured: boolean
}

export const getProviderSettingsFn = createServerFn({ method: 'GET' }).handler(
  async (): Promise<ProviderSettings | null> => {
    const response = await fetch(`${backendUrl}/v1/settings/providers`, {
      headers: backendHeaders(),
      signal: AbortSignal.timeout(8000),
    })
    return response.ok ? (response.json() as Promise<ProviderSettings>) : null
  },
)

export interface OpenRouterModel {
  id: string
  name: string
}

export const getOpenRouterModelsFn = createServerFn({ method: 'GET' })
  .validator((data: { kind: OpenRouterModelKind }) => data)
  .handler(async ({ data }): Promise<OpenRouterModel[] | null> => {
    const query = new URLSearchParams({ kind: data.kind })
    const response = await fetch(`${backendUrl}/v1/settings/providers/openrouter/models?${query}`, {
      headers: backendHeaders(),
      signal: AbortSignal.timeout(8000),
    })
    return response.ok ? (response.json() as Promise<OpenRouterModel[]>) : null
  })

async function updateProviderSettings(
  path: string,
  data: object,
): Promise<{ settings?: ProviderSettings; error?: string }> {
  const response = await fetch(`${backendUrl}/v1/settings/providers${path}`, {
    method: 'PUT',
    headers: backendHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(8000),
  })
  if (response.ok) return { settings: (await response.json()) as ProviderSettings }
  const body = (await response.json()) as { detail?: unknown }
  return {
    error: typeof body.detail === 'string' ? body.detail : 'Could not save provider settings.',
  }
}

export const saveProviderSettingsFn = createServerFn({ method: 'POST' })
  .validator((data: { provider: Provider | null; model: string | null }) => data)
  .handler(({ data }) => updateProviderSettings('', data))

export const saveOpenRouterModelFn = createServerFn({ method: 'POST' })
  .validator((data: { kind: 'decision' | 'reranker'; model: string | null }) => data)
  .handler(({ data }) =>
    updateProviderSettings(data.kind === 'decision' ? '/decision' : '/reranker', {
      model: data.model,
    }),
  )

export interface CustomerQueryEvent {
  id: string
  end_tenant_id: string | null
  question: string
  status: string
  created_at: string
}

export const listCustomerQueryEventsFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(async ({ data }): Promise<CustomerQueryEvent[] | null> => {
    const query = new URLSearchParams({ source_id: data.sourceId })
    const response = await fetch(`${backendUrl}/v1/provenance?${query}`, {
      headers: backendHeaders(),
      signal: AbortSignal.timeout(8000),
    })
    return response.ok ? (response.json() as Promise<CustomerQueryEvent[]>) : null
  })

export const updateDraftRelationshipFn = createServerFn({ method: 'POST' })
  .validator((data: { relationshipId: string; joinSql: string }) => data)
  .handler(async ({ data }) => {
    const response = await fetch(
      `${backendUrl}/v1/ontology/relationships/${encodeURIComponent(data.relationshipId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ join_sql: data.joinSql }),
        signal: AbortSignal.timeout(15000),
      },
    )
    return response.ok
  })
