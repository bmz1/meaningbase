import { Config, Context, Duration, Effect, Layer, Schema } from 'effect'
import { FetchHttpClient, HttpClient, HttpClientRequest, HttpClientResponse } from 'effect/http'
import { backendHeaders } from './backend'
import {
  type AskResponse,
  AskResponseSchema,
  type AutoDraftResponse,
  AutoDraftResponseSchema,
  BackendUnavailableError,
  type CreatedSource,
  CreatedSourceSchema,
  type DataSourceItem,
  DataSourceListSchema,
  type DemoOntologyResponse,
  DemoOntologyResponseSchema,
  type EmbedTokenResponse,
  EmbedTokenResponseSchema,
  type GoldenQueryItem,
  GoldenQueryItemSchema,
  GoldenQueryListSchema,
  type GuardPreviewResponse,
  GuardPreviewResponseSchema,
  type HealthResponse,
  HealthResponseSchema,
  type LeakAuditReport,
  LeakAuditReportSchema,
  type OntologyHealthReport,
  OntologyHealthReportSchema,
  type OntologyVersionDetail,
  OntologyVersionDetailSchema,
  type ProfileSourceResponse,
  ProfileSourceResponseSchema,
  type PublishVersionResponse,
  PublishVersionResponseSchema,
  type SourceBusinessRuleItem,
  SourceBusinessRuleItemSchema,
  SourceBusinessRuleListSchema,
  type SourceTableItem,
  SourceTableListSchema,
  SqlGuardRejectedError,
  type UpdatedTableAnnotation,
  UpdatedTableAnnotationSchema,
} from './schemas'

export class OntoApiConfig extends Context.Service<OntoApiConfig, { readonly baseUrl: string }>()(
  'OntoApiConfig',
) {}

export const OntoApiConfigLive = Layer.effect(
  OntoApiConfig,
  Effect.gen(function* () {
    const baseUrl = yield* Config.String('BACKEND_URL').pipe(
      Config.withDefault('http://localhost:8000'),
    )
    return { baseUrl }
  }),
)

export interface MintEmbedTokenInput {
  readonly endTenantId: string
  readonly regions?: ReadonlyArray<string>
}

export interface PreviewSqlGuardInput {
  readonly sql: string
  readonly dialect: 'postgres' | 'clickhouse'
  readonly executionMode: 'internal' | 'b2b2b'
  readonly endTenantId?: string
  readonly versionId?: string
  readonly embedToken?: string
}

export interface CreateSourceInput {
  readonly name: string
  readonly dialect: 'postgres' | 'clickhouse'
  readonly dsn?: string
  readonly useLocalSample?: boolean
  readonly schemas?: ReadonlyArray<string>
  readonly clickhouseConfig?: {
    host: string
    port: number
    database: string
    username: string
    password: string
  }
}

export interface AskQuestionInput {
  readonly question: string
  readonly dialect?: 'postgres' | 'clickhouse'
  readonly executeQuery?: boolean
  readonly decisionModel?: string
  readonly embedToken?: string
}

export interface UpdateTableAnnotationInput {
  readonly sourceId: string
  readonly tableId: string
  readonly audience: 'internal_only' | 'b2b2b_exposed'
  readonly isolationMode: 'direct' | 'inherited' | 'shared_reference' | 'blocked'
  readonly tenantColumn?: string | null
  readonly parentTable?: string | null
  readonly joinOn?: string | null
}

export interface CreateGoldenQueryInput {
  readonly sourceId: string
  readonly versionId?: string
  readonly question: string
  readonly certifiedSql: string
  readonly dialect: 'postgres' | 'clickhouse'
  readonly executionMode: 'internal' | 'b2b2b'
}

export interface CreateSourceBusinessRuleInput {
  readonly sourceId: string
  readonly name: string
  readonly description: string
  readonly sqlPredicate: string
  readonly audience: 'internal_only' | 'b2b2b_exposed'
}

