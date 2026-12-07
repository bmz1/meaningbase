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
  .validator(
    (data: {
      conceptId: string
      name?: string
      description?: string
      primaryTableId?: string | null
      subtypeFilterSql?: string | null
      audience?: 'internal_only' | 'b2b2b_exposed'
    }) => data,
  )
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const payload: Record<string, unknown> = {}
    if (data.name !== undefined) payload.name = data.name
    if (data.description !== undefined) payload.description = data.description
    if (data.primaryTableId !== undefined) payload.primary_table_id = data.primaryTableId
    if (data.subtypeFilterSql !== undefined) payload.subtype_filter_sql = data.subtypeFilterSql
    if (data.audience !== undefined) payload.audience = data.audience
    const response = await fetch(
      `${backendUrl}/v1/ontology/concepts/${encodeURIComponent(data.conceptId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not update concept.') }
    return { ok: true }
  })

export const deleteDraftConceptFn = createServerFn({ method: 'POST' })
  .validator((data: { conceptId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(
      `${backendUrl}/v1/ontology/concepts/${encodeURIComponent(data.conceptId)}`,
      { method: 'DELETE', headers: backendHeaders(), signal: AbortSignal.timeout(15000) },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not delete concept.') }
    return { ok: true }
  })

export const updateDraftMetricFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      metricId: string
      name?: string
      description?: string
      sqlExpression?: string
      audience?: 'internal_only' | 'b2b2b_exposed'
    }) => data,
  )
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const payload: Record<string, unknown> = {}
    if (data.name !== undefined) payload.name = data.name
    if (data.description !== undefined) payload.description = data.description
    if (data.sqlExpression !== undefined) payload.sql_expression = data.sqlExpression
    if (data.audience !== undefined) payload.audience = data.audience
    const response = await fetch(
      `${backendUrl}/v1/ontology/sql-attributes/${encodeURIComponent(data.metricId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not update metric.') }
    return { ok: true }
  })

export const deleteDraftMetricFn = createServerFn({ method: 'POST' })
  .validator((data: { metricId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(
      `${backendUrl}/v1/ontology/sql-attributes/${encodeURIComponent(data.metricId)}`,
      { method: 'DELETE', headers: backendHeaders(), signal: AbortSignal.timeout(15000) },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not delete metric.') }
    return { ok: true }
  })

export const updateDraftTermFn = createServerFn({ method: 'POST' })
  .validator(
    (data: {
      termId: string
      term?: string
      synonyms?: Array<string>
      audience?: 'internal_only' | 'b2b2b_exposed'
    }) => data,
  )
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const payload: Record<string, unknown> = {}
    if (data.term !== undefined) payload.term = data.term
    if (data.synonyms !== undefined) payload.synonyms = data.synonyms
    if (data.audience !== undefined) payload.audience = data.audience
    const response = await fetch(
      `${backendUrl}/v1/ontology/terms/${encodeURIComponent(data.termId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not update term.') }
    return { ok: true }
  })

export const deleteDraftTermFn = createServerFn({ method: 'POST' })
  .validator((data: { termId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(
      `${backendUrl}/v1/ontology/terms/${encodeURIComponent(data.termId)}`,
      { method: 'DELETE', headers: backendHeaders(), signal: AbortSignal.timeout(15000) },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not delete term.') }
    return { ok: true }
  })

export const cloneVersionFn = createServerFn({ method: 'POST' })
  .validator((data: { versionId: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<
      { ok: true; versionId: string; versionNum: number } | { ok: false; error: string }
    > => {
      const response = await fetch(
        `${backendUrl}/v1/ontology/versions/${encodeURIComponent(data.versionId)}/clone`,
        { method: 'POST', headers: backendHeaders(), signal: AbortSignal.timeout(30000) },
      )
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Could not clone draft.') }
      const body = (await response.json()) as { version_id: string; version_num: number }
      return { ok: true, versionId: body.version_id, versionNum: body.version_num }
    },
  )

export const importOssieYamlFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string; yamlContent: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<
      { ok: true; versionId: string; versionNum: number } | { ok: false; error: string }
    > => {
      const response = await fetch(
        `${backendUrl}/v1/sources/${encodeURIComponent(data.sourceId)}/import-ossie`,
        {
          method: 'POST',
          headers: backendHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ yaml_content: data.yamlContent }),
          signal: AbortSignal.timeout(30000),
        },
      )
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Could not import Ossie YAML.') }
      const body = (await response.json()) as { version_id: string; version_num: number }
      return { ok: true, versionId: body.version_id, versionNum: body.version_num }
    },
  )

export const deleteSourceFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(`${backendUrl}/v1/sources/${encodeURIComponent(data.sourceId)}`, {
      method: 'DELETE',
      headers: backendHeaders(),
      signal: AbortSignal.timeout(15000),
    })
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not delete data source.') }
    return { ok: true }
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
  .validator(
    (data: {
      relationshipId: string
      joinSql?: string
      audience?: 'internal_only' | 'b2b2b_exposed'
    }) => data,
  )
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const payload: Record<string, unknown> = {}
    if (data.joinSql !== undefined) payload.join_sql = data.joinSql
    if (data.audience !== undefined) payload.audience = data.audience
    const response = await fetch(
      `${backendUrl}/v1/ontology/relationships/${encodeURIComponent(data.relationshipId)}`,
      {
        method: 'PATCH',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(15000),
      },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not update join.') }
    return { ok: true }
  })

export const deleteDraftRelationshipFn = createServerFn({ method: 'POST' })
  .validator((data: { relationshipId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(
      `${backendUrl}/v1/ontology/relationships/${encodeURIComponent(data.relationshipId)}`,
      { method: 'DELETE', headers: backendHeaders(), signal: AbortSignal.timeout(15000) },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not delete join.') }
    return { ok: true }
  })

export interface CustomerList {
  table: string
  column: string
  customers: Array<{ id: string; rows: number }>
}

async function backendError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    return typeof body.detail === 'string' ? body.detail : fallback
  } catch {
    return fallback
  }
}

/** The customers in a source's customer column; an error explains what setup is missing. */
export const listCustomersFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string }) => data)
  .handler(
    async ({ data }): Promise<{ ok: true; data: CustomerList } | { ok: false; error: string }> => {
      const response = await fetch(
        `${backendUrl}/v1/sources/${encodeURIComponent(data.sourceId)}/customers`,
        { headers: backendHeaders(), signal: AbortSignal.timeout(15000) },
      )
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Customers are unavailable.') }
      return { ok: true, data: (await response.json()) as CustomerList }
    },
  )

/** A short-lived customer token minted by the server, so operators never handle tokens. */
export const startCustomerPreviewFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string; customerId: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<
      { ok: true; token: string; expiresInSeconds: number } | { ok: false; error: string }
    > => {
      const response = await fetch(
        `${backendUrl}/v1/sources/${encodeURIComponent(data.sourceId)}/customer-preview`,
        {
          method: 'POST',
          headers: backendHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ customer_id: data.customerId }),
          signal: AbortSignal.timeout(8000),
        },
      )
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Customer view is unavailable.') }
      const body = (await response.json()) as { token: string; expires_in_seconds: number }
      return { ok: true, token: body.token, expiresInSeconds: body.expires_in_seconds }
    },
  )

export type TableAccessMode = 'direct' | 'inherited' | 'shared_reference' | 'blocked'

export interface CustomerSetupTable {
  id: string
  schema_name: string
  name: string
  rows: number | null
  columns: Array<string>
  mode: TableAccessMode
  parent_table: string | null
  join_on: string | null
}

export interface CustomerSetup {
  enabled: boolean
  customer_column: string | null
  candidates: Array<string>
  tables: Array<CustomerSetupTable>
  suggestions: Array<{
    table: string
    mode: TableAccessMode
    parent_table: string | null
    join_on: string | null
    reason: string
  }>
  definitions: { shared: number; shareable: Array<{ id: string; kind: string; name: string }> }
}

export interface TableAccessChoice {
  table: string
  mode: TableAccessMode
  parent_table?: string | null
  join_on?: string | null
}

type SetupResult = { ok: true; data: CustomerSetup } | { ok: false; error: string }

async function setupRequest(
  path: string,
  init: RequestInit,
  fallback: string,
): Promise<SetupResult> {
  const response = await fetch(`${backendUrl}${path}`, {
    ...init,
    headers: backendHeaders(init.body ? { 'Content-Type': 'application/json' } : undefined),
    signal: AbortSignal.timeout(20000),
  })
  if (!response.ok) return { ok: false, error: await backendError(response, fallback) }
  return { ok: true, data: (await response.json()) as CustomerSetup }
}

/** Current customer access setup, with suggestions for `column` when given. */
export const getCustomerSetupFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string; column?: string }) => data)
  .handler(async ({ data }) => {
    const query = data.column ? `?${new URLSearchParams({ column: data.column })}` : ''
    return setupRequest(
      `/v1/sources/${encodeURIComponent(data.sourceId)}/customer-setup${query}`,
      {},
      'Customer access setup is unavailable.',
    )
  })

export const saveCustomerSetupFn = createServerFn({ method: 'POST' })
  .validator(
    (data: { sourceId: string; customerColumn: string; tables: Array<TableAccessChoice> }) => data,
  )
  .handler(async ({ data }) =>
    setupRequest(
      `/v1/sources/${encodeURIComponent(data.sourceId)}/customer-setup`,
      {
        method: 'PUT',
        body: JSON.stringify({ customer_column: data.customerColumn, tables: data.tables }),
      },
      'Customer access could not be saved.',
    ),
  )

export const shareDefinitionsFn = createServerFn({ method: 'POST' })
  .validator((data: { sourceId: string; ids: Array<string> }) => data)
  .handler(async ({ data }) =>
    setupRequest(
      `/v1/sources/${encodeURIComponent(data.sourceId)}/customer-setup/share`,
      { method: 'POST', body: JSON.stringify({ ids: data.ids }) },
      'Definitions could not be shared.',
    ),
  )

export interface FeedbackItem {
  id: string
  version_id: string | null
  message_id: string
  execution_mode: string
  end_tenant_id: string | null
  rating: 'up' | 'down'
  status: 'open' | 'resolved'
  question: string
  sql: string | null
  comment: string | null
  created_at: string
}

export const listFeedbackFn = createServerFn({ method: 'POST' })
  .validator(
    (data: { sourceId: string; status?: 'open' | 'resolved'; rating?: 'up' | 'down' }) => data,
  )
  .handler(async ({ data }): Promise<Array<FeedbackItem>> => {
    const params = new URLSearchParams({ source_id: data.sourceId })
    if (data.status) params.set('status', data.status)
    if (data.rating) params.set('rating', data.rating)
    const response = await fetch(`${backendUrl}/v1/feedback?${params}`, {
      headers: backendHeaders(),
      signal: AbortSignal.timeout(10000),
    })
    return response.ok ? ((await response.json()) as Array<FeedbackItem>) : []
  })

export const updateFeedbackStatusFn = createServerFn({ method: 'POST' })
  .validator((data: { feedbackId: string; status: 'open' | 'resolved' }) => data)
  .handler(
    async ({ data }): Promise<{ ok: true; item: FeedbackItem } | { ok: false; error: string }> => {
      const response = await fetch(
        `${backendUrl}/v1/feedback/${encodeURIComponent(data.feedbackId)}`,
        {
          method: 'PATCH',
          headers: backendHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ status: data.status }),
          signal: AbortSignal.timeout(10000),
        },
      )
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Could not update feedback.') }
      return { ok: true, item: (await response.json()) as FeedbackItem }
    },
  )

export interface WorkspaceApiKeyItem {
  id: string
  name: string
  key_prefix: string
  is_active: boolean
  created_at: string
}

export interface CreatedWorkspaceApiKey extends WorkspaceApiKeyItem {
  api_key: string
}

export const listApiKeysFn = createServerFn({ method: 'GET' }).handler(
  async (): Promise<Array<WorkspaceApiKeyItem> | null> => {
    const response = await fetch(`${backendUrl}/v1/settings/api-keys`, {
      headers: backendHeaders(),
      signal: AbortSignal.timeout(8000),
    })
    return response.ok ? ((await response.json()) as Array<WorkspaceApiKeyItem>) : null
  },
)

export const createApiKeyFn = createServerFn({ method: 'POST' })
  .validator((data: { name: string }) => data)
  .handler(
    async ({
      data,
    }): Promise<{ ok: true; key: CreatedWorkspaceApiKey } | { ok: false; error: string }> => {
      const response = await fetch(`${backendUrl}/v1/settings/api-keys`, {
        method: 'POST',
        headers: backendHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ name: data.name }),
        signal: AbortSignal.timeout(8000),
      })
      if (!response.ok)
        return { ok: false, error: await backendError(response, 'Could not create API key.') }
      return { ok: true, key: (await response.json()) as CreatedWorkspaceApiKey }
    },
  )

export const revokeApiKeyFn = createServerFn({ method: 'POST' })
  .validator((data: { keyId: string }) => data)
  .handler(async ({ data }): Promise<{ ok: true } | { ok: false; error: string }> => {
    const response = await fetch(
      `${backendUrl}/v1/settings/api-keys/${encodeURIComponent(data.keyId)}`,
      { method: 'DELETE', headers: backendHeaders(), signal: AbortSignal.timeout(8000) },
    )
    if (!response.ok)
      return { ok: false, error: await backendError(response, 'Could not revoke API key.') }
    return { ok: true }
  })