export interface OntoApiShape {
  readonly getHealth: () => Effect.Effect<HealthResponse, BackendUnavailableError>
  readonly getDemoOntology: (
    embedToken?: string,
  ) => Effect.Effect<DemoOntologyResponse, BackendUnavailableError>
  readonly mintDemoEmbedToken: (
    input: MintEmbedTokenInput,
  ) => Effect.Effect<EmbedTokenResponse, BackendUnavailableError>
  readonly previewSqlGuard: (
    input: PreviewSqlGuardInput,
  ) => Effect.Effect<GuardPreviewResponse, SqlGuardRejectedError | BackendUnavailableError>
  readonly listSources: () => Effect.Effect<ReadonlyArray<DataSourceItem>, BackendUnavailableError>
  readonly testSourceConnection: (
    input: CreateSourceInput,
  ) => Effect.Effect<ReadonlyArray<string>, SqlGuardRejectedError | BackendUnavailableError>
  readonly createSource: (
    input: CreateSourceInput,
  ) => Effect.Effect<CreatedSource, SqlGuardRejectedError | BackendUnavailableError>
  readonly profileSource: (
    sourceId: string,
  ) => Effect.Effect<ProfileSourceResponse, SqlGuardRejectedError | BackendUnavailableError>
  readonly autoDraftSource: (
    sourceId: string,
    forceHeuristic?: boolean,
  ) => Effect.Effect<AutoDraftResponse, SqlGuardRejectedError | BackendUnavailableError>
  readonly getOntologyVersion: (
    versionId: string,
    embedToken?: string,
  ) => Effect.Effect<OntologyVersionDetail, BackendUnavailableError>
  readonly publishVersion: (
    versionId: string,
  ) => Effect.Effect<PublishVersionResponse, SqlGuardRejectedError | BackendUnavailableError>
  readonly exportOssieYaml: (versionId: string) => Effect.Effect<string, BackendUnavailableError>
  readonly getVersionHealth: (
    versionId: string,
  ) => Effect.Effect<OntologyHealthReport, BackendUnavailableError>
  readonly askQuestion: (
    input: AskQuestionInput,
  ) => Effect.Effect<AskResponse, SqlGuardRejectedError | BackendUnavailableError>
  readonly runLeakAudit: (
    attackerTenant?: string,
    victimTenant?: string,
  ) => Effect.Effect<LeakAuditReport, SqlGuardRejectedError | BackendUnavailableError>
  readonly listSourceTables: (
    sourceId: string,
  ) => Effect.Effect<ReadonlyArray<SourceTableItem>, BackendUnavailableError>
  readonly updateTableAnnotation: (
    input: UpdateTableAnnotationInput,
  ) => Effect.Effect<UpdatedTableAnnotation, SqlGuardRejectedError | BackendUnavailableError>
  readonly listGoldenQueries: (
    sourceId: string,
  ) => Effect.Effect<ReadonlyArray<GoldenQueryItem>, BackendUnavailableError>
  readonly createGoldenQuery: (
    input: CreateGoldenQueryInput,
  ) => Effect.Effect<GoldenQueryItem, SqlGuardRejectedError | BackendUnavailableError>
  readonly deleteGoldenQuery: (
    queryId: string,
  ) => Effect.Effect<void, SqlGuardRejectedError | BackendUnavailableError>
  readonly listSourceBusinessRules: (
    sourceId: string,
  ) => Effect.Effect<ReadonlyArray<SourceBusinessRuleItem>, BackendUnavailableError>
  readonly createSourceBusinessRule: (
    input: CreateSourceBusinessRuleInput,
  ) => Effect.Effect<SourceBusinessRuleItem, SqlGuardRejectedError | BackendUnavailableError>
  readonly deleteSourceBusinessRule: (
    ruleId: string,
  ) => Effect.Effect<void, SqlGuardRejectedError | BackendUnavailableError>
}

export class OntoApiService extends Context.Service<OntoApiService, OntoApiShape>()(
  'OntoApiService',
) {}

const makeOntoApiService = Effect.gen(function* () {
  const { baseUrl } = yield* OntoApiConfig
  const baseClient = yield* HttpClient.HttpClient
  const client = baseClient.pipe(
    HttpClient.mapRequest((request) => {
      const urlRequest = HttpClientRequest.prependUrl(baseUrl)(request)
      const authorization = backendHeaders(request.headers).get('Authorization')
      return authorization
        ? HttpClientRequest.setHeader(urlRequest, 'Authorization', authorization)
        : urlRequest
    }),
  )

  const getHealth = () =>
    client.get('/health').pipe(
      Effect.timeout(Duration.seconds(4)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(HealthResponseSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint: '/health', cause })),
    )

  const getDemoOntology = (embedToken?: string) => {
    const req = HttpClientRequest.get('/v1/ontology/demo').pipe(
      embedToken ? HttpClientRequest.setHeader('X-Embed-Token', embedToken) : (r) => r,
    )
    return client.execute(req).pipe(
      Effect.timeout(Duration.seconds(5)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(DemoOntologyResponseSchema)),
      Effect.mapError(
        (cause) => new BackendUnavailableError({ endpoint: '/v1/ontology/demo', cause }),
      ),
    )
  }

  const mintDemoEmbedToken = (input: MintEmbedTokenInput) =>
    Effect.gen(function* () {
      const req = yield* HttpClientRequest.post('/v1/embed/tokens').pipe(
        HttpClientRequest.bodyJson({
          end_tenant_id: input.endTenantId,
          end_user_id: `demo_user_${input.endTenantId}`,
          claims: {
            airline_org_id: input.endTenantId,
            ...(input.regions ? { allowed_regions: input.regions } : {}),
          },
        }),
      )
      const res = yield* client
        .execute(req)
        .pipe(
          Effect.timeout(Duration.seconds(5)),
          Effect.flatMap(HttpClientResponse.filterStatusOk),
        )
      return yield* HttpClientResponse.schemaBodyJson(EmbedTokenResponseSchema)(res)
    }).pipe(
      Effect.mapError(
        (cause) => new BackendUnavailableError({ endpoint: '/v1/embed/tokens', cause }),
      ),
    )

  const previewSqlGuard = (input: PreviewSqlGuardInput) =>
    Effect.gen(function* () {
      const baseReq = HttpClientRequest.post('/v1/guard/preview').pipe(
        input.embedToken
          ? HttpClientRequest.setHeader('X-Embed-Token', input.embedToken)
          : (r) => r,
      )
      const req = yield* HttpClientRequest.bodyJson(baseReq, {
        sql: input.sql,
        dialect: input.dialect,
        execution_mode: input.executionMode,
        version_id: input.versionId,
        claims: input.endTenantId ? { airline_org_id: input.endTenantId } : {},
      }).pipe(
        Effect.mapError(
          (cause) => new BackendUnavailableError({ endpoint: '/v1/guard/preview', cause }),
        ),
      )

      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(10)),
        Effect.mapError(
          (cause) => new BackendUnavailableError({ endpoint: '/v1/guard/preview', cause }),
        ),
      )

      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `SQL Guard rejected query (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }

      return yield* HttpClientResponse.schemaBodyJson(GuardPreviewResponseSchema)(res).pipe(
        Effect.mapError(
          (cause) => new BackendUnavailableError({ endpoint: '/v1/guard/preview', cause }),
        ),
      )
    })

  const listSources = () =>
    client.get('/v1/sources').pipe(
      Effect.timeout(Duration.seconds(5)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(DataSourceListSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint: '/v1/sources', cause })),
    )

  const sourceBody = (input: CreateSourceInput) => ({
    name: input.name,
    dialect: input.dialect,
    dsn: input.dsn,
    use_local_sample: Boolean(input.useLocalSample),
    schemas: input.schemas,
    clickhouse_config: input.clickhouseConfig,
  })

  const testSourceConnection = (input: CreateSourceInput) =>
    Effect.gen(function* () {
      const endpoint = '/v1/sources/test-connection'
      const request = yield* HttpClientRequest.post(endpoint).pipe(
        HttpClientRequest.bodyJson(sourceBody(input)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      const response = yield* client.execute(request).pipe(
        Effect.timeout(Duration.seconds(12)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (response.status >= 400) {
        return yield* Effect.fail(
          new SqlGuardRejectedError({
            detail: 'Could not connect. Check the database address, credentials, and permissions.',
            status: response.status,
          }),
        )
      }
      return yield* HttpClientResponse.schemaBodyJson(Schema.Array(Schema.String))(response).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const createSource = (input: CreateSourceInput) =>
    Effect.gen(function* () {
      const req = yield* HttpClientRequest.post('/v1/sources')
        .pipe(HttpClientRequest.bodyJson(sourceBody(input)))
        .pipe(
          Effect.mapError(
            (cause) => new BackendUnavailableError({ endpoint: '/v1/sources', cause }),
          ),
        )
      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint: '/v1/sources', cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Failed to register source (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(CreatedSourceSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint: '/v1/sources', cause })),
      )
    })

  const profileSource = (sourceId: string) =>
    Effect.gen(function* () {
      const endpoint = `/v1/sources/${sourceId}/profile`
      const res = yield* client.execute(HttpClientRequest.post(endpoint)).pipe(
        Effect.timeout(Duration.seconds(20)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Schema profiling failed (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(ProfileSourceResponseSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const autoDraftSource = (sourceId: string, forceHeuristic = false) =>
    Effect.gen(function* () {
      const endpoint = `/v1/sources/${sourceId}/auto-draft`
      const req = yield* HttpClientRequest.post(endpoint)
        .pipe(HttpClientRequest.bodyJson({ force_heuristic: forceHeuristic }))
        .pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))
      const res = yield* client.execute(req).pipe(
        // The API owns the draft deadline and may wait up to 300 seconds.
        Effect.timeout(Duration.seconds(310)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Auto-draft failed (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(AutoDraftResponseSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const publishVersion = (versionId: string) =>
    Effect.gen(function* () {
      const endpoint = `/v1/ontology/versions/${versionId}/publish`
      const res = yield* client.execute(HttpClientRequest.post(endpoint)).pipe(
        Effect.timeout(Duration.seconds(10)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          rawErr !== null &&
          typeof rawErr === 'object' &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Publish failed (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(PublishVersionResponseSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const exportOssieYaml = (versionId: string) => {
    const endpoint = `/v1/ontology/versions/${versionId}/ossie.yaml`
    return client.get(endpoint).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap((res) => res.text),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const askQuestion = (input: AskQuestionInput) =>
    Effect.gen(function* () {
      const endpoint = '/v1/ask'
      const baseReq = HttpClientRequest.post(endpoint).pipe(
        input.embedToken
          ? HttpClientRequest.setHeader('X-Embed-Token', input.embedToken)
          : (r) => r,
      )
      const req = yield* HttpClientRequest.bodyJson(baseReq, {
        question: input.question,
        dialect: input.dialect ?? null,
        execute_query: input.executeQuery ?? true,
        decision_model: input.decisionModel ?? null,
      }).pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))

      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(30)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Ask failed (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(AskResponseSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const runLeakAudit = (attackerTenant = 'skyline_air', victimTenant = 'nordic_wings') =>
    Effect.gen(function* () {
      const endpoint = '/v1/evals/leak-audit'
      const req = yield* HttpClientRequest.post(endpoint)
        .pipe(
          HttpClientRequest.bodyJson({
            attacker_tenant: attackerTenant,
            victim_tenant: victimTenant,
          }),
        )
        .pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))
      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(15)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        return yield* Effect.fail(
          new SqlGuardRejectedError({
            detail: `Leak audit denied (HTTP ${res.status})`,
            status: res.status,
          }),
        )
      }
      return yield* HttpClientResponse.schemaBodyJson(LeakAuditReportSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const getOntologyVersion = (versionId: string, embedToken?: string) => {
    const endpoint = `/v1/ontology/versions/${versionId}`
    const req = HttpClientRequest.get(endpoint).pipe(
      embedToken ? HttpClientRequest.setHeader('X-Embed-Token', embedToken) : (r) => r,
    )
    return client.execute(req).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(OntologyVersionDetailSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const getVersionHealth = (versionId: string) => {
    const endpoint = `/v1/ontology/versions/${versionId}/health`
    return client.get(endpoint).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(OntologyHealthReportSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const listSourceTables = (sourceId: string) => {
    const endpoint = `/v1/sources/${sourceId}/tables`
    return client.get(endpoint).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(SourceTableListSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const updateTableAnnotation = (input: UpdateTableAnnotationInput) =>
    Effect.gen(function* () {
      const endpoint = `/v1/sources/${input.sourceId}/tables/${input.tableId}`
      const req = yield* HttpClientRequest.patch(endpoint)
        .pipe(
          HttpClientRequest.bodyJson({
            audience: input.audience,
            isolation_mode: input.isolationMode,
            tenant_column: input.tenantColumn ?? null,
            parent_table: input.parentTable ?? null,
            join_on: input.joinOn ?? null,
          }),
        )
        .pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))
      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Failed to update table annotation (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(UpdatedTableAnnotationSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const listGoldenQueries = (sourceId: string) => {
    const endpoint = `/v1/sources/${sourceId}/golden-queries`
    return client.get(endpoint).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(GoldenQueryListSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const createGoldenQuery = (input: CreateGoldenQueryInput) =>
    Effect.gen(function* () {
      const endpoint = `/v1/sources/${input.sourceId}/golden-queries`
      const req = yield* HttpClientRequest.post(endpoint)
        .pipe(
          HttpClientRequest.bodyJson({
            question: input.question,
            version_id: input.versionId,
            certified_sql: input.certifiedSql,
            dialect: input.dialect,
            execution_mode: input.executionMode,
          }),
        )
        .pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))
      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Failed to save Golden SQL (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(GoldenQueryItemSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const deleteGoldenQuery = (queryId: string) =>
    Effect.gen(function* () {
      const endpoint = `/v1/golden-queries/${queryId}`
      const res = yield* client.execute(HttpClientRequest.delete(endpoint)).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        return yield* Effect.fail(
          new SqlGuardRejectedError({
            detail: `Failed to delete Golden SQL (HTTP ${res.status})`,
            status: res.status,
          }),
        )
      }
    })

  const listSourceBusinessRules = (sourceId: string) => {
    const endpoint = `/v1/sources/${sourceId}/business-rules`
    return client.get(endpoint).pipe(
      Effect.timeout(Duration.seconds(8)),
      Effect.flatMap(HttpClientResponse.filterStatusOk),
      Effect.flatMap(HttpClientResponse.schemaBodyJson(SourceBusinessRuleListSchema)),
      Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
    )
  }

  const createSourceBusinessRule = (input: CreateSourceBusinessRuleInput) =>
    Effect.gen(function* () {
      const endpoint = `/v1/sources/${input.sourceId}/business-rules`
      const req = yield* HttpClientRequest.post(endpoint)
        .pipe(
          HttpClientRequest.bodyJson({
            name: input.name,
            description: input.description,
            sql_predicate: input.sqlPredicate,
            audience: input.audience,
          }),
        )
        .pipe(Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })))
      const res = yield* client.execute(req).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        const rawErr = yield* res.json.pipe(Effect.orElseSucceed(() => ({})))
        const detail =
          typeof rawErr === 'object' &&
          rawErr !== null &&
          'detail' in rawErr &&
          typeof (rawErr as { detail?: unknown }).detail === 'string'
            ? (rawErr as { detail: string }).detail
            : `Failed to create business rule (HTTP ${res.status})`
        return yield* Effect.fail(new SqlGuardRejectedError({ detail, status: res.status }))
      }
      return yield* HttpClientResponse.schemaBodyJson(SourceBusinessRuleItemSchema)(res).pipe(
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
    })

  const deleteSourceBusinessRule = (ruleId: string) =>
    Effect.gen(function* () {
      const endpoint = `/v1/business-rules/${ruleId}`
      const res = yield* client.execute(HttpClientRequest.delete(endpoint)).pipe(
        Effect.timeout(Duration.seconds(8)),
        Effect.mapError((cause) => new BackendUnavailableError({ endpoint, cause })),
      )
      if (res.status >= 400) {
        return yield* Effect.fail(
          new SqlGuardRejectedError({
            detail: `Failed to delete business rule (HTTP ${res.status})`,
            status: res.status,
          }),
        )
      }
    })

  return {
    getHealth,
    getDemoOntology,
    mintDemoEmbedToken,
    previewSqlGuard,
    listSources,
    testSourceConnection,
    createSource,
    profileSource,
    autoDraftSource,
    getOntologyVersion,
    publishVersion,
    getVersionHealth,
    exportOssieYaml,
    askQuestion,
    runLeakAudit,
    listSourceTables,
    updateTableAnnotation,
    listGoldenQueries,
    createGoldenQuery,
    deleteGoldenQuery,
    listSourceBusinessRules,
    createSourceBusinessRule,
    deleteSourceBusinessRule,
  } satisfies OntoApiShape
})

export const OntoApiServiceLive = Layer.effect(OntoApiService, makeOntoApiService).pipe(
  Layer.provide(Layer.merge(FetchHttpClient.layer, OntoApiConfigLive)),
)
